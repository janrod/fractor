#!/usr/bin/env python3
"""BACKLOG H-ctl, the re-scope measurement: how much of a robust session's airtime is control. `sim`.

Protosim robust sessions (robust control, `moderate`, 3 kB, 8 seeds) at -5 / -8 / -12 / -15 dB@4k. Every
key-down in the wall-clock timeline is classed as data (it carries a DATA frame) or control-only, and the
control airtime is split by the rung it flew on. No shipped code changes.

    python scripts/run_hctl_control_airtime.py
"""
import os, sys, collections, statistics as st
for v in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"): os.environ[v]="1"
from pathlib import Path
_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO)]
from multiprocessing import Pool

def one(job):
    snr, seed = job
    import arq.protosim as ps, arq.wallclock_sim as w
    box={}
    orig=w.WallClockSim.__init__
    def init(self,*a,**k):
        orig(self,*a,**k); box['sim']=self
    w.WallClockSim.__init__=init
    sc=ps.Scenario.static(f"static{snr:+.0f}-robust-3k", snr, robust_control=True, payload_bytes=3000,
                          max_virtual_s=7200.0, progress_window_s=1800.0)
    r=ps.run_one(sc, seed)
    ctl=collections.Counter(); data=0.0; ctl_air=0.0
    for e in box['sim'].timeline:
        if e.kind!="tx": continue
        types=e.detail.get("types") or []; air=float(e.detail.get("airtime_s",0))
        if any(t=="DATA" for t in types): data+=air
        else: ctl_air+=air; ctl[e.detail.get("rung")]+=air
    return snr, seed, r["delivery_complete"], r.get("elapsed_virtual_s"), data, ctl_air, dict(ctl)

if __name__=="__main__":
    jobs=[(s,sd) for s in (-5.0,-8.0,-12.0,-15.0) for sd in range(1,9)]
    with Pool(3, maxtasksperchild=1) as p:
        rows=p.map(one, jobs)
    for snr in (-5.0,-8.0,-12.0,-15.0):
        d=[r for r in rows if r[0]==snr]
        share=[r[5]/(r[4]+r[5]) for r in d if r[4]+r[5]>0]
        by=collections.Counter()
        for r in d:
            for k,v in r[6].items(): by[k]+=v
        tot=sum(by.values())
        print(f"{snr:+.0f} dB: {sum(r[2] for r in d)}/{len(d)} complete, median session {st.median(r[3] for r in d):.0f} s; "
              f"control-only airtime {st.median(share):.0%} of key-down time (median); control airtime by rung:",
              {k: f"{v/tot:.0%}" for k,v in by.most_common()})
