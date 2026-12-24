"""Does Chase combining make 64-QAM the delivered-goodput winner? — the breakthrough test.

64-QAM carries 6 bits/symbol against 16-QAM's 4, so it is the only lever with the raw-rate
headroom to reach VARA (64-QAM r5/6 ~9400 bps raw > VARA's ~8900). It was ruled out because
its frame-error rate is far too high to win when every retransmission is charged full airtime
(`run_equalizer_geometry_sweep.py`: never above ~3600 delivered on `good`). Chase combining
changes that arithmetic: a retransmission is not an independent re-roll but a second look
summed with the first, and because real retransmissions are separated beyond the channel's
coherence time the two looks fade independently — a diversity gain that on a fading channel
beats the ~3 dB AWGN figure. This measures whether that is enough for 64-QAM's raw advantage to
survive its retransmit airtime and beat the 16-QAM r7/8 champion (4327 bps delivered, good,
+26 dB).

Model: each transmission fades independently, is turbo-equalised, and yields channel LLRs (the
first-iteration equaliser soft output, `QAMTurboResult.channel_llr`); the receiver Chase-sums
them and runs the LDPC decoder (`fec.harq.ChaseCombiner`). This is the *standard* Chase the
project already validated — not turbo-Chase, which would re-run the equaliser on the combined
evidence — so the first-transmission delivery here is a plain LDPC decode, weaker than the
link's own turbo decode. That makes every number below a **lower bound**: if 64-QAM wins even
here, turbo-Chase wins by more.

Airtime is the shipped model: a frame's data time plus the acquisition preamble and turnaround
amortised over a 16-frame burst, charged per *transmission* — so a frame that needs three looks
costs three frames of air.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse
import numpy as np

from channel_sim import get_profile
from channel_sim.awgn import add_snr4k_noise, tx_power
from channel_sim.watterson import WattersonChannel
from modem.turbo_qam import QAMTurboConfig, build_qam_link
from fec.bp_decoder import BPDecoder
from fec.harq import ChaseCombiner
from arq.airtime import CostModel

SYMBOL_RATE = 2400.0
# (The Es/N0 <-> SNR@4k offset that used to live here is now inside
# channel_sim.awgn.snr4k_noise_var -- one implementation of the convention, P1 E3.)
LEAN = dict(preamble_len=60, pilot_len=12, data_block=96, n_taps=6, half_window=20, n_turbo=10)

# (label, constellation, code_rate) — the champion first, then the 64-QAM candidates.
RUNGS = [
    ("16qam-r7/8 (champion)", "16qam", "7/8"),
    ("64qam-r2/3", "64qam", "2/3"),
    ("64qam-r3/4", "64qam", "3/4"),
    ("64qam-r5/6", "64qam", "5/6"),
]


def chase_arq(constellation, code_rate, snr4k_db, profile, n_frames, max_tx, seed):
    """Simulate Chase-ARQ. Returns (delivered_fraction, mean_tx_per_frame, info_bps, k)."""
    cfg = QAMTurboConfig(constellation=constellation, code_rate=code_rate, **LEAN)
    link = build_qam_link(cfg)
    code = link.code
    dec = BPDecoder(code.H, max_iter=40, alpha=0.8)
    info_bps = code.k / link.frame_symbols() * SYMBOL_RATE
    P = get_profile(profile)
    rng = np.random.default_rng(seed)
    total_tx = 0
    delivered = 0
    for f in range(n_frames):
        m = rng.integers(0, 2, code.k)
        stream, meta = link.modulate(m)
        # SNR reference = the TRANSMIT power, measured before the channel
        # (review 2026-09-05 R3): referencing the FADED power renormalises every
        # frame to its own fade and divides the flat-fading outage out of the
        # curve -- 7.6 dB at FER 0.05 (rung 3, `good`, 2400 sps, N=200).
        p_tx = tx_power(stream)
        ch = ChaseCombiner(dec, code.n)
        for t in range(1, max_tx + 1):
            total_tx += 1
            faded = WattersonChannel(P, fs=SYMBOL_RATE, rng=rng).apply(stream)  # fresh fade
            y, s2 = add_snr4k_noise(faded, p_tx, snr4k_db, SYMBOL_RATE, rng)
            res = link.demodulate(y, meta, noise_var=s2, true_message=m)
            out = ch.add(f, res.channel_llr)
            if np.array_equal(np.asarray(out.bits)[code.info_cols], m):
                delivered += 1
                break
    mean_tx = total_tx / n_frames
    return delivered / n_frames, mean_tx, info_bps, int(code.k)


def priced(info_bps, k, mean_tx, delivered_frac, cost, burst=16):
    """Delivered bps: info delivered per unit airtime, charging every transmission its air."""
    block_s = cost.block_s(info_bps, k)
    overhead_per_tx = (cost.preamble_s + cost.turnaround_s) / burst
    air_per_tx = block_s + overhead_per_tx
    # per frame: mean_tx transmissions of air, delivering `delivered_frac` of a frame's k bits
    return delivered_frac * k / (mean_tx * air_per_tx)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--frames", type=int, default=200)
    ap.add_argument("--profile", default="good")
    ap.add_argument("--snrs", type=float, nargs="+", default=[22.0, 24.0, 26.0])
    ap.add_argument("--max-tx", type=int, default=3)
    ap.add_argument("--seed", type=int, default=20260827)
    args = ap.parse_args()
    cost = CostModel()
    print("SNR axis: transmit-power referenced "
          "(noise scaled from the pre-fade power; channel_sim.awgn)")
    print(f"Chase-ARQ on `{args.profile}`, {args.frames} frames, up to {args.max_tx} "
          f"transmissions/frame, independent fading per look.")
    print("Delivered bps charges every transmission its airtime (lower bound: standard Chase, "
          "not turbo-Chase).")
    print(f"Champion to beat: 16-QAM r7/8 ~4327 delivered (good, +26).\n")
    for snr in args.snrs:
        print(f"=== SNR@4k {snr:+.0f} dB ===")
        print(f"{'rung':22s} {'raw':>6} {'deliv%':>7} {'mean_tx':>8} {'delivered_bps':>14}")
        for label, con, cr in RUNGS:
            frac, mtx, info_bps, k = chase_arq(con, cr, snr, args.profile,
                                               args.frames, args.max_tx, args.seed)
            gp = priced(info_bps, k, mtx, frac, cost)
            print(f"{label:22s} {info_bps:6.0f} {100*frac:6.0f}% {mtx:8.2f} {gp:13.0f}")
        print()


if __name__ == "__main__":
    main()
