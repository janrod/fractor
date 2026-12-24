#!/usr/bin/env python3
"""W-v5 B7: the standing protosim matrix on this tree, for the bump's own falsifier. `sim`.

The bump's falsifier (`docs/reference/prd_wire_v5_2026-10-13.md` §4, written before B1): the standing protosim
matrix on v5 is >= 0.98x v4, with no fewer completions. Run this file once in a v4 worktree (the head before B3,
`3f0150f`: frame v4 and none of B4's defaults, on the same renumbered ladder) and once on the v5 tree, then
compare with ``--compare``. The scenarios are protosim's ``default_scenarios()`` and ``deep_fade_scenarios()`` at
their own defaults, so each tree runs what it ships.

Reading rule, written 2026-10-22 before either run: every scenario's v5 median goodput is >= 0.98x v4's over the
paired seeds, v5 completes no fewer sessions in any scenario, and every v5 session passes its invariants.

    SEEDS=16 JOBS=6 python scripts/run_v5_bump_matrix.py results/v5_bump/v5.json
    python scripts/run_v5_bump_matrix.py --compare results/v5_bump/v4.json results/v5_bump/v5.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import statistics as st  # noqa: E402
import sys  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO)]
SEEDS = range(1, 1 + int(os.environ.get("SEEDS", "16")))


def scenarios():
    from arq import protosim as ps
    return list(ps.default_scenarios()) + list(ps.deep_fade_scenarios())


def one(job):
    name, seed = job
    import arq.protosim as ps
    sc = next(s for s in scenarios() if s.name == name)
    r = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "complete": bool(r.get("delivery_complete")),
            "t_delivered_s": r.get("t_delivered_s"), "goodput_bps": r.get("goodput_bps"),
            "bit_exact": r.get("bit_exact"),
            "invariants_ok": all(v["ok"] for v in r["invariants"].values())}


def compare(v4_rows, v5_rows) -> int:
    by = {}
    for tag, rows in (("v4", v4_rows), ("v5", v5_rows)):
        for r in rows:
            by.setdefault(r["scenario"], {}).setdefault(tag, {})[r["seed"]] = r
    ok = True
    print(f"{'scenario':<34} {'v4 done':>7} {'v5 done':>7} {'v4 med bps':>10} {'v5 med bps':>10} {'ratio':>6}")
    for name, d in sorted(by.items()):
        seeds = sorted(set(d.get("v4", {})) & set(d.get("v5", {})))
        a = [d["v4"][s] for s in seeds]
        b = [d["v5"][s] for s in seeds]
        da, db = sum(x["complete"] for x in a), sum(x["complete"] for x in b)
        ga = st.median(x["goodput_bps"] or 0.0 for x in a)
        gb = st.median(x["goodput_bps"] or 0.0 for x in b)
        ratio = gb / ga if ga > 0 else float("inf") if gb > 0 else 1.0
        inv = all(x["invariants_ok"] for x in b)
        cell_ok = ratio >= 0.98 and db >= da and inv
        ok &= cell_ok
        print(f"{name:<34} {da:>4}/{len(a):<2} {db:>4}/{len(b):<2} {ga:>10.2f} {gb:>10.2f} {ratio:>6.3f}"
              f"{'' if cell_ok else '  FAIL'}{'' if inv else ' (invariants)'}")
    print("falsifier holds" if ok else "falsifier FAILS")
    return 0 if ok else 1


def main() -> int:
    if sys.argv[1] == "--compare":
        return compare(json.loads(Path(sys.argv[2]).read_text()), json.loads(Path(sys.argv[3]).read_text()))
    jobs = [(s.name, seed) for s in scenarios() for seed in SEEDS]
    with get_context("spawn").Pool(int(os.environ.get("JOBS", "6")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    print(f"wrote {out}: {len(rows)} sessions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
