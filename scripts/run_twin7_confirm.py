#!/usr/bin/env python3
"""Rung v4-7's 4x twin on TODAY's ladder (programme B floors), protosim, `sim`. Record
`docs/bench_results/twin7_confirm_2026-10-12.md`.

The 2026-10-11 twins run (`run_twins_protosim.py`) found rung v4-7's twin "on the line" (0.90x at +2 dB,
3 kB, 8 seeds). Since programme B every declared floor is the measured crossing (rung v4-7: +2.0 -> +4.7),
so at +1...+3 dB neither arm flies rung v4-7 or its twin (a first confirm leg came out identical to the
bit), and that harness copied rung v4-7's floor onto the twin. Here the twin carries its OWN measured
floor (`measured_floor` of its chain row) and the grid is where these rungs now fly.

Falsifier, written before the run: >= 10% better median goodput in at least one cell and none >= 10%
worse; 32 fresh seeds (9-40), moderate +3...+8 dB, 3 kB and 20 kB, faithful channel, burst 16.

    python scripts/run_twin7_confirm.py out.json
    RUNG=8 SNRS=-2,-1,0,1,2,4,6 python scripts/run_twin7_confirm.py out.json   # rung 3's twin, beside the anchor
"""
import os
for v in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"): os.environ[v]="1"
import sys, json, statistics as st; sys.path[:0]=['.','scripts']
from dataclasses import replace
from multiprocessing import Pool
def one(a):
    snr, pb, seed, arm = a
    import arq.protosim as ps, arq.link, arq.phy  # noqa
    import run_twins_protosim as T
    R=int(os.environ.get("RUNG","13"))
    if arm=="twin7":
        T._patch(R)
        # Programme B: every floor is the measured crossing on its own regime; the twin's row is
        # its own, so its floor is too (the 2026-10-11 harness copied rung v4-7's).
        import arq.rate_control as rc, sys as _s
        tw=rc.DEFAULT_LADDER[-1]; fl,_=rc.measured_floor(tw)
        lad=tuple(rc.DEFAULT_LADDER[:-1])+(replace(tw, snr_floor_db=round(float(fl),1)),)
        for mod in list(_s.modules.values()):
            if getattr(mod, "DEFAULT_LADDER", None) is rc.DEFAULT_LADDER and mod is not rc: mod.DEFAULT_LADDER=lad
        rc.DEFAULT_LADDER=lad
    sc=replace(ps.Scenario.static(f"r{R}-mod{snr:+.0f}-{pb//1000}k", snr, payload_bytes=pb), surface_channel="moderate", fer_source="chain", max_burst=16)
    r=ps.run_one(sc, seed); return (snr,pb,seed,arm,r["goodput_bps"] or 0.0, r["delivery_complete"], tuple(r["rungs_used"] or ()))
if __name__=="__main__":
    SN=tuple(float(x) for x in os.environ.get("SNRS","3,4,5,6,7,8").split(","))
    jobs=[(s,pb,sd,a) for s in SN for pb in (3000,20000) for sd in range(9,41) for a in ("ladder","twin7")]
    with Pool(11, maxtasksperchild=1) as P: rows=P.map(one, jobs, chunksize=1)
    json.dump(rows, open(sys.argv[1],"w"))
    for s in SN:
        for pb in (3000,20000):
            m={a: st.median([r[4] for r in rows if r[0]==s and r[1]==pb and r[3]==a]) for a in ("ladder","twin7")}
            pr=[(x[4],y[4]) for x in rows for y in rows if x[0]==y[0]==s and x[1]==y[1]==pb and x[2]==y[2] and x[3]=="ladder" and y[3]=="twin7"]
            w=sum(b>a*1.0001 for a,b in pr); l=sum(b<a*0.9999 for a,b in pr)
            print(f"moderate {s:+.0f} dB {pb:>5} B: ladder {m['ladder']:6.0f}  twin7 {m['twin7']:6.0f}  {m['twin7']/m['ladder'] if m['ladder'] else float('nan'):.2f}  seeds twin better/worse {w}/{l}")
