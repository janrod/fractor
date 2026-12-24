#!/usr/bin/env python3
"""Instruments for the below-band hold -- prd_short_payload_frame.md step 3 (b), F-b1/F-b2/F-b4.

INSTRUMENT, NOT DESIGN. Nothing here changes shipped behaviour. It measures the tree WITHOUT the
time-bounded hold (`fade_hold_s = 0.0`, passed explicitly): these instruments are what motivated
the hold (`prd_time_bounded_hold.md`, shipped at 900 s on the 2026-09-27 owner gate), their
reproduction gate is the pre-hold table, and `scripts/run_time_bounded_hold.py` is the harness
that measures the hold itself. The arms are the monkeypatches of
``scripts/run_short_control_protosim.py`` (A shipped, B full-frame control capped at rung 7,
C short control everywhere, D1 short in band + existing deep robust control below, D2 short in
band + B below), each installed for one cell and restored. What this adds is the scenarios the
(b) falsifiers name and the columns they are judged on:

  * the -18 dB fade at 300 / 600 / 1200 s (``protosim.fade_duration_scenarios``, F-b1: a fix that
    wins only at 600 s is fitted to the construction);
  * a peer that vanishes permanently mid-session (``protosim.peer_vanishes_scenarios``, F-b2:
    does the session END, and when);
  * per run: completion during vs after the fade (the lift is read off the scenario by
    ``protosim.fade_lift_s``, not a 612 s constant), keyed airtime summed from the timeline, each
    station's ``session-done`` time, ``gave_up`` on both ends, invariants including liveness, and
    the time from the fade lift to the first byte delivered after it (F-b4).

Reproduction gate (CLAUDE.md, "never trust a harness that has not decoded a known-good input"):
``--scenario fade+6-to--18@10s --arms A,B,C,D1,D2 --seeds 16`` must reproduce step 2's table,
A 0/16, B 14/16, C 0/16, D1 0/16, D2 14/16 with ``liveness@2``.

Evidence class: `sim` (protosim, measured FER surfaces, `ccir_moderate`).
    python scripts/run_below_band_hold_instruments.py --scenario fade+6-to--18@10s --arms A,B,C,D1,D2
    python scripts/run_below_band_hold_instruments.py --family sweep --family vanish --out r.json
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from multiprocessing import get_context
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from arq import protosim as ps  # noqa: E402

ARM_NAMES = {"A": "A shipped", "B": "B full-frame fallback", "C": "C short-frame fallback",
             "D1": "D1 short, deep robust", "D2": "D2 short, full below"}


def all_scenarios() -> list:
    return (list(ps.default_scenarios()) + list(ps.deep_fade_scenarios())
            + list(ps.fade_duration_scenarios()) + list(ps.peer_vanishes_scenarios()))


def summarise(rec: dict, timeline, scenario) -> dict:
    """The per-run columns F-b1/F-b2/F-b4 are judged on, from one protosim record + timeline."""
    lift = ps.fade_lift_s(scenario)
    air = sum(float(ev.detail.get("airtime_s", 0.0)) for ev in timeline if ev.kind == "tx")
    done_t: dict[str, float] = {}
    for ev in timeline:
        if ev.kind == "session-done" and ev.station not in done_t:
            done_t[ev.station] = float(ev.t)
    names = list(dict.fromkeys(ev.station for ev in timeline if ev.kind == "tx"))
    td = rec["t_delivered_s"]
    prog = rec["progress"]                                   # [t, rx wire bytes, frames acked]
    lift_to_first = None
    rx_at_lift = None
    if lift is not None:
        before = [p for p in prog if p[0] <= lift]
        rx_at_lift = before[-1][1] if before else 0
        after = [p for p in prog if p[0] > lift and p[1] > rx_at_lift]
        if after:
            lift_to_first = round(after[0][0] - lift, 3)
    last_tx = {n: max((ev.t for ev in timeline if ev.kind == "tx" and ev.station == n),
                      default=None) for n in names}
    return {
        "scenario": rec["scenario"], "seed": rec["seed"], "evidence": "sim",
        "complete": bool(rec["delivery_complete"]),
        "t_delivered_s": td,
        "during": bool(td is not None and lift is not None and td < lift),
        "lift_s": lift,
        "wire_bytes": rec["wire_bytes"], "wire_delivered_bytes": rec["wire_delivered_bytes"],
        "rx_at_lift": rx_at_lift,
        "lift_to_first_delivery_s": lift_to_first,
        "keydowns": rec["keydowns"],
        "air_s": round(air, 3),
        "elapsed_virtual_s": rec["elapsed_virtual_s"],
        "initiator_done_s": done_t.get("initiator"),
        "responder_done_s": done_t.get("responder"),
        "last_tx_s": last_tx,
        "gave_up": rec["gave_up"],
        "rungs_used": rec["rungs_used"],
        "invariants_failed": [k for k, v in rec["invariants"].items() if not v["ok"]],
        "invariant_detail": {k: v["detail"] for k, v in rec["invariants"].items() if not v["ok"]},
        "exception": rec["exception"],
    }


def run_cell(args) -> dict:
    """One (scenario, arm, seed) in a fresh interpreter state: install, run, restore."""
    sc_name, arm, seed = args
    import run_short_control_protosim as h
    from arq import wallclock_sim as wcs
    sc = next(s for s in all_scenarios() if s.name == sc_name)
    restore = h._arm(ARM_NAMES[arm])
    box = {}
    orig = wcs.WallClockSim.run

    def run(self, *a, **k):
        box["sim"] = self
        return orig(self, *a, **k)
    wcs.WallClockSim.run = run
    try:
        # Explicitly without the hold: see the module docstring.
        rec = ps.run_one(sc, seed, fade_hold_s=0.0)
    finally:
        wcs.WallClockSim.run = orig
        restore()
        # `_real_link_short` re-cuts the cached (19, 96) link to L48 in place; drop it so a later
        # arm in this worker never inherits the short preamble through the cache.
        ps._REAL.pop((h.SHORT_RUNG, h.SHORT_BITS), None)
    out = summarise(rec, box["sim"].timeline, sc)
    out["arm"] = arm
    return out


def _med(xs):
    xs = [x for x in xs if x is not None]
    return None if not xs else statistics.median(xs)


def _fmt(x, nd=0):
    return "-" if x is None else f"{x:.{nd}f}"


def table(rows: list[dict], seeds: int) -> str:
    lines = [f"{'scenario':<32}{'arm':<4}{'complete':>9}{'during':>7}{'after':>6}{'air s':>7}"
             f"{'kd':>6}{'lift->1st':>10}{'ini end':>9}{'rsp end':>9}{'gave_up':>8}  invariants"]
    order = []
    for r in rows:
        k = (r["scenario"], r["arm"])
        if k not in order:
            order.append(k)
    for sc, arm in order:
        rs = [r for r in rows if r["scenario"] == sc and r["arm"] == arm]
        done = sum(r["complete"] for r in rs)
        during = sum(r["during"] for r in rs)
        bad = [f"{k}@{r['seed']}" for r in rs for k in r["invariants_failed"]]
        l2f = [r["lift_to_first_delivery_s"] for r in rs]
        n_l2f = sum(x is not None for x in l2f)
        lines.append(
            f"{sc:<32}{arm:<4}{done:>5}/{len(rs):<3}{during:>7}{done - during:>6}"
            f"{statistics.mean(r['air_s'] for r in rs):>7.0f}"
            f"{statistics.mean(r['keydowns'] for r in rs):>6.1f}"
            f"{_fmt(_med(l2f)):>6}({n_l2f:>2})"
            f"{_fmt(_med([r['initiator_done_s'] for r in rs])):>9}"
            f"{_fmt(_med([r['responder_done_s'] for r in rs])):>9}"
            f"{sum(r['gave_up'] for r in rs):>8}  {'clean' if not bad else ','.join(bad)}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--scenario", action="append", default=None)
    ap.add_argument("--family", action="append", choices=("sweep", "vanish"), default=None)
    ap.add_argument("--arms", default="A,B,C,D1,D2")
    ap.add_argument("--jobs", type=int, default=4, help="worker processes (<= 4 on shared box)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    want = set(args.scenario or [])
    if args.family and "sweep" in args.family:
        want |= {s.name for s in ps.fade_duration_scenarios()}
    if args.family and "vanish" in args.family:
        want |= {s.name for s in ps.peer_vanishes_scenarios()}
    scs = [s.name for s in all_scenarios() if s.name in want]
    if not scs:
        ap.error("no scenario selected")
    arms = [a.strip() for a in args.arms.split(",")]
    cells = [(sc, arm, seed) for sc in scs for arm in arms for seed in range(args.seeds)]
    with get_context("spawn").Pool(max(1, min(4, args.jobs))) as pool:
        rows = pool.map(run_cell, cells, chunksize=1)
    print(f"S2 N=3/extra=4; {args.seeds} seeds; evidence class sim. 'lift->1st' = median s from "
          f"the fade lift to the first byte delivered after it (n seeds with one); 'ini/rsp end' "
          f"= median session-done time per station; '-' = none")
    print(table(rows, args.seeds))
    if args.out:
        Path(args.out).write_text(json.dumps({"evidence": "sim", "seeds": args.seeds,
                                              "arms": arms, "scenarios": scs, "runs": rows},
                                             indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
