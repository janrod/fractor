#!/usr/bin/env python3
"""BACKLOG T-sd: is the sounding decoder fragile to a recording timestamp off by up to 1.5 s?

The 2026-10-09 sky record said the coherent decoder needed the frame >= ~6.5 s into its 6 s-guarded
window and failed at +0.5 s timing error on single frames, and AirSpy timestamps run 0.5-1 s late.
This takes single-frame coherent blocks that decode at remote receivers (2026-10-09, the T-sd union
re-decode in `results/tsd_passband_2026-10-11/union/`) and re-decodes each through one window
(passband, blanked) with the recording start shifted by -1.5 ... +1.5 s. Result 2026-10-12: flat,
14-17 of 22 at every shift; no cliff (BACKLOG T-sd). Evidence class `real-HF` (captures).

    python scripts/run_sounding_timestamp_tolerance.py
"""
import os, sys, json, datetime as dt
os.environ["OMP_NUM_THREADS"]="1"
sys.path[:0]=[".","scripts"]
from pathlib import Path
import numpy as np
import decode_sounding_session as D
from multiprocessing import Pool
def pick():
    out=[]
    for f in sorted(Path("results/tsd_passband_2026-10-11/union").glob("*.json")):
        d=json.load(open(f))
        for r in d["receivers"]:
            if "airspy" in r["receiver"]: continue
            for i,b in enumerate(r["blocks"]):
                if b.get("bit_exact") and b["rung"] in (22, 4, 8, 23) and b.get("frames_total",1)==1:
                    out.append((f.stem, r["receiver"], i, b["rung"]))
    return out

def _load_manifest(path):
    """The manifest with its rungs in v5 numbering (`active_sounding_plan.load_manifest`)."""
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parent))
    from active_sounding_plan import load_manifest
    return load_manifest(path)


def one(a):
    sess, rx, bi, rung = a
    p=Path("results/sky_2026-10-09")/sess; man=_load_manifest(p/"manifest.json")
    path=D.capture_for(p, rx); iq,fs=D.read_iq_wav(path); iq=D.resample_to_work_rate(np.asarray(iq),fs); t0=D.recording_start(path)
    res={}
    for d in (-1.5,-1.0,-0.5,0.0,0.5,1.0,1.5):
        row=D._decode_block_once(iq, t0+dt.timedelta(seconds=d), man["blocks"][bi], D.keyings(man))
        res[d]=bool(row.get("bit_exact"))
    return a, res
if __name__=="__main__":
    blocks=pick(); print(len(blocks), "decoded single-frame coherent blocks"); blocks=blocks[:22]
    with Pool(11) as P: rows=P.map(one, blocks)
    tot={}
    for a,res in rows:
        for d,ok in res.items(): tot.setdefault(d,[0,0]); tot[d][0]+=ok; tot[d][1]+=1
        print(a, "".join("+" if res[d] else "." for d in sorted(res)))
    print("timestamp shift -> decoded:", {d: f"{v[0]}/{v[1]}" for d,v in sorted(tot.items())})
