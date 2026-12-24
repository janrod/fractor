"""Does raising the symbol rate net more *delivered* goodput on 16-QAM r7/8?

Code rate is maxed (the QC-LDPC builder caps at r7/8) and 64-QAM never wins on delivered
goodput, so the symbol rate is the last raw-rate dimension. It is not free: at a fixed channel
SNR@4k a faster signal spreads its power over more bandwidth, so Es/N0 per symbol falls as
10*log10(baud/4000), and an 8.8 ms delay spread now smears across more symbols, so the
equalizer has more ISI to invert. This measures the net on the one rung that currently tops
the delivered-goodput ladder (16-QAM r7/8, wide equalizer, good channel), sweeping the symbol
rate against equalizer depth, and prices each with the shipped airtime model.

Occupied bandwidth = baud * (1 + rolloff). At the shipped rolloff 0.35, 2400 baud already fills
3240 Hz; the higher rates below only fit a real SSB channel at the lower rolloff of lever 4
(beta 0.15), noted per row.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"  # pin BLAS before numpy import (see handoff gotchas)

import argparse
import numpy as np

from channel_sim import get_profile
from channel_sim.awgn import add_snr4k_noise, tx_power
from channel_sim.watterson import WattersonChannel
from modem.turbo_qam import QAMTurboConfig, build_qam_link
from arq.airtime import CostModel

LEAN = dict(preamble_len=60, pilot_len=12, data_block=96, n_turbo=10)


def measure_fer(baud, n_taps, half_window, snr4k_db, profile, n_blocks, seed_base):
    """FER of 16-QAM r7/8 at one (baud, geometry, SNR), common-random-number seeded on SNR."""
    # Least squares needs 2L-1 pilots to fit an L-tap channel; under-provisioning corrupts the
    # estimate (the guard would clamp it). Scale pilots with taps so the comparison is fair.
    pilot_len = max(LEAN["pilot_len"], 2 * n_taps - 1)
    lean = {**LEAN, "pilot_len": pilot_len}
    cfg = QAMTurboConfig(constellation="16qam", code_rate="7/8",
                         n_taps=n_taps, half_window=half_window, **lean)
    link = build_qam_link(cfg)
    code = link.code
    info_bps = code.k / link.frame_symbols() * baud
    P = get_profile(profile)
    snr_key = int(round(snr4k_db * 10))
    ok = np.empty(n_blocks, dtype=bool)
    for b in range(n_blocks):
        rng = np.random.default_rng(seed_base + 100003 * snr_key + b)
        m = rng.integers(0, 2, code.k)
        stream, meta = link.modulate(m)
        # SNR reference = the TRANSMIT power, measured before the channel
        # (review 2026-09-05 R3): referencing the FADED power renormalises every
        # frame to its own fade and divides the flat-fading outage out of the
        # curve -- 7.6 dB at FER 0.05 (rung 3, `good`, 2400 sps, N=200).
        p_tx = tx_power(stream)
        faded = WattersonChannel(P, fs=baud, rng=rng).apply(stream)
        # The band is the symbol rate: SNR@4k <-> Es/N0 is 10log10(baud/4000), which is
        # what snr4k_noise_var(..., band="complex") computes from `baud` itself.
        y, s2 = add_snr4k_noise(faded, p_tx, snr4k_db, baud, rng)
        res = link.demodulate(y, meta, noise_var=s2, true_message=m)
        ok[b] = not np.any(res.message_bits != m)
    return float(1 - ok.mean()), info_bps, int(code.k)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blocks", type=int, default=192)
    ap.add_argument("--profile", default="good")
    ap.add_argument("--seed", type=int, default=20260827)
    ap.add_argument("--snrs", type=float, nargs="+", default=[20.0, 24.0, 26.0])
    ap.add_argument("--bauds", type=float, nargs="+", default=[2400, 2760, 3000, 3300])
    ap.add_argument("--taps", type=int, nargs="+", default=[6, 8, 10])
    args = ap.parse_args()

    cost = CostModel()
    print("SNR axis: transmit-power referenced "
          "(noise scaled from the pre-fade power; channel_sim.awgn)")
    print(f"16-QAM r7/8 on `{args.profile}`, {args.blocks} blocks, half_window=20, burst 16")
    print(f"baseline: 2400 baud / 6 taps is the shipped winner "
          f"(delivered ~4327 at +26 on good, 512 blocks)\n")
    for snr in args.snrs:
        print(f"=== SNR@4k {snr:+.0f} dB — delivered goodput (bps), FER in () ===")
        print(f"{'baud':>6} {'occ@.15':>8} " + " ".join(f"{f'{t}tap':>12}" for t in args.taps))
        for baud in args.bauds:
            occ = baud * 1.15
            cells = []
            for t in args.taps:
                fer, info_bps, k = measure_fer(baud, t, 20, snr, args.profile,
                                               args.blocks, args.seed)
                gp = cost.goodput_bps(info_bps, 16, fer, k)
                cells.append(f"{gp:5.0f}({fer:.2f})")
            print(f"{baud:6.0f} {occ:7.0f}H " + " ".join(f"{c:>12}" for c in cells))
        print()


if __name__ == "__main__":
    main()
