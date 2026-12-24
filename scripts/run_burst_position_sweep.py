#!/usr/bin/env python3
"""Where in a burst do frames die, and how does that move with fade rate? (H5)

H5 records a **43% burst-size collapse from 0.1 Hz to 5 Hz Doppler** with no mechanism
attached. 2026-09-23 added the first real-path evidence: rung v4-7 delivered **8/8** frames in
a 10.7 s burst to taiwan and **12/16** in a 21.8 s burst to the Philippines, and the four
losses were **not** spread evenly — they clustered at the end (frames 8 and 13–15). That is
the difference between "a burst has a failure rate" and "a burst has a failure *profile*",
and only the second tells you what to cap burst length at.

This measures the profile: for a given rung and channel, the probability that frame *i* of
an *N*-frame burst decodes, as a function of its position. One acquisition serves the whole
burst, so a frame late in a long burst is further from the sync the receiver established
and deeper into whatever the channel did since.

**What would make this uninteresting:** a flat profile. If frame 15 fails as often as frame
0, burst length costs nothing per se and H5's collapse is about total airtime rather than
position, which is a different fix (retransmission strategy, not a cap).

Usage::

    python scripts/run_burst_position_sweep.py --rung v4-7 --burst 16 --profiles good,moderate
    python scripts/run_burst_position_sweep.py --rung 3 --burst 16 --snr 6 --trials 32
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

from channel_sim import get_profile  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from channel_sim.watterson import WattersonChannel  # noqa: E402


def sweep(rung: int, burst: int, snr: float, profile: str | None,
          trials: int, cfo_hz: float, seed: int) -> dict:
    from arq.phy import RungLink
    import run_active_sounding as ras

    link = RungLink(rung)
    fs = float(link.fs)
    k = link.k
    hits = np.zeros(burst, dtype=int)
    airtimes = []

    for t in range(trials):
        rng = np.random.default_rng((seed, _v4(rung), t, int(snr * 10) + 1000))
        msgs = [ras.frame_bits(rung, k, i) for i in range(burst)]
        audio = ras.render_repeats(link, msgs)
        airtimes.append(audio.size / fs)
        if cfo_hz:
            n = np.arange(audio.size)
            audio = (hilbert(np.asarray(audio, dtype=float))
                     * np.exp(2j * np.pi * cfo_hz * n / fs)).real.astype(np.float32)
        p_tx = tx_power(audio)
        if profile:
            faded = WattersonChannel(get_profile(profile), fs=fs, rng=rng).apply(
                hilbert(np.asarray(audio, dtype=float)))
            audio = np.real(faded).astype(np.float32)
        rx, _s2 = add_snr4k_noise(audio, p_tx, snr, fs, rng)
        got, _info = link.receive_burst(np.asarray(rx, dtype=np.float32), burst)
        for i in range(burst):
            if i < len(got) and got[i].bits is not None:
                bits = np.asarray(got[i].bits)[:k]
                if np.array_equal(bits, msgs[i]):
                    hits[i] += 1
    return {
        "rung": rung, "burst": burst, "snr4k_db": snr,
        "profile": profile or "awgn", "trials": trials, "cfo_hz": cfo_hz,
        "airtime_s": round(float(np.mean(airtimes)), 2),
        "p_by_position": [round(h / trials, 4) for h in hits.tolist()],
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--rung", type=int, default=13)
    p.add_argument("--burst", type=int, default=16)
    p.add_argument("--snr", type=float, default=8.0)
    p.add_argument("--profiles", default="good,moderate,poor,flutter",
                   help="comma-separated; 'awgn' means no channel")
    p.add_argument("--trials", type=int, default=32)
    p.add_argument("--cfo-hz", type=float, default=8.0)
    p.add_argument("--seed", type=int, default=20260923)
    p.add_argument("--out", default="results/burst_position.json")
    args = p.parse_args(argv)

    out = []
    for prof in [x.strip() for x in args.profiles.split(",") if x.strip()]:
        channel = None if prof == "awgn" else prof
        rec = sweep(args.rung, args.burst, args.snr, channel,
                    args.trials, args.cfo_hz, args.seed)
        out.append(rec)
        ps = rec["p_by_position"]
        print(f"\n=== rung {args.rung}, burst {args.burst} ({rec['airtime_s']}s), "
              f"{args.snr:+.1f} dB@4k, {prof}, {args.trials} trials")
        print("  pos " + " ".join(f"{i:>4}" for i in range(args.burst)))
        print("  P   " + " ".join(f"{v:>4.2f}" for v in ps))
        first, last = np.mean(ps[: args.burst // 2]), np.mean(ps[args.burst // 2:])
        print(f"  first half {first:.3f}   second half {last:.3f}   "
              f"drop {first - last:+.3f}")
        if first - last > 0.15:
            print("  -> POSITIONAL: late frames die more. Capping burst length helps.")
        elif abs(first - last) <= 0.05:
            print("  -> FLAT: position costs nothing; the collapse is about total "
                  "airtime, not burst length.")
        else:
            print("  -> weakly positional.")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
    print(f"\nwrote {args.out}")
    return 0


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    raise SystemExit(main())
