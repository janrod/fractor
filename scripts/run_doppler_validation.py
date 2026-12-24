#!/usr/bin/env python3
"""Doppler estimation — the measurement that gates the good-channel rates.

Validates :mod:`modem.doppler` end to end on the *real* receiver path: a continuous
Watterson channel across many back-to-back QAM frames, the pilot-LS channel snapshots
the turbo receiver already produces (`QAMTurboLink.channel_snapshots`), accumulated by a
:class:`~modem.doppler.DopplerTracker`, estimated, and classified against the controller's
``GOOD_DOPPLER_HZ`` gate. The point it proves: with enough continuous accumulation the
estimate cleanly separates a *good* path (0.1 Hz — unlock the lean/punctured rates) from a
*moderate* one (0.5 Hz — stay on the safe rungs), while the conservative "unknown ⇒ locked"
default means under-accumulation never mis-unlocks.

Usage:
    python scripts/run_doppler_validation.py [--frames 24] [--trials 10] [--snr 8]
"""

from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from arq.rate_control import GOOD_DOPPLER_HZ
from channel_sim import get_profile
from channel_sim.awgn import add_snr4k_noise, tx_power
from channel_sim.watterson import WattersonChannel
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.doppler import DopplerTracker
from modem.turbo_qam import QAMTurboConfig, QAMTurboLink

SR = 2400.0


def _link():
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=8, alpha=0.8)
    cfg = QAMTurboConfig(constellation="qpsk", preamble_len=120, pilot_len=20,
                         data_block=48, n_taps=6, half_window=10)
    return QAMTurboLink(code, il, dec, cfg), code


def _one_trial(link, code, profile, snr4k_db, n_frames, seed):
    """Continuous channel over n_frames back-to-back frames; return the tracked estimate."""
    rng = np.random.default_rng(seed)
    msgs = [rng.integers(0, 2, code.k) for _ in range(n_frames)]
    frames = [link.modulate(m) for m in msgs]  # deterministic framing
    big = np.concatenate([s for s, _ in frames])
    # SNR reference = the TRANSMIT power, measured before the channel
    # (review 2026-09-05 R3): referencing the FADED power renormalises every
    # frame to its own fade and divides the flat-fading outage out of the
    # curve -- 7.6 dB at FER 0.05 (rung 3, `good`, 2400 sps, N=200).
    p_tx = tx_power(big)
    faded = WattersonChannel(get_profile(profile), fs=SR, rng=rng).apply(big)
    y, s2 = add_snr4k_noise(faded, p_tx, snr4k_db, SR, rng)

    # Feed the tracker the same pilot snapshots the receiver produces, in time order.
    trk = DopplerTracker(min_snapshots=300)
    off = 0
    for stream, meta in frames:
        seg = y[off:off + stream.size]; off += stream.size
        snaps, dt = link.channel_snapshots(seg, meta)
        trk.update(snaps, dt / SR)
    return trk.estimate()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--frames", type=int, default=24)
    ap.add_argument("--trials", type=int, default=10)
    ap.add_argument("--snr", type=float, default=8.0)
    args = ap.parse_args(argv)
    warnings.filterwarnings("ignore", category=RuntimeWarning)

    link, code = _link()
    print("SNR axis: transmit-power referenced "
          "(noise scaled from the pre-fade power; channel_sim.awgn)")
    print(f"Doppler estimation over a continuous channel, {args.frames} frames/trial, "
          f"{args.trials} trials, SNR@4k {args.snr:+.0f} dB")
    print(f"gate = {GOOD_DOPPLER_HZ} Hz (<= gate on a slow path unlocks the good rates)\n")
    print(f"{'profile':>10} {'true fd':>8} {'median':>8} {'p10':>7} {'p90':>7}  classify")
    for profile, true_fd in [("good", 0.1), ("moderate", 0.5), ("poor", 1.0)]:
        est = np.array([_one_trial(link, code, profile, args.snr, args.frames, 100 * t + 7)
                        for t in range(args.trials)])
        est = est[np.array([e is not None for e in est])].astype(float)
        med, p10, p90 = np.median(est), np.percentile(est, 10), np.percentile(est, 90)
        gate = "GOOD (unlocked)" if p90 <= GOOD_DOPPLER_HZ else "safe (locked)"
        print(f"{profile:>10} {true_fd:>8.2f} {med:>8.3f} {p10:>7.3f} {p90:>7.3f}  {gate}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
