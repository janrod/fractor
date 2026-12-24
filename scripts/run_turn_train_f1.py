#!/usr/bin/env python3
"""F1 of the turn layer: a block train keeps the block's FER, under clock offset (`prd_turn_layer_2026-11-09.md` §3.3,
§6 F1, Step 0a). `passband-sim`.

Each trial keys N random-payload 972-bit DATA blocks behind one preamble on a robust rung, passes them through a
Watterson profile at the rung's floor (or a dB below) with the 8 Hz dial offset the retry tests use, then applies the
receiver's clock arm: a common clock, the received audio resampled by 1 ± 50e-6 or 1 ± 100e-6 (two sound cards), or a
CFO ramp of ±1 Hz/min. The receiver is `RungLink.receive_burst` with trains on (the station's receiver: timing retry and
the decision-directed retry as shipped). A block counts when its decoded bits equal the sent bits.

    python scripts/run_turn_train_f1.py --out rows.jsonl [--rungs 7 8 9] [--seeds 1024] [--seed0 0] [--jobs 10]
    python scripts/run_turn_train_f1.py --analyse rows.jsonl [more.jsonl ...]

The falsifier, written before the run (§6 F1): it fires if the last block's FER exceeds the first's by more than 0.03
at either SNR (McNemar one-sided p < 0.05), or the train's per-block FER exceeds the N = 1 frame's by 0.03, on any
channel or clock arm; or any block after the first on the ±100 ppm arm decodes below 0.80 of its N = 1 rate.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from functools import partial  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

#: The train length per rung at the 60 s slot (§3.8).
N_MAX = {7: 3, 8: 10, 9: 5}
CHANNELS = ("ccir_moderate", "ccir_good")
OFFSETS_DB = (0.0, -1.0)
#: Receiver clock arms: (name, resample ppm, CFO ramp Hz per minute).
ARMS = (("common", 0.0, 0.0), ("+50ppm", 50.0, 0.0), ("-50ppm", -50.0, 0.0), ("+100ppm", 100.0, 0.0),
        ("-100ppm", -100.0, 0.0), ("+1Hz/min", 0.0, 1.0), ("-1Hz/min", 0.0, -1.0))
ARM = {a[0]: a for a in ARMS}


def trial(job: tuple) -> dict:
    """One train (or lone frame) through the channel and the clock arm; which blocks decoded exactly."""
    rung, channel, off_db, arm, n, seed = job
    from scipy.signal import hilbert, resample

    from arq.frame import Frame, FrameType
    from arq.phy import RungLink
    from arq.rate_control import DEFAULT_LADDER
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    rng = np.random.default_rng(1_000_003 * rung + seed)
    L = RungLink(rung)
    fs = float(L.fs)
    frames = [Frame(FrameType.DATA, seq=108 * j, session_id=1,
                    payload=bytes(rng.integers(0, 256, 108, dtype=np.uint8))) for j in range(n)]
    bits = [f.to_bits(L.k) for f in frames]
    x = np.asarray(L.transmit_burst(bits), dtype=float)
    x = np.concatenate([np.zeros(int(fs)), x, np.zeros(int(0.5 * fs))])
    snr = float(DEFAULT_LADDER[rung].snr_floor_db) + off_db
    ch = compose(make_profile(channel, fs, snr4k_db=snr, seed=seed, single_shot=True),
                 partial(dial_offset_hz, fs=fs, offset_hz=8.0))
    y = np.asarray(ch(x), dtype=float)
    _name, ppm, ramp = ARM[arm]
    if ppm:
        y = resample(y, int(round(y.size * (1.0 + ppm * 1e-6))))
    if ramp:
        t = np.arange(y.size) / fs
        y = np.real(hilbert(y) * np.exp(1j * np.pi * (ramp / 60.0) * t * t))
    rx, _info = L.receive_burst(y, n)
    ok = [bool(r.bits is not None and np.array_equal(np.asarray(r.bits)[:L.k], b)) for r, b in zip(rx, bits)]
    return {"rung": rung, "channel": channel, "off_db": off_db, "arm": arm, "n": n, "seed": seed, "ok": ok}


def jobs(rungs, seeds: int, seed0: int) -> list[tuple]:
    out = []
    for seed in range(seed0, seed0 + seeds):
        for rung in rungs:
            for channel in CHANNELS:
                for off in OFFSETS_DB:
                    for arm, *_ in ARMS:
                        for n in (1, N_MAX[rung]):
                            out.append((rung, channel, off, arm, n, seed))
    return out


def _mcnemar_one_sided(b: int, c: int) -> float:
    """P(X >= b) for X ~ Binomial(b + c, 1/2): the one-sided exact McNemar test that the last block fails more often
    than the first (b = first ok and last failed, c = the reverse)."""
    from math import comb
    m = b + c
    if m == 0:
        return 1.0
    return sum(comb(m, k) for k in range(b, m + 1)) / 2.0 ** m


def analyse(paths: list[str]) -> int:
    rows = [json.loads(line) for p in paths for line in open(p)]
    cells: dict = {}
    for r in rows:
        cells.setdefault((r["rung"], r["channel"], r["off_db"], r["arm"], r["n"]), []).append(r["ok"])
    fired = []
    print(f"{'rung':>4} {'channel':>9} {'snr':>5} {'arm':>9} | {'N=1 FER':>8} | {'N':>3} {'first':>6} {'last':>6} "
          f"{'per-blk':>8} {'McN p':>7} | verdict")
    for (rung, channel, off, arm, n), oks in sorted(cells.items()):
        if n == 1:
            continue
        lone = cells.get((rung, channel, off, arm, 1), [])
        fer1 = 1.0 - float(np.mean([o[0] for o in lone])) if lone else float("nan")
        a = np.asarray(oks, dtype=bool)
        first, last = 1.0 - a[:, 0].mean(), 1.0 - a[:, -1].mean()
        per = 1.0 - a.mean()
        b = int(np.sum(a[:, 0] & ~a[:, -1]))
        c = int(np.sum(~a[:, 0] & a[:, -1]))
        p = _mcnemar_one_sided(b, c)
        why = []
        if last - first > 0.03 and p < 0.05:
            why.append("last block worse than first")
        if per - fer1 > 0.03:
            why.append("train per-block FER above the lone frame's")
        if arm in ("+100ppm", "-100ppm") and lone:
            rate1 = float(np.mean([o[0] for o in lone]))
            later = a[:, 1:].mean(axis=0)
            if rate1 > 0 and np.any(later < 0.80 * rate1):
                why.append("a later block below 0.80 of the lone rate")
        if why:
            fired.append((rung, channel, off, arm, why))
        print(f"{rung:>4} {channel:>9} {off:>+5.1f} {arm:>9} | {fer1:>8.3f} | {n:>3} {first:>6.3f} {last:>6.3f} "
              f"{per:>8.3f} {p:>7.3f} | {'FIRES: ' + '; '.join(why) if why else 'holds'}  ({a.shape[0]} trains)")
    print()
    print("F1 FIRES" if fired else "F1 holds", f"({len(fired)} cells)" if fired else "")
    return 1 if fired else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=None)
    ap.add_argument("--rungs", type=int, nargs="+", default=list(N_MAX))
    ap.add_argument("--seeds", type=int, default=1024)
    ap.add_argument("--seed0", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--analyse", nargs="+", default=None)
    a = ap.parse_args(argv)
    if a.analyse:
        return analyse(a.analyse)
    if not a.out:
        ap.error("--out is required to run")
    js = jobs(a.rungs, a.seeds, a.seed0)
    print(f"{len(js)} trials on {a.jobs} workers -> {a.out}", flush=True)
    with Pool(a.jobs, maxtasksperchild=50) as pool, open(a.out, "a") as f:
        for i, r in enumerate(pool.imap_unordered(trial, js, chunksize=4)):
            f.write(json.dumps(r) + "\n")
            if (i + 1) % 500 == 0:
                f.flush()
                print(f"  {i + 1}/{len(js)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
