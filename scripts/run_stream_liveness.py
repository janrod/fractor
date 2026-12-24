#!/usr/bin/env python3
"""Liveness fuzzer for stream sessions (O5-2): Pat-shaped exchanges across the protosim matrix.

Why: on the bench (2026-10-24, the deep Pat re-fly) a stream session stopped moving bytes for 14 min
while both ends kept exchanging KEEPALIVEs, and the logs hold frame types only, so the cause has to be
reproduced. Each run is `arq.protosim.run_stream_one`: the real `TurnSession` and `AdaptiveLink` over
the replay channel, a Pat-like host at each end (127-byte writes, Pat's 7x throttle, BUFFER as the
TNC counts it), and a B2F exchange (banners, proposal, message, FF, FQ, close). `sim`.

A run FAILS when it stalls (host bytes outstanding and no progress for `--stall-s`), does not
complete, breaks integrity, or raises.

    python scripts/run_stream_liveness.py --seeds 16 --jobs 8 --out results/stream_liveness.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def scenarios():
    from arq import protosim as ps
    return (ps.default_scenarios() + ps.deep_fade_scenarios() + ps.fade_duration_scenarios())


def _one(job):
    name, seed, msg_bytes, stall_s = job
    from arq import protosim as ps
    sc = next(s for s in scenarios() if s.name == name)
    r = ps.run_stream_one(sc, seed, msg_bytes=msg_bytes, stall_s=stall_s)
    r["msg_bytes"] = msg_bytes
    return r


def failed(r: dict) -> bool:
    return bool(r["stalled"] or not r["completed"] or not r["integrity"] or r["exception"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--seed0", type=int, default=1)
    ap.add_argument("--msg-bytes", type=int, nargs="+", default=[370, 3000])
    ap.add_argument("--scenario", action="append", default=None)
    ap.add_argument("--stall-s", type=float, default=600.0)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    names = a.scenario or [s.name for s in scenarios()]
    jobs = [(n, s, m, a.stall_s) for n in names for m in a.msg_bytes
            for s in range(a.seed0, a.seed0 + a.seeds)]
    if a.jobs > 1:
        import multiprocessing as mp
        with mp.get_context("spawn").Pool(a.jobs, maxtasksperchild=4) as pool:
            rows = pool.map(_one, jobs, chunksize=1)
    else:
        rows = [_one(j) for j in jobs]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(rows, indent=1))
    print("sim: stream sessions, Pat-shaped B2F, protosim replay channel")
    print(f"{'scenario':28s} {'msg':>5s} {'n':>3s} {'done':>5s} {'stall':>5s} {'integ':>5s} {'exc':>4s} "
          f"{'max stall s':>11s}")
    for n in names:
        for m in a.msg_bytes:
            rr = [r for r in rows if r["scenario"] == n and r["msg_bytes"] == m]
            print(f"{n:28s} {m:5d} {len(rr):3d} {sum(r['completed'] for r in rr):5d} "
                  f"{sum(r['stalled'] for r in rr):5d} {sum(not r['integrity'] for r in rr):5d} "
                  f"{sum(bool(r['exception']) for r in rr):4d} {max(r['max_stall_s'] for r in rr):11.0f}")
    bad = [r for r in rows if failed(r)]
    print(f"\nfailing runs: {len(bad)} of {len(rows)}")
    for r in bad[:20]:
        print(f"  {r['scenario']} seed {r['seed']} msg {r['msg_bytes']}: done={r['completed']} "
              f"stall={r['max_stall_s']} s at {r['stall_at_s']} s, states={r['states']}, "
              f"unacked={r['unacked_end']}, exc={r['exception']}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
