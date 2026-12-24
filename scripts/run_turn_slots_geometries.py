#!/usr/bin/env python3
"""W-slot Step 0, leg 2: how many distinct key-down lengths does a session actually key today? `sim`.

`docs/reference/prd_turn_slots_2026-11-08.md` §3. Runs protosim's standing matrix (`default_scenarios`, the
station's ACK model) and records every emission's key-down length (`Emission.t_end - t_start`, the span the
emitter keyed at its own rate) and rung, through `ReplayChannel.emit`. Lengths are counted at 10 ms.
Falsifier, written in the PRD before the run: candidate A fires if its count is not at most half of today's.

    python scripts/run_turn_slots_geometries.py results/turn_slots_step0/geometries.json --seeds 4 --jobs 2
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from collections import Counter  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]


def keydowns(job: tuple) -> dict:
    """One standing-matrix session; every key-down as (station, rung, seconds at 10 ms)."""
    name, seed = job
    from arq import protosim as P
    # The standing matrix as shipped (its scenarios default to the station's ACK model, "protocol").
    scen = {s.name: s for s in P.default_scenarios()}[name]
    seen: list[tuple[str, int, float]] = []
    emit = P.ReplayChannel.emit

    def logged(self, station, t_start, audio, fs_tx=None):
        em = emit(self, station, t_start, audio, fs_tx=fs_tx)
        seen.append((station, int(getattr(audio, "rung", -1)), round(em.t_end - em.t_start, 2)))
        return em

    P.ReplayChannel.emit = logged
    try:
        res = P.run_one(scen, seed)
    finally:
        P.ReplayChannel.emit = emit
    return {"scenario": name, "seed": seed, "completed": bool(res["delivery_complete"] and res["bit_exact"]), "keydowns": seen}


def report(rows: list[dict]) -> dict:
    allk = Counter((r, s) for row in rows for _st, r, s in row["keydowns"])
    lengths = Counter(s for (_r, s) in allk.elements())
    by_rung: dict[int, set] = {}
    for (r, s) in allk:
        by_rung.setdefault(r, set()).add(s)
    print(f"{sum(lengths.values())} key-downs, {len(lengths)} distinct lengths at 10 ms, "
          f"{len(allk)} distinct (rung, length) pairs")
    for r in sorted(by_rung):
        ls = sorted(by_rung[r])
        print(f"  rung {r:>2}: {len(ls):>3} lengths, {ls[0]:.2f}-{ls[-1]:.2f} s")
    for row in rows:
        print(f"  {row['scenario']:<28} seed {row['seed']}: {len(row['keydowns']):>4} key-downs, "
              f"{len({s for *_x, s in row['keydowns']}):>3} lengths, completed {row['completed']}")
    return {"n_keydowns": sum(lengths.values()), "n_lengths": len(lengths), "n_rung_lengths": len(allk),
            "by_rung": {r: sorted(v) for r, v in by_rung.items()}, "lengths": dict(lengths)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seeds", type=int, default=4)
    ap.add_argument("--jobs", type=int, default=2)
    a = ap.parse_args()
    from arq import protosim as P
    jobs = [(s.name, sd) for s in P.default_scenarios() for sd in range(a.seeds)]
    with Pool(a.jobs, maxtasksperchild=1) as pool:
        rows = pool.map(keydowns, jobs, chunksize=1)
    summary = report(rows)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"rows": rows, "summary": summary}, indent=1, default=str))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
