#!/usr/bin/env python3
"""Validate a robust rung over the HackRF backend — end to end, in software.

The cloud-side proof for bench stage T6 (docs/archive/hackrf_radiated_bench.md): a real
robust-rung frame (rung 4 by default) goes through the *actual* HackRFRadio TX/RX path — modem audio →
resample to the HackRF rate → IF-shift → int8 IQ → (simulated air link: carrier phase
+ AWGN) → capture → downconvert → resample → decode — and must come back bit-exact.
The air link is a MockHackRFRunner so this runs with no hardware; the SNR@4kHz is set
in software (inject_snr4k), exactly as the runbook does over the real link (the 2 m of
air delivers a clean baseline; software noise sets the operating point).

    python scripts/run_hackrf_ota_validation.py                    # one point, default rung
    python scripts/run_hackrf_ota_validation.py --snr4k -10 -n 20  # FER at −10 dB
    python scripts/run_hackrf_ota_validation.py --sweep -14 -12 -10 -8

The same RungLink runs unchanged on real hardware by swapping MockHackRFRunner for
the default (subprocess) runner and pointing two HackRFRadios at the two Pis — this
script fixes the DSP so that hardware run is a wiring exercise, not a debugging one.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arq.phy import RungLink  # noqa: E402
from radio.hackrf import HackRFRadio, MockHackRFRunner  # noqa: E402
from radio.soundcard import inject_snr4k  # noqa: E402


#: Robust rung 4, the establish rung: one self-acquiring 8.6 s frame, floor -11.9 dB@4k. Until
#: 2026-10-11 this flew a floor-family rung (deleted).
DEFAULT_RUNG = 4


def _air_channel(phase: float, seed: int):
    """The simulated 2.4 GHz link inside the IQ path: a constant carrier phase (shared
    clock ⇒ no residual CFO) plus faint AWGN. The *operating* SNR is set separately by
    software noise on the recovered audio, so this stays a light, clean coupling."""
    def chan(c: np.ndarray) -> np.ndarray:
        rng = np.random.default_rng(seed)
        return c * np.exp(1j * phase) + 1e-3 * (
            rng.standard_normal(c.size) + 1j * rng.standard_normal(c.size))
    return chan


def run_point(phy: RungLink, snr4k: float, n_frames: int,
              sample_rate: float, seed0: int = 0) -> tuple[int, list]:
    """Send ``n_frames`` frames over the simulated HackRF link at ``snr4k``; count errors."""
    fs = phy.fs
    fails = 0
    infos = []
    for i in range(n_frames):
        rng = np.random.default_rng(seed0 + i)
        msg = rng.integers(0, 2, phy.k)
        radio = HackRFRadio(sample_rate=sample_rate, if_offset_hz=0.9 * fs,
                            runner=MockHackRFRunner(_air_channel(0.6 + 0.3 * i, seed0 + i)))
        tx = phy.transmit_burst([msg])
        radio.play(tx, fs)
        rx = radio.record(tx.size / fs + 0.05, fs)
        noisy, _ = inject_snr4k(rx, fs, snr4k, seed=seed0 + i)
        results, info = phy.receive_burst(noisy, 1)
        out = results[0].bits
        ok = out is not None and bool(np.array_equal(out, msg))
        fails += int(not ok)
        infos.append((ok, getattr(info, "cfo_hz", np.nan), getattr(info, "snr4k_db", np.nan)))
    return fails, infos


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rung", type=int, default=DEFAULT_RUNG, help="robust rung index")
    ap.add_argument("--snr4k", type=float, default=-8.0, help="test SNR@4kHz (dB)")
    ap.add_argument("--sweep", nargs="+", type=float, default=None,
                    help="sweep these SNR@4k points instead of a single --snr4k")
    ap.add_argument("-n", "--frames", type=int, default=6, help="frames per point")
    ap.add_argument("--sample-rate", type=float, default=None,
                    help="simulated HackRF IQ rate (default 4×modem fs; hardware uses 2e6)")
    args = ap.parse_args(argv)

    phy = RungLink(args.rung)
    fs = phy.fs
    srate = args.sample_rate or 4 * fs
    points = args.sweep if args.sweep is not None else [args.snr4k]

    print("=" * 60)
    print("HackRF robust-rung OTA validation (simulated RF link)")
    print(f"rung {args.rung} | modem fs={fs:.0f} | IQ rate={srate:.0f} | "
          f"{phy.k} info bits/frame")
    print("=" * 60)
    all_ok = True
    for snr in points:
        fails, infos = run_point(phy, snr, args.frames, srate)
        fer = fails / args.frames
        cfo = np.nanmean([i[1] for i in infos])
        print(f"  SNR@4k {snr:+6.1f} dB   FER {fails}/{args.frames} = {fer:.2f}   "
              f"mean CFO {cfo:+.2f} Hz")
        all_ok = all_ok and fails == 0
    print("=" * 60)
    print("OK — robust frames survive the HackRF TX/RX path bit-exact"
          if all_ok else "some frames failed (expected below the rung's floor)")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
