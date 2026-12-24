#!/usr/bin/env python3
"""Ladder consistency programme step 3 (2026-10-11): is codeword length a rule in seconds? (protosim)

The review read N4's twins as one window: a codeword of 1.3-2.3 s won (rungs v4-4 and v4-5 at 4x), 3 s
was mixed (rung v4-7 at 4x), 4.5-6 s lost (rung v4-4 at 8x, rung 3 at 4x). The hypothesis predicts rung 2
(0.53 s frame) gains from 4x (2.14 s) and rung v4-7 (0.77 s) wants 2x (1.53 s) rather than 4x (3.06 s).
(Its rung-1 prediction was already contradicted on `good` by `g1_chain_diversity_rungs23_2026-10-10.md`:
a 1-3 s codeword is still one fade at 0.1 Hz, so any duration rule is per channel class.)

Arms, priced as sessions in the deployable's code on the faithful channel (`fer_source = "chain"`,
burst cap 16, `moderate`, 8 paired seeds, median goodput), twins injected in-process as in
`run_twins_protosim.py` (the twin replaces its rung in selection):
  ladder   as shipped
  r6x4     rung 2 with the 4x QC code (n = 7776)   -- chain row: g1_chain_2026-10-10 cells r6_q7776
  r7x2     rung v4-7 with the 2x QC code (n = 3888)   -- chain row: this programme's cells r7_q3888
  r7x4     rung v4-7 with the 4x QC code              -- chain row: cells r7_q7776

Falsifier, written in the review before the run: the duration rule fails if r6x4 is slower than the
ladder anywhere (read with the twins harness's own threshold, >= 10% worse in a scenario), or if r7x2
does not beat r7x4 at +2 dB with 3 kB (median goodput).

    JOBS=10 python scripts/run_duration_twins_protosim.py out.json
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json
import statistics as st
import sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
CELLS_N4 = Path(os.environ.get("CELLS_N4", REPO / "results/g1_chain_2026-10-10/cells_r5678.jsonl"))
CELLS_X2 = Path(os.environ.get("CELLS_X2", REPO / "results/ladder_consistency_2026-10-11/cells_r7x2.jsonl"))
#: arm -> (rung, cells file, cells arm, code rate)
TWINS = {"r6x4": (6, CELLS_N4, "r6_q7776", "1/2@z324"),
         "r7x2": (7, CELLS_X2, "r7_q3888", "1/2@z162"),
         "r7x4": (7, CELLS_N4, "r7_q7776", "1/2@z324")}
SNRS = {6: (4.0, 6.0, 8.0, 10.0, 12.0), 7: (2.0, 4.0, 6.0, 8.0, 12.0)}
ARMS = ["ladder", *TWINS]


def _row(cells, arm, grid):
    pts = sorted((r["snr"], 1 - r["ok"] / r["n"]) for r in map(json.loads, open(cells))
                 if r["arm"] == arm and r["channel"] == "moderate")
    s, f = np.array([p[0] for p in pts]), np.array([p[1] for p in pts])
    return tuple(float(1.0 if g < s[0] else np.interp(g, s, f)) for g in grid)


def _patch(arm):
    import arq.fer_surface_chain as fsc
    import arq.phy as phy
    import arq.rate_control as rc
    rung, cells, cells_arm, code_rate = TWINS[arm]
    base = rc.DEFAULT_LADDER[rung]
    name = f"{base.name}-{arm}"
    row = _row(cells, cells_arm, fsc.SNR_GRID_DB)
    fsc.FER_SURFACE_CHAIN[name] = {"moderate": row, "good": row, "awgn": tuple(0.0 for _ in row)}
    cfg = replace(base.turbo_config, code_rate=code_rate)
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
    phy.RETIRED_FROM_SELECTION = frozenset(set(phy.RETIRED_FROM_SELECTION) | {rung})


def scenarios():
    from arq import protosim as ps
    out = []
    for r, snrs in SNRS.items():
        for n in snrs:
            for pb in (3000, 20000):
                out.append(replace(ps.Scenario.static(f"r{r}-mod{n:+.0f}-{pb // 1000}k", n,
                                                      payload_bytes=pb, doppler=0.5),
                                   surface_channel="moderate", fer_source="chain", max_burst=16))
    return out


def one(args):
    name, seed, arm = args
    import arq.protosim, arq.link, arq.phy, arq.turn  # noqa: F401
    if arm != "ladder":
        _patch(arm)
    from arq import protosim as ps
    sc = next(s for s in scenarios() if s.name == name)
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm, "goodput_bps": rec.get("goodput_bps"),
            "delivery_complete": rec.get("delivery_complete"), "rungs_used": rec.get("rungs_used")}


def main() -> int:
    jobs = [(s.name, sd, a) for s in scenarios() for sd in range(1, 9) for a in ARMS
            if a == "ladder" or s.name.startswith(f"r{TWINS[a][0]}-")]
    if os.environ.get("KNOWN_GOOD"):
        jobs = [j for j in jobs if j[1] == 1]
    with Pool(int(os.environ.get("JOBS", "10")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    by: dict = {}
    for r in rows:
        by.setdefault(r["scenario"], {}).setdefault(r["arm"], []).append(r)
    med = {(n, a): st.median([r["goodput_bps"] or 0 for r in rs]) for n, d in by.items()
           for a, rs in d.items()}
    worst6 = 9.9
    print(f"{'scenario':<16}{'ladder':>8}" + "".join(f"{a:>8}" for a in TWINS) + "  twin flown")
    for n, d in by.items():
        m0 = med[(n, "ladder")]
        cells = "".join(f"{(med[(n, a)] / m0 if m0 else float('nan')):>8.2f}" if (n, a) in med
                        else f"{'':>8}" for a in TWINS)
        flown = {a: sum(any(u >= 25 for u in (r["rungs_used"] or [])) for r in d[a])
                 for a in TWINS if a in d}
        print(f"{n:<16}{m0:>8.0f}{cells}  {flown}")
        if (n, "r6x4") in med and m0:
            worst6 = min(worst6, med[(n, "r6x4")] / m0)
    a, b = med.get(("r7-mod+2-3k", "r7x2")), med.get(("r7-mod+2-3k", "r7x4"))
    fires6 = worst6 <= 0.90
    fires7 = a is None or b is None or not a > b
    print(f"\nr6x4 worst ratio {worst6:.2f} -> {'FIRES' if fires6 else 'holds'}; "
          f"r7x2 {a} vs r7x4 {b} at +2 dB / 3 kB -> {'FIRES' if fires7 else 'holds'}")
    print(f"duration rule: {'FALSIFIED' if fires6 or fires7 else 'survives this test'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
