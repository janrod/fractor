#!/usr/bin/env python3
"""Step 0 of `prd_t2_pricing_2026-10-15.md`: does pricing on the T/2 rows help the station that runs T/2?

`sim`, protosim. The channel's truth is the T/2 rows (`results/top_rung_2026-10-14/rows_t2.jsonl`, arm Z,
256 blocks, the module's grid) for the selectable coherent rungs in BOTH arms, because the station's
receiver is T/2. Only the selector's belief differs:

* ``bare`` -- the selector prices on today's `arq.fer_surface_chain` (bare rows, today's floors);
* ``t2``   -- the selector prices on the T/2 rows, each coherent floor set to its T/2 own-regime
              crossing (`arq.rate_control.fer_crossing_db`; a crossing censored at the grid bottom keeps
              the declared floor).

The T-qam matrix (`run_top_rung_protosim.scenarios`, 42 scenarios, `fer_source = "chain"`), 16 paired
seeds, today's ladder. Landing falsifier (PRD §4, written before the run): no scenario below 0.98x, zero
invariant or integrity failures.

    JOBS=8 python scripts/run_t2_pricing_protosim.py results/top_rung_2026-10-14/t2_pricing.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import statistics as st  # noqa: E402
import sys  # noqa: E402
from dataclasses import replace  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
ROWS = _REPO / "results" / "top_rung_2026-10-14" / "rows_t2.jsonl"
RUNGS = (0, 2, 3, 10, 11, 12, 13)   # rung 1 deleted 2026-12-10
ARMS = ("bare", "t2")


def t2_rows() -> dict[int, dict[str, tuple[float, ...]]]:
    """{rung: {channel: FER on the module grid}} from step 5's arm Z, 256 blocks."""
    from arq.fer_surface_chain import SNR_GRID_DB

    recs = [json.loads(x) for x in ROWS.read_text().splitlines() if x.strip()]
    out: dict[int, dict[str, tuple[float, ...]]] = {}
    for r in RUNGS:
        for ch in ("good", "moderate", "awgn"):
            cell = {float(x["snr"]): x for x in recs
                    if x["arm"] == "Z" and x["rung"] == r and x["channel"] == ch and x["blocks"] == 256}
            out.setdefault(r, {})[ch] = tuple(round(1 - cell[s]["decoded"] / cell[s]["blocks"], 4)
                                              for s in SNR_GRID_DB)
    return out


def install(arm: str) -> dict:
    """Truth = T/2 rows in both arms; in ``t2`` the selector prices on them with T/2 floors too."""
    import arq.fer_surface_chain as fsc
    import arq.protosim as ps
    import arq.rate_control as rc

    rows = t2_rows()
    by_name = {rc.DEFAULT_LADDER[r].name: rows[r] for r in RUNGS}
    orig = ps.FerModel._regen_curve

    def truth(self, rung: int):
        name = ps.DEFAULT_LADDER[rung].name
        if self._regen is not None and self.fer_source == "chain" and name in by_name:
            c = by_name[name].get(self.channel)
            if c is not None:
                return c, fsc.SNR_GRID_DB
        return orig(self, rung)

    ps.FerModel._regen_curve = truth
    floors = {}
    if arm == "t2":
        lad = list(rc.DEFAULT_LADDER)
        for r in RUNGS:
            p = lad[r]
            fsc.FER_SURFACE_CHAIN[p.name] = dict(rows[r])
            x, censor = rc.fer_crossing_db(fsc.SNR_GRID_DB, rows[r][rc.own_regime(p)])
            if x is not None and censor == "":
                lad[r] = replace(p, snr_floor_db=round(x, 1))
            floors[r] = lad[r].snr_floor_db
        new = tuple(lad)
        for mod in list(sys.modules.values()):
            if mod is not rc and getattr(mod, "DEFAULT_LADDER", None) is rc.DEFAULT_LADDER:
                mod.DEFAULT_LADDER = new
        rc.DEFAULT_LADDER = new
    return floors


def one(job):
    name, seed, arm = job
    import arq.link  # noqa: F401
    import arq.protosim as ps
    import arq.turn  # noqa: F401
    import arq.wallclock_sim  # noqa: F401
    import run_top_rung_protosim as p

    install(arm)
    sc = next(s for s in p.scenarios() if s.name == name)
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm, "goodput_bps": rec.get("goodput_bps"),
            "complete": rec.get("delivery_complete"), "bit_exact": rec.get("bit_exact"),
            "invariants_ok": all(v["ok"] for v in rec["invariants"].values()),
            "rungs_used": rec.get("rungs_used")}


def main():
    import run_top_rung_protosim as p

    names = [s.name for s in p.scenarios()]
    jobs = [(n, sd, a) for n in names for sd in range(1, 17) for a in ARMS]
    with Pool(int(os.environ.get("JOBS", "8")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    print("T/2 floors used by the t2 arm:", install("t2"))
    print(f"{'scenario':<26}{'bare':>10}{'t2':>10}{'ratio':>8}{'done':>9}")
    worse = []
    for n in names:
        d = {a: [r for r in rows if r["scenario"] == n and r["arm"] == a] for a in ARMS}
        m = {a: st.median([r["goodput_bps"] or 0.0 for r in d[a]]) for a in ARMS}
        rat = m["t2"] / m["bare"] if m["bare"] else (float("inf") if m["t2"] else 1.0)
        done = "/".join(str(sum(bool(r["complete"]) for r in d[a])) for a in ARMS)
        print(f"{n:<26}{m['bare']:>10.1f}{m['t2']:>10.1f}{rat:>8.3f}{done:>9}")
        if rat < 0.98:
            worse.append(n)
    bad = sum(not r["invariants_ok"] or r["bit_exact"] is False and r["complete"] for r in rows)
    print(f"\n< 0.98x: {worse or '-'}; invariant/integrity failures {bad} -> "
          + ("the T/2 surface goes to the owner for landing" if not worse and not bad
             else "trace before proposing"))


if __name__ == "__main__":
    main()
