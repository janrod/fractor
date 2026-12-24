#!/usr/bin/env python3
"""N4: do 4x long-code twins of rungs v4-5, v4-7 and 3 survive as SESSION goodput? (protosim, 2026-10-11)

Through the chain on `moderate` a 4x codeword moves rung v4-5 -2.32, rung v4-7 -1.27, rung 3 -1.90 dB
(`rung23_lift4x_2026-10-10.md`). This prices each twin in the deployable's session code on the
FAITHFUL channel (`fer_source = "chain"`, every coherent rung replayed from its measured chain row;
the twins' rows come from the measured 128-block T/2 cells `results/g1_chain_2026-10-10/
cells_r5678.jsonl`, FER 1.0 below the lowest measured SNR, held above the highest).

Arms (in-process; nothing on disk changes): `ladder` as shipped; `twinR` = the ladder plus rung R's
4x twin appended, with rung R retired from selection (rungs v4-5, v4-7), or alongside it (rung 3, the
anchor, which carries control and cannot be retired).

Scenarios: `moderate` surface (rungs 2-3 carry no Doppler gate), static SNRs around each rung's
band, 3 kB and 20 kB. Falsifier, written before the run: per twin, >= 10% better median goodput in
at least one scenario and none >= 10% worse.

    JOBS=11 python scripts/run_twins_protosim.py out.json

Record: `docs/bench_results/twins_protosim_2026-10-11.md`.
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json, statistics as st, sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path
import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
CELLS = REPO / "results" / "g1_chain_2026-10-10" / "cells_r5678.jsonl"
SNRS = {5: (8.0, 10.0, 12.0, 14.0, 18.0), 7: (2.0, 4.0, 6.0, 8.0, 12.0), 8: (-2.0, 0.0, 2.0, 4.0, 8.0)}
ARMS = ["ladder", "twin5", "twin7", "twin8"]


def _row(rung, grid):
    pts = sorted((r["snr"], 1 - r["ok"] / r["n"]) for r in map(json.loads, open(CELLS))
                 if r["arm"] == f"r{rung}_q7776")
    s, f = np.array([p[0] for p in pts]), np.array([p[1] for p in pts])
    return tuple(float(1.0 if g < s[0] else np.interp(g, s, f)) for g in grid)


def _patch(rung):
    import arq.rate_control as rc
    import arq.fer_surface_chain as fsc
    import arq.phy as phy
    base = rc.DEFAULT_LADDER[rung]
    name = f"{base.name}-lift4x"
    row = _row(rung, fsc.SNR_GRID_DB)
    fsc.FER_SURFACE_CHAIN[name] = {"moderate": row, "good": row, "awgn": tuple(0.0 for _ in row)}
    cfg = replace(base.turbo_config, code_rate="1/2@z324")
    from modem.turbo_qam import build_qam_link
    link = build_qam_link(cfg)
    op = replace(base, name=name, fer_key=None, turbo_config=cfg, block_bits=int(link.code.k),
                 info_bps=round(link.code.k / link.frame_symbols() * 2000.0, 1),
                 note="in-process bench injection; never on the wire")
    lad = tuple(rc.DEFAULT_LADDER) + (op,)
    for mod in list(sys.modules.values()):
        if getattr(mod, "DEFAULT_LADDER", None) is rc.DEFAULT_LADDER and mod is not rc:
            mod.DEFAULT_LADDER = lad
    rc.DEFAULT_LADDER = lad
    if rung != 3:
        phy.RETIRED_FROM_SELECTION = frozenset(set(phy.RETIRED_FROM_SELECTION) | {rung})


def scenarios():
    from arq import protosim as ps
    out = []
    for r, snrs in SNRS.items():
        for n in snrs:
            for pb in (3000, 20000):
                out.append(replace(ps.Scenario.static(f"r{r}-mod{n:+.0f}-{pb // 1000}k", n,
                                                      payload_bytes=pb),
                                   surface_channel="moderate", fer_source="chain", max_burst=16))
    return out


def one(args):
    name, seed, arm = args
    import arq.protosim, arq.link, arq.phy  # noqa: F401
    if arm != "ladder":
        _patch(int(arm[4:]))
    from arq import protosim as ps
    sc = next(s for s in scenarios() if s.name == name)
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm, "goodput_bps": rec.get("goodput_bps"),
            "delivery_complete": rec.get("delivery_complete"), "rungs_used": rec.get("rungs_used")}


if __name__ == "__main__":
    jobs = [(s.name, sd, a) for s in scenarios() for sd in range(1, 9) for a in ARMS
            if a == "ladder" or s.name.startswith(f"r{a[4:]}-")]
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    by = {}
    for r in rows:
        by.setdefault(r["scenario"], {}).setdefault(r["arm"], []).append(r)
    for name, d in by.items():
        twin = next(a for a in d if a != "ladder")
        m0 = st.median([r["goodput_bps"] or 0 for r in d["ladder"]])
        m1 = st.median([r["goodput_bps"] or 0 for r in d[twin]])
        flown = sum(any(u >= 24 for u in (r["rungs_used"] or []) if u < 25) for r in d[twin])
        print(f"{name:<18}{m0:>9.0f}{m1:>9.0f}  {m1 / m0 if m0 else float('nan'):.2f}  twin flown {flown}/8")
