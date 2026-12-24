#!/usr/bin/env python3
"""Wire constants as explicit tables (BACKLOG T-conf prerequisite, 2026-10-20).

About ten waveform constants are generated from NumPy `default_rng` streams, which NumPy guarantees only "on the same
build of numpy, in the same environment, on the same machine" (its random compatibility policy, NEP 19): a NumPy
upgrade could change the waveform, and a third party cannot reproduce them without NumPy's algorithms. This freezes,
per selectable coherent rung, everything a frame's structure takes from those streams -- the acquisition preamble,
the known-symbol mask and values (frame preamble and every pilot block) and the data positions for one frame, the
interleaver permutation, the puncturer's kept positions -- and the detected ACK's code books (all five lengths, M = 8).
`arq/tests/test_wire_constants.py` asserts the stack still produces them. The tables are the reference a conformance
suite or a port reads.

    python scripts/make_wire_constants.py               # rewrite arq/tests/golden/wire_constants.npz
    python scripts/make_wire_constants.py --rng-tables  # rewrite fec/wire_tables.npz, the tables the stack loads

Since W-v5 step B1 (2026-10-21) the stack loads its wire draws from ``fec/wire_tables.npz`` (`fec/wire_rng.py`);
this module's products remain the golden reference those draws must reproduce.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
OUT = REPO / "arq" / "tests" / "golden" / "wire_constants.npz"


def tables() -> dict[str, np.ndarray]:
    from arq.phy import RungLink, session_rungs
    from modem.detected_ack import DESIGN_POINTS, DetectedAck
    t: dict[str, np.ndarray] = {}
    for r in sorted(session_rungs()):
        link = RungLink(r)
        if link.is_robust:
            # The robust family: the preamble's tone pattern and the payload interleaver (the FSK tone banks are
            # computed, not drawn).
            t[f"r{r}_pre_pattern"] = np.asarray(link.ota.pattern, dtype=np.int8)
            t[f"r{r}_interleaver"] = np.asarray(link.ota.payload._il._perm, dtype=np.int32)
            continue
        ota, turbo = link.ota, link.ota.turbo
        t[f"r{r}_acq_preamble"] = np.real(np.asarray(ota._preamble)).astype(np.int8)
        _stream, known, kval, dpos = turbo.build_frame(np.zeros(turbo.n_tx // turbo.b, dtype=complex))
        known = np.asarray(known, dtype=bool)
        t[f"r{r}_known_mask"] = np.packbits(known)
        t[f"r{r}_known_values"] = np.asarray(kval, dtype=np.complex64)[known] if np.size(kval) == known.size \
            else np.asarray(kval, dtype=np.complex64)
        t[f"r{r}_data_positions"] = np.asarray(dpos, dtype=np.int32)
        t[f"r{r}_interleaver"] = np.asarray(turbo.il._perm, dtype=np.int32)
        if turbo.punc is not None:
            t[f"r{r}_punc_kept"] = np.asarray(turbo.punc.kept_idx, dtype=np.int32)
    for _, chips in DESIGN_POINTS:
        codes = DetectedAck(chips).codes
        t[f"dack_{chips}"] = np.packbits((np.asarray(codes) > 0).astype(np.uint8), axis=1)
    return t


#: The station dry runs the RNG table is recorded from (and that `fec/tests/test_wire_rng.py` replays strictly).
# One dry run: tiered control, compact deep DATA and the addressed CONNECT are the station's defaults since
# W-v5 B4 (2026-10-22), so it reaches every draw the flagged second run used to.
DRY_RUNS = (["--dry-run", "--no-log"],)


def rng_workload() -> None:
    """Every construction the station reaches that draws a wire constant: each selectable rung at both spacings,
    transmitting and receiving a two-frame burst (the coherent pilot PN is drawn per frame build); each robust rung
    at every control block size the link builds (`AdaptiveLink._robust_ctl_link`); the detected-ACK codes; the
    station's own dry runs."""
    from arq.link import _ROBUST_CONNECT_BITS, _ROBUST_LEAN_BITS, AdaptiveLink, robust_ctl_preamble
    from arq.phy import RungLink, selectable_rungs
    from modem.detected_ack import DESIGN_POINTS, DetectedAck
    rng = np.random.default_rng(1)          # test bits and noise only; not a wire constant
    for _, chips in DESIGN_POINTS:
        DetectedAck(chips)
    AdaptiveLink()
    links = []
    for r in sorted(selectable_rungs()):
        if RungLink(r).is_robust:
            links.append(RungLink(r))
            for ml in (_ROBUST_LEAN_BITS, _ROBUST_CONNECT_BITS):
                links.append(RungLink(r, message_len=ml, preamble_len=robust_ctl_preamble(r, ml)))
        else:
            links += [RungLink(r), RungLink(r, frac_spaced=True)]
    for lk in links:
        audio = lk.transmit_burst([rng.integers(0, 2, lk.k) for _ in range(2 if lk.max_burst_frames > 1 else 1)])
        y = np.concatenate([np.zeros(4000), audio, np.zeros(4000)])
        lk.receive_burst(y + 1e-3 * rng.standard_normal(y.size), 2 if lk.max_burst_frames > 1 else 1)
    os.environ.setdefault("FRACTOR_CALLSIGN", "JA1CALL")
    sys.path.insert(0, str(REPO / "scripts" / "stations"))
    import importlib
    station = importlib.import_module("station_v0_03")
    for argv in DRY_RUNS:
        station.main(list(argv))


def write_rng_tables() -> int:
    """Record every wire draw of :func:`rng_workload` into ``fec/wire_tables.npz`` (W-v5 step B1)."""
    from fec.wire_rng import TABLE_PATH, recording
    with recording() as rec:
        rng_workload()
    # Atomically: a reader that opens the table mid-write (a running sweep's fresh worker) must see the old file or
    # the new one, never half a zip (2026-10-21: a protosim pool died on exactly that).
    tmp = TABLE_PATH.with_suffix(".tmp.npz")
    np.savez_compressed(tmp, **rec)
    os.replace(tmp, TABLE_PATH)
    print(f"wrote {TABLE_PATH} ({TABLE_PATH.stat().st_size / 1e3:.0f} kB, {len(rec)} draws)")
    return 0


def main() -> int:
    if "--rng-tables" in sys.argv[1:]:
        return write_rng_tables()
    t = tables()
    np.savez_compressed(OUT, **t)
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e3:.0f} kB, {len(t)} tables)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
