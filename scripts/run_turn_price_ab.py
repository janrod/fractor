#!/usr/bin/env python3
"""C-turn step 2: would the two measured price corrections select better in whole sessions? (`sim`)

`turn_price_calibration_2026-10-12.md` / `turn_price_validation_2026-10-12.md`: the selector's price
charges a lost turn `(1 - p)**3` where sessions pay ~`(1 - p)**0.5...3`, and a 0.5 s turnaround where
protosim's gap is 2.1-3.4 s and the bench's reply-window decode alone ~1.05 s. Arms, patched
in-process on both stations (nothing on disk changes):
  today   the shipped price;
  exp1    frame loss charged once: `CostModel.turn_goodput_bps` -> `goodput_bps` (undoes owner gate 5's
          `(1 - p)**2` turn charge, so a candidate here is an owner decision, not a default);
  ta15    `CostModel.turnaround_s` 1.5 s;
  both    the two together.
Scenarios: `protosim_scenarios.scenarios()` (the standing matrix + static `good` / `moderate`
with a known Doppler at 3 kB and 20 kB), faithful channel, burst 16, 8 paired seeds.

Falsifier, written 2026-10-12 before the run: an arm is a candidate only if it is >= 5% faster
(median goodput) in at least two scenarios and never >= 10% slower.

    JOBS=11 python scripts/run_turn_price_ab.py out.json
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json, statistics as st, sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO)); sys.path.insert(0, str(_REPO / "scripts"))
ARMS = ("today", "exp1", "ta15", "both")


def one(args):
    name, seed, arm = args
    import arq.protosim as ps
    from arq import airtime
    if arm in ("exp1", "both"):
        airtime.CostModel.turn_goodput_bps = airtime.CostModel.goodput_bps
    if arm in ("ta15", "both"):
        real = ps._wcs.build_stations

        def build(*a_, **kw):
            a, b = real(*a_, **kw)
            for st_ in (a, b):
                st_.link._ctl.cost = replace(st_.link._ctl.cost, turnaround_s=1.5)
            return a, b
        ps._wcs.build_stations = build
    import protosim_scenarios as S
    sc = next(s for s in S.scenarios() if s.name == name)
    r = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm,
            **{k: r.get(k) for k in ("goodput_bps", "delivery_complete", "rungs_used")}}


def main():
    import protosim_scenarios as S
    jobs = [(s.name, sd, arm) for s in S.scenarios() for sd in range(1, 9) for arm in ARMS]
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    by = {}
    for r in rows:
        by.setdefault(r["scenario"], {}).setdefault(r["arm"], []).append(r)
    verdict = {a: {"better": [], "worse": []} for a in ARMS[1:]}
    print(f"{'scenario':<22}" + "".join(f"{a:>9}" for a in ARMS) + "   ratios vs today")
    for name, d in by.items():
        m = {a: st.median([r["goodput_bps"] or 0.0 for r in d[a]]) for a in ARMS}
        rat = {a: (m[a] / m["today"] if m["today"] else float("nan")) for a in ARMS[1:]}
        for a, x in rat.items():
            if x == x:
                (verdict[a]["better"] if x >= 1.05 else verdict[a]["worse"] if x <= 0.90 else []).append(name)
        print(f"{name:<22}" + "".join(f"{m[a]:>9.0f}" for a in ARMS) + "   "
              + " ".join(f"{a}={rat[a]:.2f}" for a in ARMS[1:]))
    for a, v in verdict.items():
        ok = len(v["better"]) >= 2 and not v["worse"]
        print(f"\n{a}: >=5% faster in {len(v['better'])} ({', '.join(v['better']) or '-'}); "
              f">=10% slower in {len(v['worse'])} ({', '.join(v['worse']) or '-'}) -> "
              f"{'CANDIDATE' if ok else 'falsified'}")


if __name__ == "__main__":
    main()
