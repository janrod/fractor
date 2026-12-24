#!/usr/bin/env python3
"""What re-declaring the robust floors from the DD retry's rows would buy in sessions. `sim`, protosim.

The retry (`RungLink.robust_dd_retry`) lowers rungs 4/7/8/9's FER on `moderate`
(`dd_retry_f2_2026-10-12.md`, 256 paired seeds per crawl grid point). With the controller's
belief left at today's rows it only saves retransmissions near a floor (falsifier 2's re-run: −8%
at −8 dB 3 kB). This prices the owner's call #1: let the controller believe the new rows and
re-declare the floors at their crossings, so selection reaches the deeper rungs.

Arms, all from the same measurement (`results/dd_retry_surface/crawl_rows_moderate_2026-10-12.json`):
* `ship_m`: fate and belief are the measured shipped-receiver rows;
* `dd_fate`: fate is the retry's rows, belief stays `ship_m` (the flag on, floors unchanged);
* `dd_full`: fate and belief are the retry's rows, and `DEFAULT_LADDER` floors for 16/19/20/21 are
  moved to their crossings (the re-declaration).

The rows are patched into `arq.fer_surface_crawl.FER_SURFACE`, the one dict both the controller
(`arq.rate_control`) and protosim's fate model read, so belief and fate move together.

Scenarios: the standing matrix and deep robust 3 kB at −15 / −12 / −10 / −8 / −5 / −3 dB (robust
control, `moderate`), 16 paired seeds.

Falsifier, written 2026-10-13 before the run: the re-declaration (`dd_full` against `dd_fate`) is
worth proposing only if it is >= 5% faster (median goodput) in >= 2 deep cells and no scenario is
< 0.95x.

    JOBS=10 python scripts/run_dd_floors_protosim.py out.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import statistics as st  # noqa: E402
import sys  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
ROWS = _REPO / "results" / "dd_retry_surface" / "crawl_rows_moderate_2026-10-12.json"
ARMS = ("ship_m", "dd_fate", "dd_full")
SEEDS = range(1, 17)
DEEP = (-15.0, -12.0, -10.0, -8.0, -5.0, -3.0)


def scenarios():
    from arq import protosim as ps
    out = list(ps.default_scenarios())
    for snr in DEEP:
        out.append(ps.Scenario.static(f"static{snr:+.0f}-robust-3k", snr, robust_control=True,
                                      payload_bytes=3000, max_virtual_s=7200.0,
                                      progress_window_s=1800.0))
    return out


def _patch_rows(rows: dict) -> None:
    from arq.fer_surface_crawl import FER_SURFACE
    from arq.rate_control import DEFAULT_LADDER
    for r, row in rows.items():
        FER_SURFACE[DEFAULT_LADDER[r].fer_key]["moderate"] = tuple(row)


def one(job):
    name, seed, arm = job
    import contextlib
    import io

    import arq.protosim as ps
    import run_dd_retry_protosim as R
    from arq.fer_surface_crawl import SNR_GRID_DB
    from arq.rate_control import DEFAULT_LADDER, fer_crossing_db
    with contextlib.redirect_stdout(io.StringIO()):
        rows = R.build_rows(str(ROWS))
    belief = rows["dd" if arm == "dd_full" else "ship_m"]
    _patch_rows(belief)
    if arm == "dd_fate":
        orig = ps.FerModel._curve

        def _curve(self, rung, _orig=orig, _rows=rows["dd"]):
            if self.channel == "moderate" and rung in _rows:
                return _rows[rung], SNR_GRID_DB
            return _orig(self, rung)
        ps.FerModel._curve = _curve
    if arm == "dd_full":
        # DEFAULT_LADDER is a tuple every module imported by name, so the re-declaration patches
        # the shared OperatingPoint objects in place (worker-local; maxtasksperchild=1).
        for r, row in rows["dd"].items():
            x, _tag = fer_crossing_db(SNR_GRID_DB, row)
            object.__setattr__(DEFAULT_LADDER[r], "snr_floor_db", round(float(x), 1))
    sc = next(s for s in scenarios() if s.name == name)
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm, "goodput_bps": rec.get("goodput_bps"),
            "complete": rec.get("delivery_complete"), "t_delivered_s": rec.get("t_delivered_s"),
            "invariants_ok": all(v["ok"] for v in rec["invariants"].values()),
            "rungs_used": rec.get("rungs_used")}


def main():
    names = [s.name for s in scenarios()]
    jobs = [(n, sd, a) for n in names for sd in SEEDS for a in ARMS]
    with Pool(int(os.environ.get("JOBS", "10")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    print(f"{'scenario':<26}" + "".join(f"{a:>10}" for a in ARMS) + f"{'full/fate':>11}{'done':>12}")
    better, worse = [], []
    for n in names:
        d = {a: [r for r in rows if r["scenario"] == n and r["arm"] == a] for a in ARMS}
        m = {a: st.median([r["goodput_bps"] or 0.0 for r in d[a]]) for a in ARMS}
        rat = m["dd_full"] / m["dd_fate"] if m["dd_fate"] else (float("inf") if m["dd_full"] else 1.0)
        done = "/".join(str(sum(bool(r["complete"]) for r in d[a])) for a in ARMS)
        print(f"{n:<26}" + "".join(f"{m[a]:>10.2f}" for a in ARMS) + f"{rat:>11.3f}{done:>12}")
        if rat < 0.95:
            worse.append(n)
        if rat >= 1.05 and "robust-3k" in n:
            better.append(n)
    bad = sum(not r["invariants_ok"] for r in rows)
    ok = len(better) >= 2 and not worse
    print(f"\n>= 5% faster (deep): {better or '-'}; < 0.95x: {worse or '-'}; invariant violations: {bad}"
          f" -> re-declaration {'worth proposing' if ok else 'not worth proposing (falsified)'}")


if __name__ == "__main__":
    main()
