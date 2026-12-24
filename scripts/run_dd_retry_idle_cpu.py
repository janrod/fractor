#!/usr/bin/env python3
"""Falsifier 3 of `prd_fst4_robust_rung_2026-10-12.md` §5a: what the decision-directed retry adds
to an idle station's receive CPU. `sim`, laptop, a ratio.

An idle station decodes a robust rung only where the crawl burst detector fires. On noise each such
decode fails its CRC, so with `RungLink.robust_dd_retry` on it also pays the timing retry's re-check
and up to 3 DD passes. Measured here, BLAS pinned, `time.process_time`, 5 repeats of 8 noise
windows per rung:
* the cost of one detected-noise decode with the retry off and on (`RungLink.receive_burst` on a
  noise-only window the length of the rung's frame plus the crawl harness's 1.5 s of margin).

Composed with the detector record's own measurements (`crawl_burst_detector_2026-09-28.md`):
* idle poll cost: 0.913 ms (crawl detector, three groups) + 4.759 ms (coherent `detect_cfar`) per
  0.1 s poll, i.e. 204 s of CPU per listening hour;
* the worst false-detection rate measured, on REAL band noise at the old (10x looser) thresholds:
  L48 65.8/h (rung 4) and L192 37.4/h (rungs 7/8/9; charged here to the costliest of the three).

Falsifier, written in the PRD before the build: idle receive CPU must rise <= 10%.

    python scripts/run_dd_retry_idle_cpu.py
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import platform  # noqa: E402
import statistics as st  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO)]

POLL_S_PER_HOUR = (0.913e-3 + 4.759e-3) / 0.1 * 3600.0
EVENTS_PER_HOUR = {"L48": 65.8, "L192": 37.4}
RUNGS_OF = {"L48": (16,), "L192": (19, 20, 21)}
REPEATS, WINDOWS = 5, 8


def cost(rung: int, on: bool) -> float:
    """Median over REPEATS of the mean process time of one noise-window decode."""
    from arq.phy import RungLink
    link = RungLink(rung)
    link.robust_dd_retry = on
    n = int(np.asarray(link.transmit_burst([np.zeros(link.k, dtype=int)])).size + 1.5 * link.fs)
    rng = np.random.default_rng(1000 + _v4(rung))
    ys = [rng.standard_normal(n) for _ in range(WINDOWS)]
    link.receive_burst(ys[0], 1)                                 # warm caches outside the timing
    per = []
    for _ in range(REPEATS):
        t0 = time.process_time()
        for y in ys:
            link.receive_burst(y, 1)
        per.append((time.process_time() - t0) / WINDOWS)
    return st.median(per)


def main() -> None:
    print(f"platform: {platform.platform()} {platform.machine()}, BLAS pinned, process_time")
    c = {}
    for group, rungs in RUNGS_OF.items():
        for r in rungs:
            c[r] = (cost(r, False), cost(r, True))
            print(f"rung {r}: noise-window decode {c[r][0]:.3f} s off, {c[r][1]:.3f} s on "
                  f"({c[r][1] / c[r][0]:.2f}x)")
    base = POLL_S_PER_HOUR
    add_off = add_on = 0.0
    for group, rate in EVENTS_PER_HOUR.items():
        worst = max(RUNGS_OF[group], key=lambda r: c[r][1] - c[r][0])
        add_off += rate * c[worst][0]
        add_on += rate * c[worst][1]
    off, on = base + add_off, base + add_on
    rise = on / off - 1.0
    print(f"\nidle CPU per listening hour: polls {base:.0f} s + detected-noise decodes "
          f"{add_off:.1f} s off / {add_on:.1f} s on -> {off:.0f} vs {on:.0f} s: "
          f"rise {100 * rise:.1f}% -> falsifier {'passes' if rise <= 0.10 else 'FIRES'} (<= 10%)")


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    main()
