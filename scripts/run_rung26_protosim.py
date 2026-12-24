#!/usr/bin/env python3
"""Rung 14 (the deep data rung) priced in sessions. `sim`, protosim.

`prd_deep_data_2026-10-13.md`, landing falsifier (written 2026-10-14 before this run). With its
crawl-surface rows measured on all five channels, rung 14 lands only if protosim on today's ladder,
with it added:
* delivers robust 3 kB sessions at -13 / -14 / -15 / -16 dB on `moderate` >= 1.5x faster (median
  over 16 seeds) in at least two of those cells;
* puts no standing-matrix, deep-fade or deep-robust scenario below 0.95x;
* has zero invariant violations.

Arms (16 paired seeds): ``without`` (today's session rungs, rung 14 removed) and ``with``
(`arq.phy.session_rungs()`, which includes it). Scenarios: the standing matrix, the deep fades, and
robust 3 kB at -10…-17 dB on `moderate`, plus -13 / -15 dB on `good` and `poor`.

    JOBS=10 python scripts/run_rung26_protosim.py out.json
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
ARMS = ("without", "with")
SEEDS = range(1, 17)
TARGET = tuple(f"moderate{s:+.0f}-robust-3k" for s in (-13.0, -14.0, -15.0, -16.0))


def scenarios():
    from arq import protosim as ps
    out = list(ps.default_scenarios()) + list(ps.deep_fade_scenarios())
    cells = [("moderate", s) for s in (-10.0, -11.0, -12.0, -13.0, -14.0, -15.0, -16.0, -17.0)]
    cells += [(ch, s) for ch in ("good", "poor") for s in (-13.0, -15.0)]
    for ch, snr in cells:
        sc = ps.Scenario.static(f"{ch}{snr:+.0f}-robust-3k", snr, robust_control=True,
                                payload_bytes=3000, max_virtual_s=10800.0, progress_window_s=1800.0)
        out.append(replace(sc, surface_channel=ch))
    return out


def one(job):
    name, seed, arm = job
    import arq.protosim as ps
    from arq.phy import session_rungs
    rungs = tuple(session_rungs())
    if arm == "without":
        rungs = tuple(r for r in rungs if r != 26)
    sc = replace(next(s for s in scenarios() if s.name == name), rungs=rungs)
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm, "goodput_bps": rec.get("goodput_bps"),
            "complete": rec.get("delivery_complete"), "t_delivered_s": rec.get("t_delivered_s"),
            "invariants_ok": all(v["ok"] for v in rec["invariants"].values()),
            "rungs_used": rec.get("rungs_used")}


def main():
    names = [s.name for s in scenarios()]
    assert len(set(names)) == len(names)
    jobs = [(n, sd, a) for n in names for sd in SEEDS for a in ARMS]
    with Pool(int(os.environ.get("JOBS", "10")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    print(f"{'scenario':<28}{'without':>10}{'with':>10}{'ratio':>8}{'done':>9}  rung 14 used")
    faster, worse = [], []
    for n in names:
        d = {a: [r for r in rows if r["scenario"] == n and r["arm"] == a] for a in ARMS}
        m = {a: st.median([r["goodput_bps"] or 0.0 for r in d[a]]) for a in ARMS}
        rat = m["with"] / m["without"] if m["without"] else (float("inf") if m["with"] else 1.0)
        done = "/".join(str(sum(bool(r["complete"]) for r in d[a])) for a in ARMS)
        used = sum(26 in (r["rungs_used"] or []) for r in d["with"])
        print(f"{n:<28}{m['without']:>10.2f}{m['with']:>10.2f}{rat:>8.3f}{done:>9}  {used}/16")
        if rat < 0.95:
            worse.append(n)
        if n in TARGET and rat >= 1.5:
            faster.append(n)
    bad = sum(not r["invariants_ok"] for r in rows)
    ok = len(faster) >= 2 and not worse and bad == 0
    print(f"\n>= 1.5x at -13..-16 dB: {faster or '-'}; < 0.95x: {worse or '-'}; violations {bad}"
          f" -> rung 14 {'LANDS' if ok else 'does not land (falsified)'}")


if __name__ == "__main__":
    main()
