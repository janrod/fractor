#!/usr/bin/env python3
"""M1 diagnostic (docs/archive/prd_speed_at_the_floor.md): is the deep floor diversity-limited
or coding-gain-limited?

The answer decides whether Approach A (a diversity-efficient low-rate code replacing
repetition) can buy throughput at the floor, or whether the loss is fading/combining
that no error-correcting code fixes.

Method: run the *same* floor config (default K=15, R=40 — the −28 dB flutter floor) on
a ladder of channels and find each error-free SNR@4kHz:

  * AWGN            — no fading, no multipath: the code + non-coherent-combining limit
                      (best case). Repetition gives processing gain here with no
                      outage, so this is as deep as the waveform+code can go.
  * flutter D Hz    — fully-interleaved Rayleigh fading (the real floor regime).

Interpretation:
  * gap = S_flutter − S_awgn is the fading penalty.
  * A SMALL gap ⇒ we are near the AWGN (coding-gain) limit ⇒ a better low-rate code
    (Approach A) directly helps — build it.
  * A LARGE gap that does NOT shrink as R grows ⇒ the loss is fading outage +
    non-coherent combining loss, which a better code cannot fix ⇒ Approach A won't
    help; the lever is coherent combining (CSI/bootstrap) or accepting the floor.
    Sweep --repeats to see whether the gap shrinks with more diversity.

Usage:
    python scripts/run_floor_diversity_diagnostic.py [--repeats 40 96]
        [--awgn-snrs -34 -38 -42] [--flutter-snrs -28 -30] [--dop 10]
        [--frames 24] [--fs 1000] [--conv k15_r12]
"""

from __future__ import annotations

import argparse
import sys
import time
from math import gcd  # noqa: F401  (kept for parity; unused directly)
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap
from modem.conv_floor_link import ConvFloorLink, ConvFloorLinkConfig

DELAY_S = 8.8e-3


def _prof(dop):
    return ChannelProfile("p88", (WattersonTap(0.0, 0.0, dop), WattersonTap(DELAY_S, 0.0, dop)))


def _fer(link, snr, frames, channel, dop, fs):
    fe = 0
    for f in range(frames):
        rng = np.random.default_rng(4000 + f)
        msg = rng.integers(0, 2, link.message_bits)
        tones = link.modulate(msg)
        if channel == "awgn":
            clean = tones
        else:
            clean = WattersonChannel(_prof(dop), fs=fs, rng=rng).apply(tones)
        nv = link.noise_var_for_snr4k(snr, float(np.mean(np.abs(clean) ** 2)))
        y = clean + np.sqrt(nv / 2) * (rng.standard_normal(clean.size)
                                       + 1j * rng.standard_normal(clean.size))
        fe += int(np.any(link.demodulate(y, nv) != msg))
    return fe


def _link(conv, R, fs, baud=12.0, tone_spacing=0.0):
    # tone spacing: 0 => scale with baud (4x, the baud-12 default of 48) so a baud
    # change is a pure orthogonality-preserving per-symbol-SNR knob on AWGN. Set a
    # FIXED spacing (e.g. 48) to keep the tones Doppler-safe on fading while lowering
    # baud — decoupling per-symbol SNR (baud) from Doppler tolerance (spacing).
    ts = tone_spacing if tone_spacing > 0 else 4.0 * baud
    return ConvFloorLink(ConvFloorLinkConfig(
        message_len=972, conv_code=conv, repeat=R, m=2, baud=baud,
        fs=fs, f0=300.0, tone_spacing=ts, soft="full"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repeats", type=int, nargs="+", default=[40])
    ap.add_argument("--awgn-snrs", type=float, nargs="+", default=[-34, -38, -42])
    ap.add_argument("--flutter-snrs", type=float, nargs="+", default=[-28, -30])
    ap.add_argument("--dop", type=float, default=10.0)
    ap.add_argument("--frames", type=int, default=24)
    ap.add_argument("--fs", type=float, default=1000.0)
    ap.add_argument("--conv", default="k15_r12")
    ap.add_argument("--baud", type=float, default=12.0, help="M-FSK baud (per-symbol SNR knob)")
    ap.add_argument("--tone-spacing", type=float, default=0.0, help="fixed tone spacing Hz (0=4x baud)")
    ap.add_argument("--awgn-only", action="store_true",
                    help="skip the (slow) flutter runs; measure the AWGN floor only")
    a = ap.parse_args(argv)

    print(f"Floor diversity diagnostic | {a.conv} | 8.8 ms | fs={a.fs:.0f} | "
          f"{a.frames} frames/pt | flutter {a.dop} Hz")
    for R in a.repeats:
        link = _link(a.conv, R, a.fs, a.baud, a.tone_spacing)
        print(f"\n baud={a.baud:.0f} R={R}  ({link.info_bps:.3f} bps)")
        print("   AWGN (no fading):")
        for snr in a.awgn_snrs:
            t0 = time.time()
            fe = _fer(link, snr, a.frames, "awgn", a.dop, a.fs)
            print(f"     snr@4k={snr:+.0f}: FER {fe}/{a.frames} [{time.time()-t0:.0f}s]", flush=True)
        if a.awgn_only:
            continue
        print("   flutter (fully-interleaved fading):")
        for snr in a.flutter_snrs:
            t0 = time.time()
            fe = _fer(link, snr, a.frames, "flutter", a.dop, a.fs)
            print(f"     snr@4k={snr:+.0f}: FER {fe}/{a.frames} [{time.time()-t0:.0f}s]", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
