#!/usr/bin/env python3
"""Establishment time at depth against Pat's connect timeout. `sim`.

Deep re-fly 6 (`RF-bench` 2026-10-25, `refly6_connect_at_depth_2026-10-25.md`): Pat gave up 157 s after its CONNECT
("connect timeout") while the station was still establishing. This measures, in protosim's Pat-shaped stream sessions
(`arq.protosim.run_stream_one`), the seconds from the session's start (its first CONNECT, virtual time 0) to the
moment the initiator's session is open (the TNC's CONNECTED to Pat), per scenario, and how many exceed Pat's timeout.
On the radios the station's start-up comes first (drive calibration, CW ID, listen-before-talk: 41 s on re-fly 6),
and Pat's clock includes it.

    python scripts/run_connect_time.py --seeds 16 --jobs 8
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

PAT_CONNECT_S = 157.0
STATIC = ("static+4", "static-15-robust", "h6-static0", "fade+6-to--6@10s")
ASYM = (("s0-ba3r", 0.0, -3.0), ("s-4-ba4r", -4.0, -4.0))


def _scenario(name):
    from arq import protosim as ps
    for n, snr, ba in ASYM:
        if n == name:
            return ps.Scenario.static(n, snr, ba_offset_db=ba, robust_control=True)
    return next(s for s in ps.default_scenarios() + ps.deep_fade_scenarios() if s.name == name)


def _one(job):
    name, seed = job
    from arq import protosim as ps
    from arq import turn as T
    marks: dict = {}
    orig = T.TurnSession.advance

    def adv(self):
        out = orig(self)
        clk = getattr(self, "clock", None)
        if self.role is T.TurnRole.INITIATOR and clk is not None:
            t = float(clk())
            if self.in_session:
                marks.setdefault("open", t)
        return out

    T.TurnSession.advance = adv
    try:
        ps.run_stream_one(_scenario(name), seed, msg_bytes=370)
    finally:
        T.TurnSession.advance = orig
    return dict(name=name, seed=seed, t=marks.get("open"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args(argv)
    import multiprocessing as mp
    import numpy as np
    names = list(STATIC) + [n for n, _s, _b in ASYM]
    jobs = [(n, s) for n in names for s in range(1, a.seeds + 1)]
    with mp.get_context("spawn").Pool(a.jobs, maxtasksperchild=4) as pool:
        rows = pool.map(_one, jobs, chunksize=1)
    print("sim: Pat-shaped stream sessions; seconds from the session start to its open")
    print(f"{'scenario':24s} {'opened':>7s} {'median':>7s} {'max':>7s}  over {PAT_CONNECT_S:.0f} s")
    for n in names:
        c = [r["t"] for r in rows if r["name"] == n and r["t"] is not None]
        k = sum(1 for r in rows if r["name"] == n)
        print(f"{n:24s} {len(c):3d}/{k:<3d} {np.median(c) if c else float('nan'):7.1f} "
              f"{max(c) if c else float('nan'):7.1f}  {sum(x > PAT_CONNECT_S for x in c) + (k - len(c))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
