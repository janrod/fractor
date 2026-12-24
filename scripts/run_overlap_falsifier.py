#!/usr/bin/env python3
"""H-overlap falsifier (`docs/reference/prd_insession_collision_2026-10-23.md` §4): both-keyed intervals in
Pat-shaped stream sessions at depth, with and without a late-resolving peer. `sim`.

Each run is `arq.protosim.run_stream_one` (the real TurnSession and AdaptiveLink, Pat-like hosts) on a
static robust-control channel. `--late` injects the bench's failure: the chosen station's window resolves
up to `max_s` seconds late on a fraction `p` of its windows, so its key-down slips. The PRD's pass rule:
no interval with both ends keyed (> 0.5 s, below that is a reply keyed as the peer's burst ends), every
session bit-exact, and the median session time at most 1.10x today's at zero injected delay.

    python scripts/run_overlap_falsifier.py --seeds 8 --jobs 8 --out results/overlap_falsifier.json
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ARMS = {"none": None, "resp-late": ("responder", 0.3, 20.0), "init-late": ("initiator", 0.3, 20.0),
        "loss10": None}   # 10% of frames lost: missed turns, both ends timing out (the bench's 2026-10-24 case)
#: The rule under test (`TurnConfig`): R = defer_late_reply, default-on since 2026-10-25. Y (responder_answers_only)
#: was deleted at the v8 flip after it fired the turn layer's F11 (`turn_layer_4b_2026-11-10.md`).
RULES = {"off": (("defer_late_reply", False),),
         "R": (("defer_late_reply", True),)}


def _one(job):
    snr, arm, seed, msg, rules = job
    from arq import protosim as ps
    sc = ps.Scenario.static(f"static{snr:+g}-robust", float(snr), robust_control=True,
                            payload_bytes=msg, max_virtual_s=7200.0, turn_overrides=RULES[rules],
                            p_loss=0.1 if arm == "loss10" else 0.0)
    r = ps.run_stream_one(sc, seed, msg_bytes=msg, late_resolve=ARMS[arm])
    r.update(snr=snr, arm=arm, msg_bytes=msg, rules=rules)
    return r


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--snrs", type=float, nargs="+", default=[-3.0, -6.0])
    ap.add_argument("--arms", nargs="+", default=list(ARMS))
    ap.add_argument("--rules", nargs="+", default=list(RULES))
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--msg-bytes", type=int, default=2000)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    jobs = [(s, arm, seed, a.msg_bytes, ru) for ru in a.rules for s in a.snrs for arm in a.arms
            for seed in range(1, a.seeds + 1)]
    if a.jobs > 1:
        import multiprocessing as mp
        with mp.get_context("spawn").Pool(a.jobs, maxtasksperchild=4) as pool:
            rows = pool.map(_one, jobs, chunksize=1)
    else:
        rows = [_one(j) for j in jobs]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(rows, indent=1))
    print("sim: Pat-shaped stream sessions, static robust-control channel, protosim replay")
    print(f"{'rules':5s} {'snr':>5} {'arm':10s} {'n':>2} {'done':>4} {'integ':>5} {'both-keyed runs':>15} {'intervals':>9} "
          f"{'seconds':>8} {'median t_end s':>14}")
    for ru in a.rules:
      for s in a.snrs:
        for arm in a.arms:
            rr = [r for r in rows if r["snr"] == s and r["arm"] == arm and r["rules"] == ru]
            done = [r["t_end_s"] for r in rr if r["completed"]]
            print(f"{ru:5s} {s:5.0f} {arm:10s} {len(rr):2d} {sum(r['completed'] for r in rr):4d} "
                  f"{sum(r['integrity'] for r in rr):5d} {sum(r['both_keyed_n'] > 0 for r in rr):15d} "
                  f"{sum(r['both_keyed_n'] for r in rr):9d} {sum(r['both_keyed_s'] for r in rr):8.1f} "
                  f"{statistics.median(done) if done else float('nan'):14.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
