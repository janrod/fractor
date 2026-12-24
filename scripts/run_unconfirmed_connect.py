#!/usr/bin/env python3
"""BACKLOG 3e: a responder whose CONNECT_ACK was lost never hears the initiator's robust re-CONNECT. `sim`.

Deep re-fly 5 (`RF-bench` 2026-10-25, `refly5_reverse_establishment_2026-10-25.md`): the responder accepted the
first coherent CONNECT, its CONNECT_ACK died on the weak leg, and it sat in session while the initiator escalated
through H-ctl's robust CONNECT tiers; no session in 6.5 min. `AdaptiveLink.robust_connect_while_unconfirmed` (off
since 2026-09-29) adds a robust-CONNECT pass for a responder that has heard only CONNECTs since answering one. On
2026-09-29 it rescued the asymmetric arms (4/40 -> 24/40) but went mixed on top of the short-control switches
(`s0-ba2r` 0.92x) when a robust re-CONNECT was rung 18 (~111 s). Since W-v5 B4 the re-CONNECT climbs H-ctl's tiers
(rung 7 first, 6.5 s), so the measurement is re-run on today's tree.

FALSIFIER, written before the run. Default-on fails if, against off, at the same seeds:
  * any arm completes fewer sessions (beyond one seed);
  * any arm's median elapsed time over sessions both arms complete exceeds 1.05x;
  * any invariant is violated, or any completed session is not bit-exact.

    python scripts/run_unconfirmed_connect.py --seeds 8 --jobs 8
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

ASYM = (("s+2-ba6r", 2.0, -6.0), ("s+1-ba4r", 1.0, -4.0), ("s0-ba3r", 0.0, -3.0), ("s0-ba2r", 0.0, -2.0),
        ("s-4-ba4r", -4.0, -4.0))


def scenarios(matrix: bool):
    from arq import protosim as ps
    out = [ps.Scenario.static(n, snr, ba_offset_db=ba, robust_control=True) for n, snr, ba in ASYM]
    return out + (list(ps.default_scenarios()) if matrix else [])


def _one(job):
    name, seed, on, matrix = job
    from arq import protosim as ps
    import arq.wallclock_sim as wcs
    sc = next(s for s in scenarios(matrix) if s.name == name)
    orig = wcs.build_stations

    def build(*a, **k):
        st = orig(*a, **k)
        for s in st:
            s.link.robust_connect_while_unconfirmed = on
        return st

    wcs.build_stations = build
    ps._wcs.build_stations = build
    try:
        r = ps.run_one(sc, seed)
    finally:
        wcs.build_stations = orig
        ps._wcs.build_stations = orig
    return dict(name=name, seed=seed, on=on, done=bool(r["delivery_complete"]),
                exact=bool(r.get("bit_exact")), t=float(r["elapsed_virtual_s"]),
                ok=all(v["ok"] for v in r["invariants"].values()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--no-matrix", action="store_true")
    ap.add_argument("--scenario", action="append", default=None)
    ap.add_argument("--per-seed", action="store_true")
    a = ap.parse_args(argv)
    import multiprocessing as mp
    import numpy as np
    matrix = not a.no_matrix
    picked = [s for s in scenarios(matrix) if a.scenario is None or s.name in a.scenario]
    jobs = [(s.name, seed, on, matrix) for s in picked for seed in range(1, a.seeds + 1)
            for on in (False, True)]
    with mp.get_context("spawn").Pool(a.jobs, maxtasksperchild=4) as pool:
        rows = pool.map(_one, jobs, chunksize=1)
    print("sim: protosim one-shot sessions, robust_connect_while_unconfirmed off vs on")
    print(f"{'scenario':28s} {'done off/on':>12s} {'median both, off -> on':>26s} {'ratio':>6s}  viol/inexact")
    for sc in picked:
        if a.per_seed:
            for r in sorted((r for r in rows if r["name"] == sc.name), key=lambda r: (r["seed"], r["on"])):
                print(f"  {sc.name} seed {r['seed']} {'on ' if r['on'] else 'off'} done={r['done']} t={r['t']:.0f}")
        off = {r["seed"]: r for r in rows if r["name"] == sc.name and not r["on"]}
        on = {r["seed"]: r for r in rows if r["name"] == sc.name and r["on"]}
        both = [s for s in off if off[s]["done"] and on[s]["done"]]
        mo = float(np.median([off[s]["t"] for s in both])) if both else float("nan")
        mn = float(np.median([on[s]["t"] for s in both])) if both else float("nan")
        bad = sum((not r["ok"]) or (r["done"] and not r["exact"]) for r in list(off.values()) + list(on.values()))
        print(f"{sc.name:28s} {sum(r['done'] for r in off.values()):5d}/{sum(r['done'] for r in on.values()):<6d}"
              f" {mo:11.0f} -> {mn:<11.0f} {mn / mo if both else float('nan'):6.2f}  {bad}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
