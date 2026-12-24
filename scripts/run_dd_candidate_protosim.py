#!/usr/bin/env python3
"""The robust floors re-declaration priced with the full candidate surface, every channel. `sim`, protosim.

`run_dd_floors_protosim.py` priced the re-declaration on `moderate` rows only. This uses the
candidate surface `scripts/emit_dd_crawl_candidate.py` writes (the retry's rows for rungs
16/19/20/21 on all five crawl channels, `dd_crawl_rows_2026-10-13.md`), as the change would ship.

Arms (16 paired seeds):
* `today`: the committed crawl surface for both frame fate and controller belief;
* `flag`: fate from the candidate, belief from the committed surface (`--robust-dd-retry` on, floors
  unchanged);
* `full`: fate and belief from the candidate, and the floors of 16/19/20/21 at their `moderate`
  candidate crossings (the re-declaration).

The candidate rows are written into `arq.fer_surface_crawl.FER_SURFACE` (the one dict the controller
and protosim's fate model share) for `full`. For `flag` only `FerModel._curve` reads them. Floors
are patched on the shared `OperatingPoint` objects; each worker runs one session
(`maxtasksperchild=1`).

Scenarios: the standing matrix, and deep robust 3 kB at −12 / −10 / −8 / −5 / −3 dB on each of
`moderate`, `good` and `poor`.

Falsifier, written 2026-10-13 before the run: the re-declaration (`full` against `flag`) is worth
proposing only if it is >= 5% faster (median goodput) in >= 2 deep cells and no scenario is < 0.95x.

    JOBS=10 python scripts/run_dd_candidate_protosim.py out.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import importlib.util  # noqa: E402
import json  # noqa: E402
import statistics as st  # noqa: E402
import sys  # noqa: E402
from dataclasses import replace  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
CANDIDATE = _REPO / "results" / "dd_retry_surface" / "fer_surface_crawl_dd_candidate.py"
ARMS = ("today", "flag", "full")
SEEDS = range(1, 17)
RUNGS = (4, 7, 8, 9)


def scenarios():
    from arq import protosim as ps
    out = list(ps.default_scenarios())
    for ch in ("moderate", "good", "poor"):
        for snr in (-12.0, -10.0, -8.0, -5.0, -3.0):
            sc = ps.Scenario.static(f"{ch}{snr:+.0f}-robust-3k", snr, robust_control=True,
                                    payload_bytes=3000, max_virtual_s=7200.0,
                                    progress_window_s=1800.0)
            out.append(replace(sc, surface_channel=ch))
    return out


def _candidate():
    sp = importlib.util.spec_from_file_location("_dd_candidate", CANDIDATE)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m.FER_SURFACE


def one(job):
    name, seed, arm = job
    import arq.protosim as ps
    from arq.fer_surface_crawl import FER_SURFACE, SNR_GRID_DB
    from arq.rate_control import DEFAULT_LADDER, fer_crossing_db
    if arm != "today":
        cand = _candidate()
        keys = {DEFAULT_LADDER[r].fer_key: r for r in RUNGS}
        if arm == "full":
            for k in keys:
                FER_SURFACE[k] = dict(cand[k])
            for k, r in keys.items():
                x, _tag = fer_crossing_db(SNR_GRID_DB, cand[k]["moderate"])
                object.__setattr__(DEFAULT_LADDER[r], "snr_floor_db", round(float(x), 1))
        else:
            orig = ps.FerModel._curve

            def _curve(self, rung, _orig=orig):
                k = DEFAULT_LADDER[rung].fer_key
                if k in keys and self.channel in cand[k]:
                    return cand[k][self.channel], SNR_GRID_DB
                return _orig(self, rung)
            ps.FerModel._curve = _curve
    sc = next(s for s in scenarios() if s.name == name)
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm, "goodput_bps": rec.get("goodput_bps"),
            "complete": rec.get("delivery_complete"),
            "invariants_ok": all(v["ok"] for v in rec["invariants"].values()),
            "rungs_used": rec.get("rungs_used")}


def main():
    names = [s.name for s in scenarios()]
    assert len(set(names)) == len(names)
    jobs = [(n, sd, a) for n in names for sd in SEEDS for a in ARMS]
    with Pool(int(os.environ.get("JOBS", "10")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    print(f"{'scenario':<26}" + "".join(f"{a:>10}" for a in ARMS)
          + f"{'flag/today':>12}{'full/flag':>11}{'done':>12}")
    better, worse = [], []
    for n in names:
        d = {a: [r for r in rows if r["scenario"] == n and r["arm"] == a] for a in ARMS}
        m = {a: st.median([r["goodput_bps"] or 0.0 for r in d[a]]) for a in ARMS}

        def ratio(x, y):
            return x / y if y else (float("inf") if x else 1.0)
        rf, rt = ratio(m["full"], m["flag"]), ratio(m["flag"], m["today"])
        done = "/".join(str(sum(bool(r["complete"]) for r in d[a])) for a in ARMS)
        print(f"{n:<26}" + "".join(f"{m[a]:>10.2f}" for a in ARMS) + f"{rt:>12.3f}{rf:>11.3f}{done:>12}")
        if rf < 0.95:
            worse.append(n)
        if rf >= 1.05 and "robust-3k" in n:
            better.append(n)
    bad = sum(not r["invariants_ok"] for r in rows)
    ok = len(better) >= 2 and not worse
    print(f"\n>= 5% faster (deep): {better or '-'}; < 0.95x: {worse or '-'}; invariant violations: {bad}"
          f" -> re-declaration {'worth proposing' if ok else 'falsified'}")


if __name__ == "__main__":
    main()
