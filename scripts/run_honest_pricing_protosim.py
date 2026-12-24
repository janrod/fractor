#!/usr/bin/env python3
"""How much do protosim's pricing simplifications move its verdicts? (backlog P1, review #2)

protosim prices rung 3 as a 0.5 dB logistic cliff (no surface row), reports true SNR plus
N(0, 1 dB), and reads the shipped coherent surface, which is measured at baseband with the
transmitter's frame metadata. Each is a simplification with a measured alternative now built
as an option (`arq.protosim.Scenario.fer_source` / `.snr_est_model` / `.fer_width_db`). This
runs the standing matrix (`default_scenarios()` + `deep_fade_scenarios()`) under each
alternative against the shipped baseline, paired by seed, and reports per scenario: completions,
goodput ratio of means, median paired ratio, wins/losses, key-downs and invariant violations --
the same `branch / baseline` statement `python -m arq.protosim compare` makes.

Arms (each differs from `base` in exactly one thing unless named otherwise):

  base       shipped surface, rung 3 on the 0.5 dB cliff, gaussian report       (today)
  anchor     rung 3 on its own measured row (baseband, surface convention)      fer_source=shipped+anchor
  width2.5   the cliff widened to the measured coherent transition (~11 dB 0.9->0.1)  fer_width_db=2.5
  estimator  the measured split-baud estimator ceiling on the report            snr_est_model=isi_ceiling
  baseband   rungs 0-3 on baseband rows with the LADDER's own config            fer_source=baseband
  chain      rungs 0-3 on rows measured THROUGH THE STATION CHAIN               fer_source=chain
  honest     chain + estimator                                                  both

Evidence class: `sim` (protosim; the chain rows it reads are `passband-sim`).

    python scripts/run_honest_pricing_protosim.py --seeds 24 --jobs 3 --out results/honest_pricing_protosim.json
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
import time
from dataclasses import replace
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from arq import protosim as ps  # noqa: E402

ARMS: dict[str, dict] = {
    "base": {},
    "anchor": {"fer_source": "shipped+anchor"},
    "width2.5": {"fer_width_db": 2.5},
    "estimator": {"snr_est_model": "isi_ceiling"},
    "baseband": {"fer_source": "baseband"},
    "chain": {"fer_source": "chain"},
    "honest": {"fer_source": "chain", "snr_est_model": "isi_ceiling"},
}


def _run(job: tuple) -> tuple:
    arm, sc_dict, seed = job
    sc = ps.Scenario.from_dict(sc_dict)
    rec = ps.run_one(sc, int(seed))
    for k in [k for k in rec if k.startswith("_")]:
        rec.pop(k)
    return arm, rec


def summarise(base: dict, branch: dict) -> dict:
    """`protosim.compare` plus completion counts and key-downs, per scenario."""
    out = ps.compare(base, branch)
    by = {}
    for doc, tag in ((base, "base"), (branch, "branch")):
        for r in doc["runs"]:
            by.setdefault(r["scenario"], {}).setdefault(tag, []).append(r)
    for sc, v in out.items():
        b, r = by[sc].get("base", []), by[sc].get("branch", [])
        v["base_complete"] = sum(1 for x in b if x["delivery_complete"])
        v["branch_complete"] = sum(1 for x in r if x["delivery_complete"])
        v["base_keydowns"] = round(sum(x["keydowns"] for x in b) / max(1, len(b)), 1)
        v["branch_keydowns"] = round(sum(x["keydowns"] for x in r) / max(1, len(r)), 1)
        v["base_rungs"] = sorted({ru for x in b for ru in x["rungs_used"]})
        v["branch_rungs"] = sorted({ru for x in r for ru in x["rungs_used"]})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=24)
    ap.add_argument("--seed0", type=int, default=1)
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--jobs", type=int, default=3, help="worker processes (hard cap 3)")
    ap.add_argument("--out", default=str(_REPO / "results" / "honest_pricing_protosim.json"))
    args = ap.parse_args(argv)

    arms = [a.strip() for a in args.arms.split(",")]
    unknown = [a for a in arms if a not in ARMS]
    if unknown:
        ap.error(f"unknown arm(s) {unknown}; known: {list(ARMS)}")
    scenarios = ps.default_scenarios() + ps.deep_fade_scenarios()
    seeds = list(range(args.seed0, args.seed0 + args.seeds))
    jobs = [(arm, replace(sc, **ARMS[arm]).to_dict(), s)
            for arm in arms for sc in scenarios for s in seeds]
    print(f"{len(jobs)} runs: {len(arms)} arms x {len(scenarios)} scenarios x {len(seeds)} seeds; "
          f"jobs={min(args.jobs, 3)}", flush=True)
    t0 = time.time()
    docs = {arm: {"meta": {"tool": "scripts/run_honest_pricing_protosim.py", "evidence": "sim",
                           "git": ps._git_rev(), "arm": arm, "overrides": ARMS[arm],
                           "scenarios": [sc.to_dict() for sc in scenarios]},
                  "runs": []} for arm in arms}
    with mp.Pool(min(args.jobs, 3)) as pool:
        for i, (arm, rec) in enumerate(pool.imap_unordered(_run, jobs), 1):
            docs[arm]["runs"].append(rec)
            if i % 50 == 0 or i == len(jobs):
                print(f"  [{i}/{len(jobs)} {time.time()-t0:5.0f}s]", flush=True)
    for arm in arms:
        runs = docs[arm]["runs"]
        docs[arm]["meta"]["n_runs"] = len(runs)
        docs[arm]["meta"]["violations"] = {
            name: sum(1 for r in runs if not r["invariants"][name]["ok"]) for name in ps.INVARIANTS}

    tables = {}
    if "base" in arms:
        for arm in arms:
            if arm == "base":
                continue
            tables[arm] = summarise(docs["base"], docs[arm])
            print(f"\n== {arm} / base   ({ARMS[arm]})")
            print(f"{'scenario':22s} {'n':>3s} {'compl b/r':>10s} {'goodput b':>10s} {'r':>9s} "
                  f"{'ratio':>6s} {'med':>6s} {'W/L':>6s} {'keyd b/r':>12s}  viol b/r  rungs(branch)")
            for sc, v in tables[arm].items():
                print(f"{sc:22s} {v['n_pairs']:3d} {v['base_complete']:4d}/{v['branch_complete']:<4d} "
                      f"{v['base_mean_bps']:10.2f} {v['branch_mean_bps']:9.2f} "
                      f"{str(v['ratio_of_means']):>6s} {str(v['median_paired_ratio']):>6s} "
                      f"{v['wins']:>2d}/{v['losses']:<3d} {v['base_keydowns']:6.1f}/{v['branch_keydowns']:<5.1f} "
                      f"{v['base_violations']}/{v['branch_violations']}  {v['branch_rungs']}")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as fh:
        json.dump({"evidence": "sim", "git": ps._git_rev(), "seeds": seeds, "arms": ARMS,
                   "tables": tables, "docs": docs}, fh, indent=1)
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
