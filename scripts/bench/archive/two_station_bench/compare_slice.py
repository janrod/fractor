#!/usr/bin/env python3
"""Compare tonight's 2-block slice against the 2026-09-24 run at the same drive.

The question this answers: was the earlier run internally consistent? A **uniform** SNR offset
across every rung means the bench moved between sessions (power, coupling) and the earlier run's
internal comparisons still hold. A **differential** offset -- some rungs shifted, others not --
means something rung-specific was wrong and those comparisons are suspect.
"""
from __future__ import annotations
import glob, json, os, sys
import numpy as np

BASE = "/private/tmp/claude-501/-Users-user-Dev-fractor/fdb2a3eb-c3ce-4c1b-9037-cf10fc400feb/scratchpad"

def load(dirs):
    out = {}
    for d in dirs:
        for f in glob.glob(f"{BASE}/{d}/*.json"):
            j = json.load(open(f))
            ok = [b["snr4k_inburst_db"] for b in j["blocks"]
                  if b["decoded"] and b["snr4k_inburst_db"] is not None]
            key = (j["rung"], float(j["peak"]))
            rec = dict(snr=float(np.mean(ok)) if ok else None, n=len(ok),
                       dec=j["decoded"], tot=j["trials"], ts=int(f.rsplit("_",1)[1].split(".")[0]))
            # keep the LARGEST sample for the reference set
            if key not in out or rec["tot"] > out[key]["tot"]:
                out[key] = rec
    return out

ref = load(("batch", "camp", "camp18"))
new = load(("slice",))

rows = []
for key, n in sorted(new.items()):
    r = ref.get(key)
    if r is None:
        rows.append((key[0], key[1], None, n, None)); continue
    d = None if (r["snr"] is None or n["snr"] is None) else n["snr"] - r["snr"]
    rows.append((key[0], key[1], r, n, d))

print(f"{'rung':>4} {'peak':>7} | {'2026-09-24 ref':>22} | {'tonight slice':>20} | {'delta':>8}")
print("-"*78)
deltas = []
for rung, peak, r, n, d in rows:
    rs = "no reference" if r is None else (
        f"{r['dec']:>3}/{r['tot']:<3} " + (f"{r['snr']:+7.2f} dB" if r['snr'] is not None else "   n/a   "))
    ns = f"{n['dec']:>2}/{n['tot']:<2} " + (f"{n['snr']:+7.2f} dB" if n['snr'] is not None else "   n/a   ")
    ds = f"{d:+7.2f}" if d is not None else "     --"
    if d is not None:
        deltas.append((rung, d))
    print(f"{rung:>4} {peak:>7} | {rs:>22} | {ns:>20} | {ds:>8}")

if deltas:
    vals = np.array([d for _, d in deltas])
    print("-"*78)
    print(f"\nofferings with a comparable SNR: {len(vals)}")
    print(f"  mean delta   {vals.mean():+.2f} dB")
    print(f"  median       {np.median(vals):+.2f} dB")
    print(f"  spread (sd)  {vals.std(ddof=1):.2f} dB")
    print(f"  range        {vals.min():+.2f} .. {vals.max():+.2f} dB")
    print()
    if vals.std(ddof=1) < 1.0:
        print("VERDICT: the offset is UNIFORM (sd < 1 dB). The bench moved between sessions;")
        print("         the 2026-09-24 run's internal comparisons stand.")
    else:
        print("VERDICT: the offset is DIFFERENTIAL (sd >= 1 dB). Rungs shifted by different")
        print("         amounts -- the 2026-09-24 run is NOT internally consistent. Outliers:")
        m = np.median(vals)
        for rung, d in deltas:
            if abs(d - m) > 2.0:
                print(f"           rung {rung}: {d:+.2f} dB ({d-m:+.2f} from median)")
