#!/usr/bin/env python3
"""W-v5 item 3, re-checked against rung 14 (`prd_wire_v5_2026-10-13.md` §2, BACKLOG W-v5). `sim`.

Item 3 (a compact header on the 96-bit robust data frame, 7 payload bytes per frame against 1) was
justified on 600 B at -15 dB never completing in 3 h, and its falsifier asks the built format to bring
that under 1 h. Rung 14 (2026-10-14, 32-FSK at half baud, k = 972) now carries data to -14.4 dB@4k,
so today's ladder may already meet the bar without item 3.

This measures today's ladder, unchanged: robust sessions (robust control, `moderate`) of 600 B and
60 B at -15 / -16 / -17 / -18 / -20 dB@4k, 16 seeds, up to 3 h of virtual time each.

Reading rule, written 2026-10-16 before the run:
* if 600 B at -15 dB completes in at least 8 of 16 seeds with a median time under 1 h, item 3's
  falsifier as written is met without item 3, and item 3 is re-scoped;
* the re-scope depth is the shallowest SNR where today's 600 B median exceeds 1 h, or fewer than 8 of
  16 seeds complete; item 3's falsifier is restated there before any build;
* otherwise item 3 stands as written.

    JOBS=8 python scripts/run_v5_item3_recheck.py results/v5_item3/recheck.json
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
SNRS = (-15.0, -16.0, -17.0, -18.0, -20.0)
SIZES = (600, 60)
SEEDS = range(1, 1 + int(os.environ.get("SEEDS", "16")))
HOUR = 3600.0


def scenarios():
    from arq import protosim as ps
    return [ps.Scenario.static(f"static{snr:+.0f}-robust-{n}B", snr, robust_control=True,
                               payload_bytes=n, max_virtual_s=3 * HOUR, progress_window_s=1800.0)
            for n in SIZES for snr in SNRS]


def one(job):
    name, seed = job
    import arq.protosim as ps
    sc = next(s for s in scenarios() if s.name == name)
    r = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "complete": bool(r.get("delivery_complete")),
            "t_delivered_s": r.get("t_delivered_s"), "goodput_bps": r.get("goodput_bps"),
            "rungs_used": r.get("rungs_used"),
            "invariants_ok": all(v["ok"] for v in r["invariants"].values())}


def report(rows) -> None:
    print(f"{'scenario':<26}{'done':>7}{'median t (min)':>16}{'median bps':>12}  rungs")
    for sc in scenarios():
        d = [r for r in rows if r["scenario"] == sc.name]
        done = [r for r in d if r["complete"]]
        t = st.median([r["t_delivered_s"] for r in done]) / 60.0 if done else float("nan")
        g = st.median([r["goodput_bps"] or 0.0 for r in d])
        used = sorted({x for r in d for x in (r["rungs_used"] or [])})
        print(f"{sc.name:<26}{len(done):>4}/{len(d):<2}{t:>16.1f}{g:>12.2f}  {used}")
    bad = sum(not r["invariants_ok"] for r in rows)
    print(f"invariant failures: {bad}")


def main() -> int:
    if sys.argv[1] == "--report":
        report(json.loads(Path(sys.argv[2]).read_text()))
        return 0
    jobs = [(s.name, sd) for s in scenarios() for sd in SEEDS]
    with Pool(int(os.environ.get("JOBS", "8")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    report(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
