#!/usr/bin/env python3
"""Pat's close at depth: seconds from Pat's FQ to the TNC's DISCONNECTED. `sim`.

Deep re-fly 4 (`RF-bench` 2026-10-25, `stream_followups_defaults_2026-10-25.md`): the message crossed bit-exact, Pat
wrote FQ and DISCONNECT, BUFFER read 3 for 60 s, and Pat aborted with "disconnect timeout". The TNC answers
DISCONNECTED once BUFFER (the host's bytes not yet acknowledged) is 0 or the session ends (VARA: "disconnect once
the TX buffer is empty"). In protosim the host stops being polled once its FQ closes the session, so the interval
measured is FQ's write to the session's end (`run_stream_one`'s `t_end_s`), the instant DISCONNECTED reaches Pat. The owner's plan
(DECISIONS 2026-10-25): measure, then a DISCONNECT on the last burst, then a TCP-style release only if needed.

    python scripts/run_pat_close.py --seeds 16 --jobs 8
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PAT_WAIT_S = 60.0
SCENARIOS = ("static+4", "static-15-robust", "fade+6-to--6@10s", "h6-static0")


def _one(job):
    name, seed, msg = job
    from arq import protosim as ps
    sc = next(s for s in ps.default_scenarios() + ps.deep_fade_scenarios() if s.name == name)
    marks: dict = {}
    orig = ps._PatHost.exchange

    def exchange(self):
        n = orig(self)
        clk = getattr(self.sess, "clock", None)
        if self.close and clk is not None:
            t = float(clk())
            marks.setdefault("fq", t)
        return n

    ps._PatHost.exchange = exchange
    try:
        r = ps.run_stream_one(sc, seed, msg_bytes=msg)
    finally:
        ps._PatHost.exchange = orig
    close = (float(r["t_end_s"]) - marks["fq"]) if r["completed"] and "fq" in marks else None
    return dict(name=name, seed=seed, done=bool(r["completed"]), close=close)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--msg-bytes", type=int, default=370)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--scenario", action="append", default=None)
    a = ap.parse_args(argv)
    import multiprocessing as mp
    import numpy as np
    names = a.scenario or list(SCENARIOS)
    jobs = [(n, s, a.msg_bytes) for n in names for s in range(1, a.seeds + 1)]
    with mp.get_context("spawn").Pool(a.jobs, maxtasksperchild=4) as pool:
        rows = pool.map(_one, jobs, chunksize=1)
    print(f"sim: Pat-shaped stream sessions, {a.msg_bytes} B; seconds from FQ to the session's end")
    print(f"{'scenario':26s} {'closed':>7s} {'median':>7s} {'max':>7s}  over {PAT_WAIT_S:.0f} s")
    for n in names:
        c = [r["close"] for r in rows if r["name"] == n and r["close"] is not None]
        k = sum(1 for r in rows if r["name"] == n)
        print(f"{n:26s} {len(c):3d}/{k:<3d} {np.median(c) if c else float('nan'):7.1f} "
              f"{max(c) if c else float('nan'):7.1f}  {sum(x > PAT_WAIT_S for x in c)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
