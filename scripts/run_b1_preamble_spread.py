#!/usr/bin/env python3
"""C-disp option B's falsifier (`prd_delay_spread_gate_2026-10-09.md` §5 B), with a station-feasible
estimator: on every 2026-10-09 rung-v4-4 sky block at the remote receivers, hook the receiver's demodulate
(after its OWN acquisition), fit W = 24 taps (lead 4, 12 ms at 2000 Bd) over the preamble, subtract
the per-tap LS noise floor (noise_var / run length), and report the energy outside the best 6-tap
window (`oos_corr_db`). Record: `docs/bench_results/b1_preamble_spread_2026-10-12.md` (real-HF captures).

    KEY=oos_corr_db JOBS=11 python scripts/run_b1_preamble_spread.py out.json
"""
import os, sys, json, datetime as dt
os.environ["OMP_NUM_THREADS"]="1"
sys.path[:0]=[".","scripts"]
from pathlib import Path
import numpy as np
from multiprocessing import Pool
W, LEAD, SPAN = 24, 4, 6
def metric(y0, meta, ridge, noise_var=None):
    from modem.channel_est import estimate_channel_ls
    known, kval = meta["known"], meta["kval"]
    idx=np.where(known)[0]; runs=np.split(idx, np.where(np.diff(idx)!=1)[0]+1)
    run=max(runs, key=len)
    if len(run) < 2*W: return None
    h=estimate_channel_ls(np.asarray(y0)[run], kval[run], W, ridge=ridge, lead=LEAD)
    p=np.abs(h)**2
    if not np.all(np.isfinite(p)) or p.sum()<=0: return None
    def summ(p):
        if p.sum()<=0: return None, None
        cap=max(p[s:s+SPAN].sum() for s in range(0, W-SPAN+1))
        lags=np.arange(-LEAD, W-LEAD); pn=p/p.sum(); mu=(pn*lags).sum()
        return float(10*np.log10(max(1-cap/p.sum(),1e-6))), float(np.sqrt((pn*(lags-mu)**2).sum()))
    oos, rms = summ(p)
    out={"oos_db": oos, "rms_sym": rms, "run": int(len(run))}
    if noise_var is not None and np.isfinite(noise_var):
        floor=float(noise_var)/len(run)                 # per-tap LS noise power, unit-power PN training
        pc=np.maximum(p-floor, 0.0); oc, rc = summ(pc)
        out.update(oos_corr_db=oc, rms_corr_sym=rc, floor_frac=float(floor*W/p.sum()))
    return out

def _load_manifest(path):
    """The manifest with its rungs in v5 numbering (`active_sounding_plan.load_manifest`)."""
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parent))
    from active_sounding_plan import load_manifest
    return load_manifest(path)


def one(a):
    sess, rx, bi = a
    import decode_sounding_session as D
    import modem.turbo_qam as TQ
    import modem.otalink as OL
    got=[]
    o_sym=TQ.QAMTurboLink.demodulate
    def h_sym(self, y, meta, *a, **k):
        m=metric(y, meta, self.cfg.ridge, (a[0] if a else k.get('noise_var')))
        if m: got.append(m)
        return o_sym(self, y, meta, *a, **k)
    TQ.QAMTurboLink.demodulate=h_sym
    o_fs=OL.OTALink._demodulate_fs
    def h_fs(self, y0, y1, meta, *a, **k):
        m=metric(y0, meta, self.turbo.cfg.ridge, (a[0] if a else k.get('noise_var')))
        if m: got.append(m)
        return o_fs(self, y0, y1, meta, *a, **k)
    OL.OTALink._demodulate_fs=h_fs
    p=Path("results/sky_2026-10-09")/sess; man=_load_manifest(p/"manifest.json")
    path=D.capture_for(p, rx)
    if path is None: return None
    iq,fs=D.read_iq_wav(path); iq=D.resample_to_work_rate(np.asarray(iq),fs); t0=D.recording_start(path)
    b=man["blocks"][bi]
    row=D._decode_block_once(iq, t0, b, D.keyings(man))
    jst=(dt.datetime.fromisoformat(b["utc_key_on"])+dt.timedelta(hours=9)).strftime("%H:%M")
    return {"sess":sess,"rx":rx,"block":bi,"jst":jst,"decoded":bool(row.get("bit_exact")),"snr":row.get("snr4k_inburst_db"),"est":got[0] if got else None}
if __name__=="__main__":
    jobs=[]
    for f in sorted(Path("results/sky_2026-10-09").glob("am*/manifest.json")):
        s=f.parent.name; m=json.loads(f.read_text())
        rxs=[d.name for d in f.parent.iterdir() if d.is_dir() and "airspy" not in d.name and not d.name.startswith("_")]
        for i,b in enumerate(m["blocks"]):
            if b["rung"]==4:
                jobs += [(s, r, i) for r in rxs]
    print(len(jobs), "rung-4 block x receiver jobs", flush=True)
    with Pool(int(os.environ.get("JOBS","11")), maxtasksperchild=4) as P: rows=[r for r in P.map(one, jobs, chunksize=2) if r]
    json.dump(rows, open(sys.argv[1],"w"), indent=1)
    have=[r for r in rows if r["est"]]
    print("estimates:", len(have), "of", len(rows))
    key=os.environ.get("KEY","oos_corr_db")
    have=[r for r in have if r["est"].get(key) is not None]
    early=[r["est"][key] for r in have if r["jst"]<"07:46"]; late=[r["est"][key] for r in have if r["jst"]>="08:30"]
    import statistics as st
    for lab,v in (("early <=07:45",early),("late >=08:30",late)):
        if v: print(f"{lab}: n {len(v)}  median oos {st.median(v):+.1f} dB  IQR {np.percentile(v,25):+.1f}..{np.percentile(v,75):+.1f}")
    dec=[r["est"][key] for r in have if r["decoded"]]; fail=[r["est"][key] for r in have if not r["decoded"]]
    if dec: print(f"decoded: n {len(dec)} median {st.median(dec):+.1f}  | failed: n {len(fail)} median {st.median(fail):+.1f}")
