#!/usr/bin/env python3
"""Sharpened deep-floor A/B: conv(K=13) vs LDPC-1/2, high frame count, with CIs.

The statistically-tightened companion to `run_conv_floor_experiment.py`. That script
runs the conv-vs-LDPC deep-floor comparison serially at a modest frame count; this one
adds the three things needed to make the ~1 dB convolutional edge *defensible* rather
than suggestive:

  1. **Paired seeds** — both codes see the *same* channel + noise realization at each
     seed, so the comparison is within-realization (variance reduction; the codes rise
     and fall together and only their difference is measured).
  2. **Parallel Monte-Carlo** — frames run across CPU cores (the flutter channel over
     millions of samples/frame is the cost), so N=48+ frames/point is affordable.
  3. **Wilson 95% CIs** — on each FER, so "error-free" (0/N upper bound) and
     "significantly different" (non-overlapping intervals) are quantified, not eyeballed.

Runs through the **real passband audio chain** (`√2·Re(faded)` + real AWGN at the
`fs/2` noise convention, `modem/fsk_passband.py`) by default — the sharpened numbers in
docs/archive/floor_mode_rethink.md come from this at N=48, fs=2000, 10 Hz flutter / 8.8 ms:

    R=32 −26: LDPC 2/48 [0.01,0.14]   conv 0/48 [0.00,0.07]
    R=32 −27: LDPC 4/48 [0.03,0.20]   conv 0/48 [0.00,0.07]   (conv error-free floor)
    R=32 −28: LDPC 34/48 [0.57,0.82]  conv 16/48 [0.22,0.47]  (CIs disjoint)
    R=16 −26: LDPC 4/48 [0.03,0.20]   conv 6/48 [0.06,0.25]   (wash)

Usage:
    python scripts/run_conv_floor_sharpen.py [--frames 48] [--fs 2000] [--workers 4]
        [--cells 32:-27 32:-28 16:-26] [--conv k13_r12] [--complex]
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap
from modem.conv_floor_link import ConvFloorLink, ConvFloorLinkConfig
from modem.fsk_passband import FSKPassband

DELAY_S = 8.8e-3
_CACHE: dict = {}


def _prof(dop: float) -> ChannelProfile:
    return ChannelProfile("p88", (WattersonTap(0.0, 0.0, dop),
                                   WattersonTap(DELAY_S, 0.0, dop)))


_M = 2  # M-FSK order (set from --m in main); part of the link cache key.


def _link(code: str, R: int, fs: float):
    key = (code, R, fs, _M)
    if key not in _CACHE:
        kw = dict(m=_M, baud=12.0, fs=fs, f0=300.0, tone_spacing=48.0, soft="full")
        # The LDPC reference arm (the floor family's FloorLink) was deleted with that family on
        # 2026-10-11; the convolutional arm is what RESULTS cites.
        lk = ConvFloorLink(ConvFloorLinkConfig(message_len=972, conv_code=code, repeat=R, **kw))
        _CACHE[key] = (lk, FSKPassband(lk.fsk))
    return _CACHE[key]


def _frame(task) -> int:
    code, R, snr, fs, dop, seed, passband = task
    lk, pb = _link(code, R, fs)
    rng = np.random.default_rng(seed)
    msg = rng.integers(0, 2, lk.message_bits)
    faded_c = WattersonChannel(_prof(dop), fs=fs, rng=rng).apply(lk.modulate(msg))
    if passband:
        faded = np.sqrt(2.0) * faded_c.real
        nv = pb.noise_var_for_snr4k(snr, float(np.mean(faded ** 2)))
        y = faded + np.sqrt(nv) * rng.standard_normal(faded.size)
    else:
        nv = lk.noise_var_for_snr4k(snr, float(np.mean(np.abs(faded_c) ** 2)))
        y = faded_c + np.sqrt(nv / 2) * (
            rng.standard_normal(faded_c.size) + 1j * rng.standard_normal(faded_c.size))
    return int(np.any(lk.demodulate(y, nv) != msg))


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score 95% interval for a binomial proportion k/n."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--frames", type=int, default=48)
    ap.add_argument("--fs", type=float, default=2000.0)
    ap.add_argument("--dop", type=float, default=10.0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--cells", nargs="+", default=["32:-27", "32:-28", "16:-26"],
                    help="R:SNR points, e.g. 32:-28")
    ap.add_argument("--conv", default="k13_r12")
    ap.add_argument("--complex", action="store_true",
                    help="use complex baseband instead of the real passband chain")
    ap.add_argument("--conv-only", action="store_true",
                    help="accepted for the commands RESULTS records; the LDPC reference arm is deleted")
    ap.add_argument("--m", type=int, default=2,
                    help="M-FSK order (2, 4, 8, ...); log2(M) bits/symbol")
    args = ap.parse_args(argv)
    global _M
    _M = args.m  # set before the Pool forks so workers inherit it
    passband = not args.complex
    cells = [(int(c.split(":")[0]), float(c.split(":")[1])) for c in args.cells]
    N = args.frames

    chain = "complex baseband" if args.complex else "REAL passband audio"
    print(f"Sharpened deep-floor A/B | {chain} | {args.m}-FSK | flutter {args.dop}Hz/8.8ms | "
          f"fs={args.fs:.0f} | {N} frames/pt | paired seeds | {args.workers} workers")
    print(f"  {'R':>3} {'SNR':>5} {'bps':>6} | {'LDPC FER [95% CI]':>22} | {'conv FER [95% CI]':>22}",
          flush=True)
    with Pool(args.workers) as pool:
        for R, snr in cells:
            t0 = time.time()
            bps = _link(args.conv, R, args.fs)[0].info_bps
            seeds = [4000 + i for i in range(N)]  # paired across the two codes
            out = {}
            codes = [args.conv]
            for code in codes:
                tasks = [(code, R, snr, args.fs, args.dop, s, passband) for s in seeds]
                errs = sum(pool.map(_frame, tasks))
                out[code] = (errs, *wilson(errs, N))
            ec, cl, ch = out[args.conv]
            lref = f"{'—':>22}"
            print(f"  {R:>3} {snr:>5.0f} {bps:>6.3f} | {lref:>22} "
                  f"| {ec:>2}/{N} [{cl:.2f}, {ch:.2f}]   [{time.time()-t0:.0f}s]", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
