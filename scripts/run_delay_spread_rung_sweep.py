#!/usr/bin/env python3
"""Does rung 7's wide comb lose to rung 4 as delay spread grows? (the 9:0 puzzle)

**The puzzle.** Charging full retransmission airtime, the shipped surface says rung 7 should
out-deliver rung 4 by 2.5-6x on both `good` and `moderate`. On air, paired per
(session, receiver) across 63 sessions, rung 4 decoded where rung 7 failed **9 times and the
reverse 0 times** (McNemar p = 0.0039) -- and restricting to the operating regime does not
rescue it: of the 15 pairs where both decoded, rung 4's in-burst SNR ran -16.4..+0.8 dB
(median -2.1), well above both floors, and rung 7 won none of them.

Two explanations have already been tried and failed:

* *a regime effect* -- falsified above, rung 7 wins nowhere in the corpus;
* *a stationary per-frame fade the sim under-models for long frames* -- falsified by direct
  measurement: the channel already evolves within a frame (envelope CV 0.33-0.49) and already
  gives the longer frame more variation on `good` (0.332 -> 0.410).

**This tests the one with prior evidence behind it: frequency selectivity across the comb.**
P6b measured exactly this mechanism in the same family -- *"2.00 of mid-200-m8's 3.55 dB is
frequency selectivity across its 1400 Hz comb; the 700 Hz comb shows none."* Rung 7 is an
m=32 comb **1219 Hz** wide; rung 4 is binary at **850 Hz**. Two-path nulls sit every
``1/delay`` Hz, so at 1 ms that is every 1000 Hz: a 1219 Hz comb straddles a null, an 850 Hz
one largely does not. **Real delay spread is unmeasured** (`prd_channel_sounding.md` §7.3,
blocked on tooling), so if real paths run longer than the surface's 1 ms, rung 7 is punished
where rung 4 is not -- which is the shape of the 9:0.

`poor` cannot answer this: it moves delay spread AND Doppler together. This holds **Doppler
fixed** and sweeps delay alone, which is what isolates the mechanism.

**Falsifier, written before the run:** if rung 7's FER degrades no faster than rung 4's as
delay spread grows from 0.5 to 4 ms at fixed Doppler, frequency selectivity is not the
explanation and the 9:0 needs a different one. A difference that only appears at a delay
spread real HF does not reach would also count as a miss.

Usage::

    python scripts/run_delay_spread_rung_sweep.py --snr=-11 --trials 48
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from scipy.signal import hilbert  # noqa: E402

from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from channel_sim.profiles import two_path_profile  # noqa: E402
from channel_sim.watterson import WattersonChannel  # noqa: E402

#: Comb width at -26 dB, measured (`run_ladder_profile.BW_SPLIT_BAUD_HZ`). The quantity under
#: test: a two-path channel nulls every 1/delay Hz, so a wider comb meets more nulls.
COMB_HZ = {4: 850.1, 5: 612.5, 6: 287.1, 7: 1219.0, 8: 1634.3, 9: 880.0}


def fer(rung: int, delay_ms: float, doppler_hz: float, snr: float,
        trials: int, seed: int) -> float:
    from arq.phy import RungLink
    import run_active_sounding as ras

    link = RungLink(rung)
    fs = float(link.fs)
    k = link.k
    prof = two_path_profile(f"d{delay_ms}", delay_ms, doppler_hz)
    ok = 0
    for t in range(trials):
        rng = np.random.default_rng((seed, _v4(rung), t, int(delay_ms * 10), int(snr * 10) + 1000))
        msg = ras.frame_bits(rung, k, 0)
        clean = ras.render_repeats(link, [msg])
        # Common random numbers across rungs: the seed does not depend on the comb width, so
        # both rungs meet the same fade and noise draws at every point.
        p_tx = tx_power(clean)
        # Through the ANALYTIC signal. A complex channel applied to a real passband waveform
        # leaves an image that cancels the signal -- the fourth occurrence of this class in
        # the repo. Caught here by the known-good control: at 1 ms / 0.5 Hz this harness must
        # reproduce the shipped `moderate` column, and without hilbert() rung 4 read FER
        # 0.667 at -11 dB where the surface says 0.02.
        faded = WattersonChannel(prof, fs=fs, rng=rng).apply(
            hilbert(np.asarray(clean, dtype=float)))
        rx, _s2 = add_snr4k_noise(np.real(faded).astype(np.float32), p_tx, snr, fs, rng)
        got, _info = link.receive_burst(np.asarray(rx, dtype=np.float32), 1)
        bits = (np.asarray(got[0].bits)[:k]
                if (got and got[0].bits is not None) else None)
        if bits is not None and np.array_equal(bits, msg):
            ok += 1
    return 1.0 - ok / trials


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--rungs", default="4,7")
    p.add_argument("--delays", default="0.5,1.0,2.0,4.0", help="ms of differential delay")
    p.add_argument("--doppler", type=float, default=0.5, help="Hz, HELD FIXED")
    p.add_argument("--snr", type=float, default=-11.0)
    p.add_argument("--at-floor-plus", type=float, default=None,
                   help="test EACH rung at its own floor + this many dB, instead of a common "
                        "--snr. Without it a sweep across rungs with different floors compares "
                        "them at wildly different margins -- rung 6 at -2 dB has 18 dB of "
                        "headroom while rung 8 sits exactly on its floor -- and comb width "
                        "cannot be separated from margin. That confound produced a "
                        "spectacular-looking and worthless table on 2026-09-24.")
    p.add_argument("--trials", type=int, default=48)
    p.add_argument("--seed", type=int, default=20260924)
    p.add_argument("--out", default="results/delay_spread_rungs.json")
    args = p.parse_args(argv)

    rungs = [int(x) for x in args.rungs.split(",")]
    delays = [float(x) for x in args.delays.split(",")]

    print(f"Doppler HELD at {args.doppler} Hz, SNR@4k {args.snr:+.1f}, "
          f"{args.trials} trials, common random numbers across rungs\n")
    print(f"{'delay_ms':>9}{'null spacing':>14}  " +
          "  ".join(f"{'r%d FER' % r:>9}" for r in rungs))
    from arq.rate_control import DEFAULT_LADDER
    snr_of = {r: (DEFAULT_LADDER[r].snr_floor_db + args.at_floor_plus
                  if args.at_floor_plus is not None else args.snr) for r in rungs}
    if args.at_floor_plus is not None:
        print("margin-matched: " + ", ".join(
            f"r{r} at {snr_of[r]:+.1f} (floor {DEFAULT_LADDER[r].snr_floor_db:+.1f})"
            for r in rungs) + "\n")

    rows = []
    for d in delays:
        cells = {}
        for r in rungs:
            cells[r] = fer(r, d, args.doppler, snr_of[r], args.trials, args.seed)
        rows.append({"delay_ms": d, "null_spacing_hz": 1000.0 / d,
                     "fer": {str(r): cells[r] for r in rungs}})
        print(f"{d:>9.1f}{1000.0/d:>11.0f} Hz  " +
              "  ".join(f"{cells[r]:>9.3f}" for r in rungs))

    print(f"\ncomb widths at -26 dB: " +
          ", ".join(f"r{r} {COMB_HZ[r]:.0f} Hz" for r in rungs))
    base, last = rows[0]["fer"], rows[-1]["fer"]
    print(f"\ndegradation from {delays[0]} to {delays[-1]} ms:")
    for r in rungs:
        print(f"  rung {r}: FER {base[str(r)]:.3f} -> {last[str(r)]:.3f} "
              f"({last[str(r)] - base[str(r)]:+.3f})")
    d16, d19 = (last[str(rungs[0])] - base[str(rungs[0])],
                last[str(rungs[-1])] - base[str(rungs[-1])])
    if d19 > d16 + 0.10:
        print("\n-> the WIDER comb degrades faster: consistent with frequency selectivity.")
    elif abs(d19 - d16) <= 0.10:
        print("\n-> they degrade together: frequency selectivity does NOT explain the 9:0.")
    else:
        print("\n-> the NARROWER comb degrades faster, which the mechanism does not predict.")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(
        {"doppler_hz": args.doppler, "snr4k_db": args.snr, "trials": args.trials,
         "comb_hz": COMB_HZ, "at_floor_plus": args.at_floor_plus,
         "snr_per_rung": {str(r): snr_of[r] for r in rungs},
         "rows": rows}, indent=1) + "\n")
    print(f"\nwrote {args.out}")
    return 0


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    raise SystemExit(main())
