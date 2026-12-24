#!/usr/bin/env python3
"""Is the high-rate coherent outage tail estimation-limited or a fundamental fade outage?

The coherent speed-ceiling rungs (16-QAM r3/4, 64-QAM, ~5–8 kbps — docs/archive/floor_mode_rethink.md
"Closing the speed gap") are error-free on AWGN but keep a small **outage tail** on the good
(0.1 Hz, frequency-selective) fading channel even at high SNR. This asks *why*, with the same
genie method that cracked the fast-fading floor: rerun the identical fading frames while
handing the turbo receiver progressively perfect channel knowledge.

- **real** — the live receiver (pilot-LS + decision-directed estimation).
- **data-aided** — the channel re-estimated from the *true* symbols (perfect decisions), same
  LS estimator. Isolates decision quality.
- **perfect-CSI** — the channel fit to the *noiseless* faded signal (no estimation noise at
  all). Isolates all estimation error.

If the tail is estimation-limited, the genie bounds remove it; if it is a fundamental fade
outage, the tail persists at every level and the failures line up with the deep-fade frames.
The result (see the docstring's table in the doc): perfect CSI removes ~zero outages, and
failed frames are the low-power (deep-fade) frames — so the tail is **fundamental**, the
estimation is already near-optimal, and the lever is diversity (down-rate), not better CSI.

SNR convention (P1, engineering review 2026-09-05 R3): the noise is referenced to the
**transmit** power, taken before the channel. It has to be, for this script above all: the
conclusion is about frame *power* ("failed frames are the low-power deep-fade frames"), and
the pre-P1 line scaled the noise by ``mean|faded|^2``, which normalises every frame to its own
fade and deletes exactly the quantity being reported. The paired genie contrast is unaffected
(real/data-aided/perfect-CSI share frames and noise either way), so the switch costs nothing
and makes the conclusion mean what it says.

Usage:
    python scripts/run_outage_diagnosis.py [--blocks 20] [--rungs 16qam:3/4 64qam:1/2]
"""

from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from channel_sim import get_profile
from channel_sim.awgn import tx_power
from channel_sim.watterson import WattersonChannel
from modem.turbo_qam import QAMTurboConfig, build_qam_link

SR = 2400.0
OFF = 10 * np.log10(SR / 4000.0)
LEAN = dict(preamble_len=60, pilot_len=12, data_block=96, n_taps=4, half_window=8, n_turbo=10)


def sweep(cst, rate, grid, n_blocks, seed=2026):
    link = build_qam_link(QAMTurboConfig(constellation=cst, code_rate=rate, **LEAN))
    P = get_profile("good")
    rng = np.random.default_rng(seed)
    bps = link.code.k / link.frame_symbols() * SR
    real, aided, perfect = [], [], []
    fail_pow, ok_pow = [], []
    for esn0_db in grid:
        esn0 = 10 ** (esn0_db / 10)
        fr = fa = fp = 0
        for _ in range(n_blocks):
            m = rng.integers(0, 2, link.code.k)
            s, meta = link.modulate(m)
            # SNR reference = the TRANSMIT power, measured before the channel
            # (review 2026-09-05 R3): the faded power renormalises each frame to its
            # own fade and divides the flat-fading outage out of the curve (7.6 dB at
            # FER 0.05, rung 3, `good`, 2400 sps, N=200). The Es/N0 axis is unchanged.
            p_tx = tx_power(s)
            fad = WattersonChannel(P, fs=SR, rng=rng).apply(s)
            s2 = p_tx / esn0
            y = fad + np.sqrt(s2 / 2) * (rng.standard_normal(len(s)) + 1j * rng.standard_normal(len(s)))
            true_syms = s[meta["data_pos"]]
            xbar_true = np.array(meta["kval"], dtype=complex)
            xbar_true[meta["data_pos"]] = true_syms
            ghser = link._dd_channel(fad, xbar_true, meta["n"])  # perfect CSI (noiseless fit)
            r = link.demodulate(y, meta, noise_var=s2, true_message=m)
            a = link.demodulate(y, meta, noise_var=s2, genie_data_syms=true_syms)
            p = link.demodulate(y, meta, noise_var=s2, genie_hser=ghser)
            rf = int(np.any(r.message_bits != m))
            fr += rf
            fa += int(np.any(a.message_bits != m))
            fp += int(np.any(p.message_bits != m))
            depth = float(np.mean(np.abs(fad) ** 2)) / float(np.mean(np.abs(s) ** 2))
            (fail_pow if rf else ok_pow).append(depth)
        real.append(fr); aided.append(fa); perfect.append(fp)
    return bps, real, aided, perfect, np.array(fail_pow), np.array(ok_pow)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blocks", type=int, default=20)
    ap.add_argument("--rungs", nargs="*", default=["16qam:3/4", "64qam:1/2"])
    args = ap.parse_args(argv)
    warnings.filterwarnings("ignore", category=RuntimeWarning)

    grid = list(range(18, 31, 2))
    print("SNR axis: transmit-power referenced "
          "(noise scaled from the pre-fade power; channel_sim.awgn)")
    print(f"Outage-tail diagnosis on the good (frequency-selective) fading channel, "
          f"N={args.blocks} paired, Es/N0 {grid} dB (SNR@4k = Es/N0 {OFF:+.1f}):\n")
    for spec in args.rungs:
        cst, rate = spec.split(":")
        bps, real, aided, perfect, fp, op = sweep(cst, rate, grid, args.blocks)
        print(f"{cst} r{rate}  ({bps:.0f} bps)")
        print(f"  real  FER: {real}")
        print(f"  aided FER: {aided}   (perfect decisions)")
        print(f"  perf  FER: {perfect}   (perfect CSI, noiseless fit)")
        if fp.size and op.size:
            print(f"  failed frames avg power {fp.mean():.3f} (min {fp.min():.3f}) vs "
                  f"ok {op.mean():.3f}  -> failures are deep fades: {fp.mean() < op.mean()}")
        est_gap = sum(real) - sum(perfect)
        print(f"  verdict: perfect CSI removes {est_gap} of {sum(real)} outages "
              f"=> {'estimation-limited' if est_gap > sum(real) / 2 else 'FUNDAMENTAL fade outage'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
