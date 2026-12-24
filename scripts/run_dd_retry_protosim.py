#!/usr/bin/env python3
"""Falsifier 2 of `prd_fst4_robust_rung_2026-10-12.md` §5a: does the robust DD retry slow robust
establishment? `sim`, protosim.

Protosim decides each frame's fate from its rung's FER row by SNR (control frames included: the
short control frame rides rung 7's row). The retry changes the receiver, not the controller, so
only the FATE model is swapped. `FerModel._curve` returns, for rungs 4/7/8/9 on `moderate`,
rows measured by `run_dd_retry_surface.py --grid crawl` (paired, 256 seeds per crawl grid point,
real DATA frames, own acquisition). The controller's belief (`arq.rate_control.expected_fer`, the
committed crawl surface) is untouched, as in a station run with `--robust-dd-retry`.

Arms, 32 paired seeds per cell:
* `ship_m`: the shipped receiver's rows from that same measurement;
* `dd`: the retry's rows;
* `today`: the committed surface, as a reference for the measurement itself.

Rows outside the measured range: below it the measured bottom value (both arms ~1.0, printed);
above it the committed surface's value for both arms.

Metrics per session: `t_est_s`, the initiator's first DATA transmission (establishment over; the
session is carrying data), and `t_delivered_s`.

Falsifier, written in the PRD before the build: establishment at -15/-18/-20 dB (robust control,
60 B, `moderate`) must take <= 1.0x as long with the retry as without (median over seeds, a
session that never establishes counted as never). The other cells are informative.

    JOBS=10 python scripts/run_dd_retry_protosim.py results/dd_retry_surface/crawl_rows_moderate_2026-10-12.json out.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import math  # noqa: E402
import statistics as st  # noqa: E402
import sys  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

ARMS = ("today", "ship_m", "dd")
RUNGS = (4, 7, 8, 9)
FALSIFIER_SNRS = (-15.0, -18.0, -20.0)
SEEDS = 32


def scenarios():
    from arq import protosim as ps
    out = []
    for snr in FALSIFIER_SNRS + (-12.0, -10.0, -8.0):
        out.append(ps.Scenario.static(f"static{snr:+.0f}-robust-60B", snr, robust_control=True,
                                      payload_bytes=60, max_virtual_s=7200.0,
                                      progress_window_s=1800.0))
    for snr in (-8.0, -5.0):
        out.append(ps.Scenario.static(f"static{snr:+.0f}-robust-3k", snr, robust_control=True,
                                      payload_bytes=3000, max_virtual_s=7200.0,
                                      progress_window_s=1800.0))
    return out


def build_rows(path: str) -> dict:
    """{arm: {rung: row on the crawl grid}} for the measured arms."""
    from arq.fer_surface_crawl import FER_SURFACE, SNR_GRID_DB
    from arq.rate_control import DEFAULT_LADDER
    data = json.loads(Path(path).read_text())
    grid = [float(g) for g in SNR_GRID_DB]
    out = {"ship_m": {}, "dd": {}}
    for r in RUNGS:
        rr = [d for d in data if d["rung"] == r and d["channel"] == "moderate"]
        snrs = sorted({d["snr"] for d in rr})
        committed = FER_SURFACE[DEFAULT_LADDER[r].fer_key]["moderate"]
        for arm, key in (("ship_m", "shipped"), ("dd", "dd")):
            meas = {s: 1.0 - float(np.mean([d[key] for d in rr if d["snr"] == s])) for s in snrs}
            row = []
            for g, c in zip(grid, committed):
                if g < snrs[0] - 1e-9:
                    row.append(meas[snrs[0]])
                elif g > snrs[-1] + 1e-9:
                    row.append(float(c))
                else:
                    row.append(meas[min(snrs, key=lambda s: abs(s - g))])
            out[arm][r] = row
            print(f"rung {r} {arm}: bottom {snrs[0]:+.1f} dB FER {meas[snrs[0]]:.3f}, "
                  f"top {snrs[-1]:+.1f} dB FER {meas[snrs[-1]]:.3f}", flush=True)
    return out


_ROWS: dict = {}


def one(job: tuple) -> dict:
    name, seed, arm, rows_path = job
    import arq.protosim as ps
    from arq.fer_surface_crawl import SNR_GRID_DB
    from arq.rate_control import DEFAULT_LADDER
    if arm != "today":
        if rows_path not in _ROWS:
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                _ROWS[rows_path] = build_rows(rows_path)
        rows = _ROWS[rows_path][arm]
        orig = ps.FerModel._curve

        def _curve(self, rung, _orig=orig, _rows=rows):
            if self.channel == "moderate" and rung in _rows:
                return _rows[rung], SNR_GRID_DB
            return _orig(self, rung)
        ps.FerModel._curve = _curve
    real_metrics = ps._metrics

    def metrics(scenario, seed_, a, b, sim, *rest, **kw):
        rec = real_metrics(scenario, seed_, a, b, sim, *rest, **kw)
        t = [ev.t for ev in sim.timeline if ev.kind == "tx" and ev.station == a.name
             and "DATA" in ev.detail.get("types", [])]
        rec["t_est_s"] = round(min(t), 3) if t else None
        return rec
    ps._metrics = metrics
    sc = next(s for s in scenarios() if s.name == name)
    r = ps.run_one(sc, int(seed))
    ps._metrics = real_metrics
    return {"scenario": name, "seed": seed, "arm": arm, "t_est_s": r.get("t_est_s"),
            "gave_up": r.get("gave_up"), "elapsed_virtual_s": r.get("elapsed_virtual_s"),
            "t_delivered_s": r.get("t_delivered_s"), "complete": r.get("delivery_complete"),
            "goodput_bps": r.get("goodput_bps"), "rungs_used": r.get("rungs_used")}


def _med(xs) -> float:
    return st.median([math.inf if x is None else x for x in xs])


def main() -> None:
    rows_path, out_path = sys.argv[1], sys.argv[2]
    build_rows(rows_path)
    jobs = [(s.name, sd, arm, rows_path) for s in scenarios() for sd in range(1, SEEDS + 1)
            for arm in ARMS]
    with Pool(int(os.environ.get("JOBS", "10")), maxtasksperchild=1) as pool:
        res = pool.map(one, jobs, chunksize=1)
    Path(out_path).write_text(json.dumps(res, indent=1))
    by: dict = {}
    for r in res:
        by.setdefault(r["scenario"], {}).setdefault(r["arm"], []).append(r)
    fired = []
    print(f"\n{'scenario':<24}" + "".join(f"{a + ' t_est':>15}" for a in ARMS)
          + f"{'dd/ship_m':>11}" + "".join(f"{a + ' t_dlv':>13}" for a in ARMS)
          + "".join(f"{a + ' done':>12}" for a in ARMS))
    for name, d in by.items():
        te = {a: _med([r["t_est_s"] for r in d[a]]) for a in ARMS}
        done = {a: sum(bool(r["complete"]) for r in d[a]) for a in ARMS}
        rat = (te["dd"] / te["ship_m"]) if math.isfinite(te["ship_m"]) else (
            0.0 if math.isfinite(te["dd"]) else 1.0)
        td = {a: _med([r["t_delivered_s"] for r in d[a]]) for a in ARMS}
        print(f"{name:<24}" + "".join(f"{te[a]:>15.1f}" for a in ARMS) + f"{rat:>11.3f}"
              + "".join(f"{td[a]:>13.0f}" for a in ARMS)
              + "".join(f"{done[a]:>9}/{len(d[a]):<2}" for a in ARMS))
        if any(name.startswith(f"static{s:+.0f}-") and name.endswith("60B") for s in FALSIFIER_SNRS) \
                and rat > 1.0:
            fired.append(name)
    print(f"\nfalsifier 2 (-15/-18/-20 dB, dd/ship_m <= 1.0): "
          f"{'FIRES on ' + ', '.join(fired) if fired else 'passes'}")


if __name__ == "__main__":
    main()
