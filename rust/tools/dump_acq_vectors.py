#!/usr/bin/env python3
"""Golden vectors for Stage 3's detector, `modem.acquisition.estimate_cfo_timing` (Schmidl–Cox timing + CFO, the
peak-relative energy gate, the OS-CFAR reference; unchanged since 2026-09-28).

`prd_rust_port.md` §6 Stage 3: "the integer timing index must match exactly, or every downstream vector shifts". So
the timing is checked exactly, and the CFO, peak metric and CFAR median to a tolerance. Recorded from real calls in
decodes on the deployable path (rungs 3 / 12 / 15, clean, near-floor and noise-only windows), plus the two
degenerate cases the code documents: digital silence around a burst, and an impulse (a static crash) co-windowed
with a preamble, which takes the survivors-below-span path.

Writes ``rust/vectors/acq/`` and ``manifest.json``.

    OMP_NUM_THREADS=1 ./.venv/bin/python rust/tools/dump_acq_vectors.py
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
OUT = REPO / "rust" / "vectors" / "acq"


def record(rung: int, snr_db: float | None, seed: int, silent_pad: bool = False, impulse: bool = False):
    import modem.acquisition as acq
    import modem.otalink as ol
    from arq.phy import RungLink
    calls, orig = [], acq.estimate_cfo_timing

    def rec(rx, ls, m, fs, search_start=0, *, gate=acq.DEFAULT_ACQ_GATE):
        calls.append((np.asarray(rx).copy(), int(ls), int(m), float(fs), int(search_start), gate))
        return orig(rx, ls, m, fs, search_start, gate=gate)
    acq.estimate_cfo_timing = ol.estimate_cfo_timing = rec
    try:
        link = RungLink(rung, frac_spaced=True)
        rng = np.random.default_rng(seed)
        audio = link.transmit_burst([rng.integers(0, 2, link.k)])
        y = np.concatenate([np.zeros(6000), audio, np.zeros(6000)])
        if impulse:
            y[3000:3240] += 40.0 * np.max(np.abs(audio)) * rng.standard_normal(240)
        if snr_db is not None and not silent_pad:
            sigma = np.sqrt(np.mean(audio ** 2) / 10 ** (snr_db / 10) * (link.fs / 2 / 4000))
            y = y + sigma * rng.standard_normal(y.size)
        link.receive_burst(y, 1)
    finally:
        acq.estimate_cfo_timing = ol.estimate_cfo_timing = orig
    return calls


def main() -> int:
    from modem.acquisition import estimate_cfo_timing
    OUT.mkdir(parents=True, exist_ok=True)
    plan = [("r3_clean", 3, 20.0, 1), ("r3_floor", 3, 0.0, 2), ("r12_mid", 12, 12.0, 3), ("r15_high", 15, 26.0, 4),
            ("r3_silent", 3, None, 5), ("r3_impulse", 3, 6.0, 6)]
    man = {"layout": "rx (complex64 n, widened to complex128)", "cases": {}}
    for name, rung, snr, seed in plan:
        calls = record(rung, snr, seed, silent_pad=(name.endswith("silent")), impulse=(name.endswith("impulse")))
        for j, (rx, ls, m, fs, ss, gate) in enumerate(calls[:2]):
            # A 24 000-sample window around where the FULL call found its peak (the preamble, or the impulse /
            # silence edge the degenerate cases exercise), stored as complex64 and widened exactly.
            full = estimate_cfo_timing(rx, ls, m, fs, ss, gate=gate)
            lo = max(0, full.timing - 8000)
            rx = np.asarray(rx[lo:lo + 24000]).astype(np.complex64).astype(complex)
            ss = max(0, ss - lo)
            if rx.size < m * ls + ss:
                continue
            r = estimate_cfo_timing(rx, ls, m, fs, ss, gate=gate)
            key = f"{name}_call{j}"
            (OUT / f"{key}.bin").write_bytes(np.asarray(rx, "<c8").tobytes())
            man["cases"][key] = {"n": int(rx.size), "ls": ls, "m": m, "fs": fs, "search_start": ss, "gate": gate,
                                 "timing": int(r.timing), "cfo_hz": float(r.cfo_hz), "metric": float(r.metric),
                                 "metric_median": float(r.metric_median)}
            print(f"{key}: n {rx.size} ls {ls} m {m} gate {gate} -> timing {r.timing} cfo {r.cfo_hz:.4f} "
                  f"metric {r.metric:.4f} median {r.metric_median:.4g}")
    (OUT / "manifest.json").write_text(json.dumps(man, indent=1) + "\n")
    print("wrote", OUT, len(man["cases"]), "cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
