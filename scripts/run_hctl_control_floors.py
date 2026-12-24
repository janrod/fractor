#!/usr/bin/env python3
"""H-ctl: the FER curve of every robust CONTROL geometry, the crawl surface's way. `sim`.

`prd_hctl_tiered_control_2026-10-17.md` §4 asks for a passband check before the protosim price, and
protosim prices a frame by its rung's DATA curve whatever its block size (`arq.protosim.FerModel`).
A 232-bit CONNECT is not a 96-bit data frame, and the pin (`control_frame_depth.json` §7.3) found
the CONNECT's size, not its shortness, limits it. So each control geometry gets its own curve:

* ``(19, 232, L48)``  the H-ctl first CONNECT attempt (new);
* ``(17, 232)``       the H-ctl second attempt (new);
* ``(18, 232)``       the shipped robust CONNECT and the ladder's last attempt;
* ``(19, 96, L48)``   the shipped short control frame (A7 (a)), the calibration: it holds rung 7's
  -11.0 dB floor through the station chain.

**Real frames, not random bits.** The robust receiver's re-timing and decision-directed retries
accept a candidate only if it parses as a frame (`RungLink._receive_robust_retiming`), so random bits
switch them off and measure a weaker receiver than the station's. Each block here is a real CONNECT
(232 bits, an 18-byte payload) or ACK (96 bits) with random field values, compared bit for bit.
(The first run of this harness, 2026-10-17, used random bits; its rows are superseded.)

Method: `scripts/run_crawl_fer_surface.py`'s, line for line (1 s of noise, the frame, 0.5 s of
noise, the shipped FSK acquirer, `ccir_moderate` with an 8 Hz dial, noise referenced to transmit
power, blocks seeded from (channel, SNR, block) only, so every geometry sees the same draws). The
link is the one `AdaptiveLink._robust_ctl_link` builds (`RungLink(rung, message_len=, preamble_len=)`).

    JOBS=6 python scripts/run_hctl_control_floors.py results/hctl/control_floors.json
    EXTEND=1 JOBS=6 python scripts/run_hctl_control_floors.py results/hctl/control_floors_ext.json
    python scripts/run_hctl_control_floors.py --emit results/hctl/control_floors.json \
        results/hctl/control_floors_ext.json arq/fer_surface_control.py

``--emit`` writes the curves protosim prices control frames on when a scenario sets ``control_fer``
(`arq.protosim.FerModel`), keyed by ``(rung, block)``; each key's preamble is the one
`arq.link.robust_ctl_preamble` builds the link with, asserted on emission.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import json  # noqa: E402
import sys  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

#: (rung, block, preamble) -> SNR range (dB@4k) across its waterfall, 0.5 dB steps
GEOMS = {(19, 232, 48): (-16.0, -6.0), (17, 232, None): (-22.0, -12.0),
         (18, 232, None): (-26.0, -16.0), (19, 96, 48): (-16.0, -6.0)}
#: Deeper ranges for curves whose bottom still decodes (fading tails, with the receiver's retries):
#: ``EXTEND=1`` measures these instead, into a second file that ``--emit`` merges.
EXTEND = {(19, 232, 48): (-21.0, -16.5), (17, 232, None): (-27.0, -22.5), (19, 96, 48): (-21.0, -16.5)}
if os.environ.get("EXTEND"):
    GEOMS = EXTEND
CHANNEL = os.environ.get("CHANNEL", "moderate")
BLOCKS = int(os.environ.get("BLOCKS", "256"))
_LINKS: dict = {}


def _link(rung, block, pre):
    from arq.phy import RungLink
    key = (rung, block, pre)
    if key not in _LINKS:
        _LINKS[key] = RungLink(rung, message_len=block, preamble_len=pre)
    return _LINKS[key]


def frame_bits(rng, block: int) -> np.ndarray:
    """A real control frame of ``block`` bits with random field values: CONNECT at 232, ACK at 96."""
    from arq.frame import Frame, FrameType
    common = dict(seq=int(rng.integers(0, 256)), ack_seq=int(rng.integers(0, 256)),
                  rate_idx=int(rng.integers(0, 27)), snr_q=int(rng.integers(0, 256)),
                  session_id=int(rng.integers(0, 256)), end_of_turn=True, burst_len=1)
    if block == 232:
        f = Frame(type=FrameType.CONNECT, payload=bytes(rng.integers(0, 256, 18).astype(np.uint8)), **common)
    else:
        f = Frame(type=FrameType.ACK, **common)
    return np.asarray(f.to_bits(block), dtype=int)


def cell(task):
    import run_crawl_fer_surface as cs
    (rung, block, pre), snr = task
    L = _link(rung, block, pre)
    ok = 0
    for b in range(BLOCKS):
        seed = cs._seed(CHANNEL, snr, b)
        rng = np.random.default_rng(seed)
        m = frame_bits(rng, block)
        x = np.concatenate([np.zeros(int(cs.LEAD_NOISE_S * L.fs)), L.transmit_burst([m]),
                            np.zeros(int(cs.TAIL_NOISE_S * L.fs))])
        y = cs._channel(CHANNEL, L.fs, snr, seed)(x)
        rx, _info = L.receive_burst(y, 1)
        ok += bool(rx and rx[0].bits is not None and np.array_equal(np.asarray(rx[0].bits), m))
    return {"rung": rung, "block": block, "pre": pre, "snr": snr, "n": BLOCKS,
            "fer": round(1.0 - ok / BLOCKS, 4), "airtime_s": round(float(L.keydown_airtime_s(1)), 3)}


def report(rows) -> None:
    from arq.rate_control import fer_crossing_db
    for g in GEOMS:
        r = sorted((x for x in rows if (x["rung"], x["block"], x["pre"]) == g), key=lambda x: x["snr"])
        if not r:
            continue
        xc = fer_crossing_db([x["snr"] for x in r], [x["fer"] for x in r])
        print(f"rung {g[0]:>2} block {g[1]:>3} pre {str(g[2] or 'own'):>4}: key-down {r[0]['airtime_s']:6.2f} s, "
              f"FER <= 0.10 from {xc[0]:+.2f} dB@4k ({CHANNEL}, {BLOCKS} blocks)")


def emit(srcs: list[Path], dst: Path) -> None:
    from arq.link import robust_ctl_preamble
    rows = [r for src in srcs for r in json.loads(src.read_text())]
    grids, surf = {}, {}
    for g in sorted({(x["rung"], x["block"], x["pre"]) for x in rows}, key=str):
        rung, block, pre = g
        assert robust_ctl_preamble(rung, block) == pre, (g, robust_ctl_preamble(rung, block))
        r = sorted((x for x in rows if (x["rung"], x["block"], x["pre"]) == g), key=lambda x: x["snr"])
        assert r and r[0]["fer"] >= 0.9, (g, r[0] if r else None)   # the curve's bottom is measured dead
        grids[(rung, block)] = tuple(x["snr"] for x in r)
        surf[(rung, block)] = {CHANNEL: [x["fer"] for x in r]}
    dst.write_text(
        '"""GENERATED by `scripts/run_hctl_control_floors.py --emit` -- do not edit by hand.\n\n'
        "FER of the robust CONTROL geometries, measured the crawl surface's way (own acquisition, an\n"
        f"8 Hz dial, {BLOCKS} blocks a point, `sim`), keyed by (rung, block); the preamble is\n"
        "`arq.link.robust_ctl_preamble`'s. Read by `arq.protosim.FerModel` when a scenario sets\n"
        "`control_fer`, so a 232-bit CONNECT is priced on its own curve, not its rung's data curve.\n"
        '"""\n\n'
        f"SNR_GRID_DB = {grids!r}\n\nCONTROL_FER_SURFACE = {surf!r}\n")
    print(f"wrote {dst}")


def main() -> int:
    if sys.argv[1] == "--emit":                     # --emit SRC [SRC ...] DST
        emit([Path(a) for a in sys.argv[2:-1]], Path(sys.argv[-1]))
        return 0
    if sys.argv[1] == "--report":
        report(json.loads(Path(sys.argv[2]).read_text()))
        return 0
    tasks = [(g, float(s)) for g, (lo, hi) in GEOMS.items()
             for s in np.arange(lo, hi + 0.25, 0.5)]
    with get_context("spawn").Pool(int(os.environ.get("JOBS", "6")), maxtasksperchild=1) as pool:
        rows = pool.map(cell, tasks, chunksize=1)
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    report(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
