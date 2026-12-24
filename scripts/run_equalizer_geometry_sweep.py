#!/usr/bin/env python3
"""Is the 64-QAM fading wall a geometry choice rather than a physics limit? — lever 3.

Speed roadmap lever 3 (`docs/archive/project_tracker.md`). `run_csi_wall_diagnosis.py` narrowed the
question: on AWGN every 64-QAM rung including r3/4 at 7881 bps decodes bit-exact from +18 dB,
so constellation, code and turbo loop are sound. On a Watterson channel the same rung floors
at FER 0.36-0.64, and handing the receiver **perfect decisions** barely moves it. That rules
out channel-estimation error, and it rules out the constellation. What is left is the
equalizer's ability to invert a time-varying, frequency-selective channel — which is a
question about its *geometry*:

``n_taps``
    Delay spread the equalizer can cover. 4 taps is 1.7 ms at 2400 baud, so it covers `good`
    (0.5 ms) but not `poor` (2 ms), and only just covers `moderate` (1 ms) once the RRC's own
    spreading is counted.
``half_window``
    Symbols of context per equalized symbol. Longer sees more of the channel, and on a slow
    path costs nothing because the channel barely moves across it.
``pilot_len``
    Training per cluster. It has a hard floor — least squares needs ``2*n_taps - 1`` known
    symbols in a row to estimate ``n_taps`` taps — so **asking for more taps forces longer
    pilots**, and longer pilots cost rate. Sizing pilots to the taps is therefore part of the
    experiment, not a detail: a taps setting whose pilots do not support it silently stops
    tracking the channel (that guard is `modem/turbo_qam.py`, and getting it wrong once made
    n_taps 7-10 decode to noise).

Because more taps costs rate, **FER is the wrong scoreboard** and the sweep ranks on expected
delivered goodput through the real burst structure — the same criterion the rate controller
now uses. A geometry that halves FER while costing a fifth of the rate has to prove it.

These parameters were each chosen once, for 16-QAM, and never re-swept together. That is the
specific thing `docs/archive/project_tracker.md` "Design lens" says to go looking for: a
one-factor-at-a-time choice that nobody had reason to revisit, in a space too dull for a human
to sweep by hand and cheap for a machine to sweep exhaustively. The matching risk is named
there too — this is optimisation against a simulator, and it is owed a real-path sample.

Usage:
    python scripts/run_equalizer_geometry_sweep.py --blocks 64
    python scripts/run_equalizer_geometry_sweep.py --blocks 128 --snr 18 26
See docs/archive/project_tracker.md (speed roadmap lever 3).
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
import time
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Pin each worker to one BLAS thread, BEFORE numpy is imported — inlined rather than
# imported from a helper precisely because it must run first, and an import that pulls in
# numpy on the way would be too late. These sweeps are embarrassingly parallel across
# processes, so NumPy's own threading inside each worker is pure contention: measured 4
# workers x 4 BLAS threads on 4 vCPUs (load 14), and pinning to 1 thread each made an
# identical workload **2.4x faster** back-to-back under the same background load. The effect
# grows with core count, so this matters more on a big machine, not less.
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

from arq.airtime import CostModel
from channel_sim import get_profile
from channel_sim.awgn import add_snr4k_noise, tx_power
from channel_sim.watterson import WattersonChannel
from modem.turbo_qam import QAMTurboConfig, QAMTurboLink, build_qam_link

SYMBOL_RATE = 2400.0
# (The Es/N0 <-> SNR@4k offset that used to live here is now inside
# channel_sim.awgn.snr4k_noise_var -- one implementation of the convention, P1 E3.)

# (label, constellation, code rate, n_kept). 16-QAM r3/4 is the control and the rung to beat:
# it is what the goodput criterion selects today on `good` above +12 dB.
RUNGS = [
    ("16qam-r34 (incumbent)", "16qam", "3/4", None),
    ("64qam-r23", "64qam", "2/3", None),
    ("64qam-r34", "64qam", "3/4", None),
]


def _pilot_for(n_taps: int, floor: int = 12) -> int:
    """Shortest pilot run that can actually estimate ``n_taps`` taps, never below the default.

    ``QAMTurboLink._min_run_for`` is the estimator's own requirement; calling it rather than
    restating ``2*n_taps - 1`` keeps this sweep from drifting away from the receiver it is
    supposed to be measuring.
    """
    return max(floor, QAMTurboLink._min_run_for(n_taps))


def _run(task):
    """FER, BER and delivered goodput of one geometry at one operating point."""
    label, cst, rate, n_kept, prof, snr, n_taps, half_window, n_blocks, seed, burst = task
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    pilot = _pilot_for(n_taps)
    cfg = QAMTurboConfig(constellation=cst, code_rate=rate, n_kept=n_kept,
                         preamble_len=60, pilot_len=pilot, data_block=96,
                         n_taps=n_taps, half_window=half_window, n_turbo=10)
    link = build_qam_link(cfg)
    code = link.code
    P = get_profile(prof)
    bps = code.k / link.frame_symbols() * SYMBOL_RATE
    fe, be = 0, 0.0
    for b in range(n_blocks):
        # Same seeding as the goodput campaign, so a geometry measured here sits on the same
        # channel realizations the ladder's FER surface was measured on.
        rng = np.random.default_rng(seed + 100003 * int(round(snr * 10)) + b)
        m = rng.integers(0, 2, code.k)
        stream, meta = link.modulate(m)
        # SNR reference = the TRANSMIT power, measured before the channel
        # (review 2026-09-05 R3): referencing the FADED power renormalises every
        # frame to its own fade and divides the flat-fading outage out of the
        # curve -- 7.6 dB at FER 0.05 (rung 3, `good`, 2400 sps, N=200).
        p_tx = tx_power(stream)
        faded = WattersonChannel(P, fs=SYMBOL_RATE, rng=rng).apply(stream)
        y, s2 = add_snr4k_noise(faded, p_tx, snr, SYMBOL_RATE, rng)
        r = link.demodulate(y, meta, noise_var=s2)
        fe += int(np.any(r.message_bits != m))
        be += float(np.mean(r.message_bits != m))
    fer = fe / n_blocks
    gp = CostModel().goodput_bps(bps, burst, fer, code.k)
    return (label, prof, snr, n_taps, half_window, pilot, bps, fer, be / n_blocks, gp)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blocks", type=int, default=64)
    ap.add_argument("--profiles", nargs="*", default=["good", "moderate"])
    ap.add_argument("--snr", nargs="*", type=float, default=[26.0])
    ap.add_argument("--taps", nargs="*", type=int, default=[4, 6, 8, 10])
    ap.add_argument("--windows", nargs="*", type=int, default=[8, 12, 16, 20])
    ap.add_argument("--burst", type=int, default=16)
    ap.add_argument("--seed", type=int, default=20260826)
    ap.add_argument("--jobs", type=int, default=0)
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    args.outdir.mkdir(parents=True, exist_ok=True)

    tasks = [(lbl, c, r, nk, prof, snr, nt, hw, args.blocks, args.seed, args.burst)
             for prof in args.profiles for snr in args.snr
             for lbl, c, r, nk in RUNGS
             for nt in args.taps for hw in args.windows]
    jobs = args.jobs or mp.cpu_count()
    print(f"Equalizer geometry sweep — {len(RUNGS)} rungs x {len(args.taps)} taps x "
          f"{len(args.windows)} windows x {len(args.profiles)} profiles x "
          f"{len(args.snr)} SNR, {args.blocks} blocks/point, {jobs} workers")
    print("Pilots are sized to what the estimator needs (2*n_taps - 1 known symbols in a "
          "row),\nso more taps costs rate — hence the ranking is delivered goodput at burst "
          f"{args.burst}, not FER.\n")

    # Checkpoint every point as it lands. This sweep runs for hours and the first version
    # printed nothing until the end, so an interruption cost the whole run — the same lesson
    # the goodput campaign had already taught once.
    ckpt = args.outdir / "equalizer_geometry_points.jsonl"
    t0, got = time.time(), []
    with mp.Pool(jobs) as pool, ckpt.open("a") as fh:
        for i, r in enumerate(pool.imap_unordered(_run, tasks, chunksize=1), 1):
            got.append(r)
            fh.write(json.dumps({"label": r[0], "profile": r[1], "snr": r[2], "n_taps": r[3],
                                 "half_window": r[4], "pilot_len": r[5], "info_bps": r[6],
                                 "fer": r[7], "ber": r[8], "goodput_bps": r[9],
                                 "blocks": args.blocks, "burst": args.burst}) + "\n")
            fh.flush()
            if i % 10 == 0 or i == len(tasks):
                el = time.time() - t0
                print(f"  {i}/{len(tasks)}  {el:5.0f}s elapsed  "
                      f"{el / i * (len(tasks) - i):5.0f}s left", flush=True)

    out = {"blocks": args.blocks, "burst": args.burst,
           "evidence": "sim", "snr_convention": "transmit_power", "points": {}}
    for prof in args.profiles:
        for snr in args.snr:
            print(f"\n=== {prof} @ {snr:+.0f} dB SNR@4k ===")
            print(f"  {'rung':<22} {'taps':>4} {'win':>4} {'pilot':>5} {'bps':>6} "
                  f"{'FER':>6} {'BER':>7} {'goodput':>8}")
            for lbl, *_ in RUNGS:
                rows = sorted((r for r in got if r[0] == lbl and r[1] == prof and r[2] == snr),
                              key=lambda r: -r[9])
                base = next((r for r in rows if r[3] == 4 and r[4] == 8), None)
                for r in rows:
                    star = " <-- best" if r is rows[0] else ""
                    if base is not None and r is rows[0] and base is not rows[0]:
                        star += f"  ({r[9] / base[9]:.2f}x the 4/8 default)"
                    print(f"  {lbl:<22} {r[3]:>4} {r[4]:>4} {r[5]:>5} {r[6]:>6.0f} "
                          f"{r[7]:>6.3f} {r[8]:>7.4f} {r[9]:>8.0f}{star}")
                    out["points"][f"{prof}/{snr:+.0f}/{lbl}/{r[3]}t{r[4]}w"] = {
                        "bps": r[6], "fer": r[7], "ber": r[8], "goodput_bps": r[9],
                        "pilot_len": r[5]}
                print()

    dst = args.outdir / "equalizer_geometry_sweep.json"
    dst.write_text(json.dumps(out, indent=2, default=float))
    print(f"Summary written to {dst}")
    print("A geometry only counts if it beats the incumbent rung's goodput, not just its own "
          "default.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
