#!/usr/bin/env python3
"""C-turn: the confirm leg of `run_turn_price_ab.py`'s ta15 arm (record `turn_price_ab_2026-10-12.md`).

Falsifier, written before the run: ta15 (`CostModel.turnaround_s` 1.5 s) must be no worse than 0.95x
anywhere on `good` +15...+21 dB at 3 kB and 20 kB over fresh seeds 9-24, and its +18 dB gain must
replicate at >= 5%. `sim`.

    python scripts/run_turn_price_ta15_confirm.py out.json
"""
import os
for v in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"): os.environ[v]="1"
import sys, json, statistics as st; sys.path[:0]=['.','scripts']
from dataclasses import replace
from multiprocessing import Pool
def one(a):
    snr, pb, seed, arm = a
    import arq.protosim as ps
    if arm=="ta15":
        real=ps._wcs.build_stations
        def build(*x, **k):
            A,B=real(*x, **k)
            for s in (A,B): s.link._ctl.cost=replace(s.link._ctl.cost, turnaround_s=1.5)
            return A,B
        ps._wcs.build_stations=build
    sc=replace(ps.Scenario.static(f"good{snr:+.0f}-{pb}B", snr, payload_bytes=pb), surface_channel="good", doppler=0.1, fer_source="chain", max_burst=16)
    r=ps.run_one(sc, seed); return (snr,pb,seed,arm,r["goodput_bps"] or 0.0, tuple(r["rungs_used"]))
if __name__=="__main__":
    jobs=[(s,pb,sd,arm) for s in (15.0,16.0,17.0,18.0,19.0,20.0,21.0) for pb in (3000,20000) for sd in range(9,25) for arm in ("today","ta15")]
    with Pool(11, maxtasksperchild=1) as P: rows=P.map(one, jobs, chunksize=1)
    json.dump(rows, open(sys.argv[1],"w"))
    worst=9; 
    for s in (15.0,16.0,17.0,18.0,19.0,20.0,21.0):
        for pb in (3000,20000):
            m={a: st.median([r[4] for r in rows if r[0]==s and r[1]==pb and r[3]==a]) for a in ("today","ta15")}
            rat=m["ta15"]/m["today"] if m["today"] else float('nan'); worst=min(worst,rat)
            print(f"good {s:+.0f} dB {pb:>5} B: today {m['today']:6.0f}  ta15 {m['ta15']:6.0f}  {rat:.2f}")
    print("worst ratio", round(worst,3))
