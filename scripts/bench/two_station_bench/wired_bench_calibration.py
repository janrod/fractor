#!/usr/bin/env python3
"""First run on the wired bench: is the path LINEAR, and where is the leakage floor?

The leakage bench this replaces moved 20 dB between adjacent key-downs, so no level it produced
could be compared with any other (`README.md`, "THE COUPLING IS LEAKAGE"). A cable-and-attenuator
path should instead be repeatable to a fraction of a dB -- and the only way to know is to check
that measured SNR tracks DIALLED attenuation one-for-one.

Two failure modes this is built to separate, because they look alike in a single measurement:

  * NON-LINEARITY -- measured SNR does not move 1 dB per dialled dB. Something in the chain is
    compressing (a pad past its rating, the transmitter's ALC, a receiver AGC that is not off).
  * THE LEAKAGE FLOOR -- measured SNR stops falling no matter how much attenuation is dialled in.
    That is the signal arriving AROUND the cable rather than through it, and above ~100 dB of path
    loss it is the default outcome with ordinary coax. It is the same failure as the old bench,
    just harder to see, and it is why the sweep must go deep enough to find it.

**Sweep with the ATTENUATOR, not the drive.** The transmitter stays at one fixed operating point
for the whole run, so its ALC and PA see identical conditions at every step; only the channel
changes. On the old bench a drive sweep could not separate "less level" from "more distortion" --
0/4 at every drive from 0.083 down to 0.022 -- and that ambiguity cost hours.

Manual stepping: the attenuator has buttons, so this prompts for each setting and you dial it.
Keep a note of which pads are in line; the ABSOLUTE offset does not matter (it is calibrated out
below) but it must not change mid-sweep.

Usage:
  TX=ftx1f RX=ic7300 python wired_bench_calibration.py --steps 40,50,60,70,80,90
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, keyed_capture, FS   # noqa: E402  (also puts repo root on path)

import bench_rigs                                             # noqa: E402
sys.path.insert(0, os.path.join(bench_rigs._REPO, "scripts"))
from run_active_sounding import frame_bits, render_repeats    # noqa: E402
from arq.phy import RungLink                                  # noqa: E402


def measure(tx: Rig, rx: Rig, rung: int, peak: float, blocks: int) -> list[float]:
    """SNR@4k for each decoded block at one attenuator setting."""
    from rung_trials import decode_aligned, read_snr, score   # reuse the proven harness
    link = RungLink(rung)
    out: list[float] = []
    for _ in range(blocks):
        msgs = [frame_bits(link.k, rung, i) for i in range(1)]
        sig = render_repeats(link, msgs)
        sig = (peak / max(float(np.max(np.abs(sig))), 1e-12)) * np.asarray(sig, float)
        cap = keyed_capture(tx, rx, sig.astype(np.float32))
        cap = cap[0] if isinstance(cap, tuple) else cap
        got = decode_aligned(link, np.asarray(cap, float), len(msgs))
        if score(got, msgs) == len(msgs):
            s = read_snr(got[0])
            if s is not None:
                out.append(float(s))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--steps", default="40,50,60,70,80,90",
                    help="attenuator settings in dB, dialled by hand at each prompt")
    ap.add_argument("--rung", type=int, default=3)
    ap.add_argument("--blocks", type=int, default=6)
    ap.add_argument("--peak", type=float, default=0.083,
                    help="FIXED for the whole sweep -- the point is that only the channel moves")
    a = ap.parse_args()
    steps = [float(x) for x in a.steps.split(",")]

    tx, rx = Rig(os.environ.get("TX", "ftx1f")), Rig(os.environ.get("RX", "ic7300"))
    print(f"rung {a.rung}, drive peak {a.peak} held FIXED, {a.blocks} blocks per step")
    print(f"{'dialled dB':>11} {'decoded':>9} {'median SNR':>11} {'spread':>8} {'ΔSNR':>7} {'Δdial':>7}")

    rows: list[tuple[float, float]] = []
    prev = None
    for step in steps:
        input(f"\n>>> set the attenuator to {step:.0f} dB, then press Enter ")
        snrs = measure(tx, rx, a.rung, a.peak, a.blocks)
        if not snrs:
            print(f"{step:>11.0f} {0:>4}/{a.blocks:<4} {'--':>11} {'--':>8} {'--':>7} {'--':>7}"
                  "   (nothing decoded -- past the floor, or the chain is broken)")
            prev = None
            continue
        med = float(np.median(snrs)); spread = float(np.max(snrs) - np.min(snrs))
        d_snr = "" if prev is None else f"{med - prev[1]:+.1f}"
        d_dial = "" if prev is None else f"{prev[0] - step:+.1f}"
        print(f"{step:>11.0f} {len(snrs):>4}/{a.blocks:<4} {med:>11.2f} {spread:>8.2f} "
              f"{d_snr:>7} {d_dial:>7}")
        rows.append((step, med)); prev = (step, med)

    print()
    if len(rows) >= 3:
        x = np.array([r[0] for r in rows]); y = np.array([r[1] for r in rows])
        slope, _ = np.polyfit(x, y, 1)
        resid = y - np.polyval(np.polyfit(x, y, 1), x)
        print(f"slope {slope:+.3f} dB SNR per dB dialled   (want -1.000)")
        print(f"residual rms {np.sqrt(np.mean(resid ** 2)):.2f} dB   "
              f"worst {np.max(np.abs(resid)):.2f} dB")
        if abs(slope + 1.0) > 0.15:
            print("NOT LINEAR. Something is compressing, or the deepest steps are already sitting "
                  "on the leakage floor -- drop the shallow steps and re-fit to tell which.")
        flat = [i for i in range(1, len(rows)) if abs(rows[i][1] - rows[i - 1][1]) < 0.5
                and abs(rows[i][0] - rows[i - 1][0]) >= 5]
        if flat:
            i = flat[0]
            print(f"LEAKAGE FLOOR near {rows[i][0]:.0f} dB dialled: SNR stopped following the dial "
                  f"({rows[i-1][1]:.1f} -> {rows[i][1]:.1f} dB across "
                  f"{abs(rows[i][0]-rows[i-1][0]):.0f} dB). Signal is arriving AROUND the cable. "
                  "Move attenuation toward the TRANSMIT end, or improve shielding.")
        else:
            print("No leakage floor found in this range -- the path is through the cable "
                  "throughout, which is what makes these levels comparable.")
    for n, g in (("tx", tx), ("rx", rx)):
        print(f"{n} {g.name}: ptt={g.q('t')} unkey_verified={g.unkey_verified()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
