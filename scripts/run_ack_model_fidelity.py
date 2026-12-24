#!/usr/bin/env python3
"""T-rd sizing: protosim's default ACK (coded frame) vs the station's (detected, `ack_model="protocol"`), `sim`.

Record `docs/bench_results/ack_model_fidelity_2026-10-12.md`. Scenarios: `protosim_scenarios.scenarios()`, 8 seeds.

    python scripts/run_ack_model_fidelity.py out.json
"""
import os
for v in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"): os.environ[v]="1"
import sys, json, statistics as st; sys.path[:0]=['.','scripts']
from dataclasses import replace
from multiprocessing import Pool
def one(a):
    name, seed, ack = a
    import arq.protosim as ps, protosim_scenarios as S
    sc=next(s for s in S.scenarios() if s.name==name)
    r=ps.run_one(replace(sc, ack_model=ack), seed)
    return (name, seed, ack, r["goodput_bps"] or 0.0, r["delivery_complete"])
if __name__=="__main__":
    import protosim_scenarios as S
    jobs=[(s.name, sd, ack) for s in S.scenarios() for sd in range(1,9) for ack in ("frame","protocol")]
    with Pool(11, maxtasksperchild=1) as P: rows=P.map(one, jobs, chunksize=1)
    json.dump(rows, open(sys.argv[1],"w"))
    rats=[]
    for s in S.scenarios():
        m={a: st.median([r[3] for r in rows if r[0]==s.name and r[2]==a]) for a in ("frame","protocol")}
        c={a: sum(r[4] for r in rows if r[0]==s.name and r[2]==a) for a in ("frame","protocol")}
        rat=m["protocol"]/m["frame"] if m["frame"] else float('nan'); rats.append((rat,s.name))
        print(f"{s.name:<22} frame {m['frame']:7.0f}  detected {m['protocol']:7.0f}  {rat:5.2f}  complete {c['frame']}/{c['protocol']}")
    v=[r for r,_ in rats if r==r]; print("median ratio %.3f, range %.2f..%.2f" % (st.median(v), min(v), max(v)))
