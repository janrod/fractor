#!/usr/bin/env python3
"""Deep floor: a long convolutional code vs LDPC-1/2 + repetition.

Tests the weak-signal-code lever scoped in docs/archive/floor_mode_rethink.md — "reaching
WSPR's −28 wants a stronger base code" — by comparing, at matched info bits and
matched effective rate, the two deep-floor recipes on 10 Hz flutter over 8.8 ms:

  A) LDPC-1/2 (802.11n, N=1944) + repeat R      -> modem.floor_link.FloorLink
  B) conv rate-1/2 K=13 + repeat R              -> modem.conv_floor_link.ConvFloorLink

Both are BFSK, full-log BICM, whole-burst interleaving — identical but for the base
code — so this isolates the code. Reports frame-error rate per (rung, SNR@4kHz).

Finding (see the doc): the two are a wash at lighter repetition, but at the highest-
diversity rungs the convolutional code's graceful deep-noise tail wins ~1 dB — the
error-free flutter floor moves −26 → −27 dB and −28 becomes ARQ-recoverable (FER
~0.25 vs LDPC's ~0.75). The gain is from constraint length, not rate.

Sample rate. The error-free floor is bandwidth-referenced and fs-invariant
(docs/run_deep_floor); this A/B holds at any fs because both codes see the same one.
Defaults to fs=2000; drop to 1000 for a faster (relative) comparison.

Usage:
    python scripts/run_conv_floor_experiment.py [--Rs 16 32] [--snrs -26 -27 -28]
        [--frames 12] [--fs 2000] [--conv-code k13_r12]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap
from modem.conv_floor_link import ConvFloorLink, ConvFloorLinkConfig
from modem.floor_link import FloorLink, FloorLinkConfig
from modem.fsk_passband import FSKPassband

DELAY_S = 8.8e-3


def _prof(dop: float) -> ChannelProfile:
    return ChannelProfile("p88", (WattersonTap(0.0, 0.0, dop),
                                   WattersonTap(DELAY_S, 0.0, dop)))


def _fer(link, k, R, snr, frames, fs, dop, passband=False):
    """Frame-error rate over ``frames`` frames on the flutter channel.

    Complex-baseband path (default): faded analytic tones + complex AWGN, the
    convention of run_deep_floor. Passband path (``--passband``): the received real
    SSB audio ``√2·Re(faded)`` + real AWGN at the ``fs/2`` noise convention (as
    modem.fsk_passband / run_fsk_passband_validation), so the real/complex power +
    noise bookkeeping is exercised, not just the symbol-rate sim.
    """
    pb = FSKPassband(link.fsk) if passband else None
    fe = 0
    for f in range(frames):
        rng = np.random.default_rng(4000 + f)
        msg = rng.integers(0, 2, k)
        faded_c = WattersonChannel(_prof(dop), fs=fs, rng=rng).apply(link.modulate(msg))
        if passband:
            faded = np.sqrt(2.0) * faded_c.real  # received real passband audio
            nv = pb.noise_var_for_snr4k(snr, float(np.mean(faded ** 2)))
            y = faded + np.sqrt(nv) * rng.standard_normal(faded.size)
        else:
            nv = link.noise_var_for_snr4k(snr, float(np.mean(np.abs(faded_c) ** 2)))
            y = faded_c + np.sqrt(nv / 2) * (
                rng.standard_normal(faded_c.size) + 1j * rng.standard_normal(faded_c.size)
            )
        fe += int(np.any(link.demodulate(y, nv) != msg))
    return fe


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--Rs", type=int, nargs="+", default=[16, 32])
    ap.add_argument("--snrs", type=float, nargs="+", default=[-26, -27, -28])
    ap.add_argument("--frames", type=int, default=12)
    ap.add_argument("--fs", type=float, default=2000.0)
    ap.add_argument("--dop", type=float, default=10.0)
    ap.add_argument("--conv-code", default="k13_r12")
    ap.add_argument("--passband", action="store_true",
                    help="run through the real SSB-audio chain (√2·Re + real AWGN)")
    args = ap.parse_args(argv)

    fsk_kw = dict(m=2, baud=12.0, fs=args.fs, f0=300.0, tone_spacing=48.0, soft="full")
    chain = "REAL passband audio" if args.passband else "complex baseband"
    print(f"Deep floor: conv({args.conv_code}) vs LDPC-1/2, both +rep | {chain} | "
          f"{'flutter' if args.dop > 1 else 'stable'} {args.dop}Hz/8.8ms | "
          f"fs={args.fs:.0f} | {args.frames} frames/pt")
    for R in args.Rs:
        ldpc = FloorLink(FloorLinkConfig(repeat=R, **fsk_kw))
        conv = ConvFloorLink(ConvFloorLinkConfig(
            message_len=ldpc.message_bits, conv_code=args.conv_code, repeat=R, **fsk_kw))
        k = ldpc.message_bits
        print(f"\n  R={R} | {ldpc.info_bps:.3f} bps (LDPC) / {conv.info_bps:.3f} bps (conv)")
        print(f"  {'SNR@4k':>7} | {'LDPC FER':>9} | {'conv FER':>9}")
        for snr in args.snrs:
            t0 = time.time()
            el = _fer(ldpc, k, R, snr, args.frames, args.fs, args.dop, args.passband)
            ec = _fer(conv, k, R, snr, args.frames, args.fs, args.dop, args.passband)
            print(f"  {snr:+6.0f} | {el/args.frames:>9.2f} | {ec/args.frames:>9.2f}"
                  f"   [{time.time()-t0:.0f}s]", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
