#!/usr/bin/env python3
"""The T_hold sweep for the time-bounded hold -- prd_time_bounded_hold.md, F-b1..F-b4.

INSTRUMENT. The hold is `TurnConfig.fade_hold_s`, shipped at T = 900 s (owner gate 2026-09-27);
this script sets it EXPLICITLY per cell through `protosim.run_one(fade_hold_s=)`, so every arm
means the same thing whatever the default is. Arms:

  nohold    fade_hold_s = 0: the pre-gate tree (S2 N=3 / extra=4, A7 (a) short control), i.e.
            the window budget alone -- the reference every hold arm is compared against
  B         full-frame control capped at rung 7 (`run_short_control_protosim._arm`), the
            "best alternative arm" the (b) instruments named -- reference only
  hold@T    fade_hold_s = T for every T in --holds

Scenario families (all selectable, `protosim` names):
  sweep     the -18 dB fade at 300 / 600 / 1200 s          (F-b1, F-b4)
  deep13    fade+6-to--13@10s, in-band rescue during the fade (F-b1b)
  vanish    vanish@10s, fade+6-to--13@10s-vanish@300s      (F-b2)
  matrix    default_scenarios(): byte-identity against nohold (F-b3)

Per run it records what the falsifiers are judged on: completion during / after the lift, keyed
airtime summed from the timeline, key-downs, each station's session-done, its LAST PROGRESS stamp
(`TurnSession._t_last_progress`), its own longest recovery cycle W_own (decode to decode on its
own timeline: key-up + key-down + ceiling + decode), whether done <= last_progress + T + W_own,
`gave_up_by_hold`,
the longest no-progress gap in the session, lift -> first delivery, invariants, and a hash of the
tx timeline so byte-identity against nohold is a comparison and not a claim.

Reproduction gate: `--family vanish --arms nohold --holds 0 --seeds 1` must give elapsed
522.802 s on `vanish@10s` seed 0, the 25-window give-up of `s2_termination_2026-09-27.md`.

Evidence class: `sim`. BLAS pinned; at most 3 worker processes (a shared box).
    python scripts/run_time_bounded_hold.py --family sweep --family vanish --family deep13
    python scripts/run_time_bounded_hold.py --family matrix --holds 180,600,1200
"""
from __future__ import annotations

import argparse
import hashlib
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

DEFAULT_HOLDS = (120.0, 180.0, 300.0, 450.0, 600.0, 750.0, 900.0, 1200.0, 1500.0, 1800.0)
MAX_JOBS = 3


def all_scenarios() -> list:
    return (list(ps.default_scenarios()) + list(ps.deep_fade_scenarios())
            + list(ps.fade_duration_scenarios()) + list(ps.peer_vanishes_scenarios()))


def family(name: str) -> set[str]:
    return {
        "sweep": {s.name for s in ps.fade_duration_scenarios()},
        "deep13": {"fade+6-to--13@10s"},
        "vanish": {s.name for s in ps.peer_vanishes_scenarios()},
        "matrix": {s.name for s in ps.default_scenarios()},
    }[name]


def _own_window_s(timeline, name: str) -> float:
    """The station's longest own recovery cycle, decode to decode: key-up + key-down + listen
    ceiling + decode latency. Measured, not summed -- a summed ceiling-plus-airtime missed the
    decode latency and failed the bound by 2.3 s on the first run."""
    ts = [float(ev.t) for ev in timeline if ev.kind == "decode" and ev.station == name]
    return max((b - a for a, b in zip(ts, ts[1:])), default=0.0)


def summarise(rec: dict, sim, scenario, hold_s: float) -> dict:
    timeline = sim.timeline
    lift = ps.fade_lift_s(scenario)
    air = sum(float(ev.detail.get("airtime_s", 0.0)) for ev in timeline if ev.kind == "tx")
    done_t: dict[str, float] = {}
    for ev in timeline:
        if ev.kind == "session-done" and ev.station not in done_t:
            done_t[ev.station] = float(ev.t)
    td = rec["t_delivered_s"]
    prog = rec["progress"]
    lift_to_first = None
    if lift is not None:
        before = [p for p in prog if p[0] <= lift]
        rx_at_lift = before[-1][1] if before else 0
        after = [p for p in prog if p[0] > lift and p[1] > rx_at_lift]
        if after:
            lift_to_first = round(after[0][0] - lift, 3)
    gaps = [b[0] - a[0] for a, b in zip(prog, prog[1:])]
    tail = rec["elapsed_virtual_s"] - (prog[-1][0] if prog else 0.0)
    stations = {}
    for st in (sim.a, sim.b):
        s = st.sess
        t_last = s._t_last_progress
        w_own = _own_window_s(timeline, st.name)
        done = done_t.get(st.name)
        bound_ok = None
        if hold_s > 0 and done is not None and t_last is not None and s.gave_up_by_hold:
            bound_ok = bool(hold_s <= done - t_last <= hold_s + w_own + 1e-6)
        stations[st.name] = {
            "done_s": done, "t_last_progress_s": t_last, "w_own_s": round(w_own, 3),
            "gave_up": bool(s.gave_up), "gave_up_by_hold": bool(s.gave_up_by_hold),
            "hold_windows": int(s.hold_windows), "retries_at_end": int(s.retries),
            "bound_ok": bound_ok, "state": s.state.name,
        }
    rows = [(round(ev.t, 3), ev.station, ev.detail.get("rung"), ev.detail.get("frames"),
             ev.detail.get("airtime_s")) for ev in timeline if ev.kind == "tx"]
    return {
        "scenario": rec["scenario"], "seed": rec["seed"], "evidence": "sim",
        "hold_s": hold_s,
        "complete": bool(rec["delivery_complete"]),
        "t_delivered_s": td,
        "during": bool(td is not None and lift is not None and td < lift),
        "lift_s": lift,
        "wire_delivered_bytes": rec["wire_delivered_bytes"], "wire_bytes": rec["wire_bytes"],
        "lift_to_first_delivery_s": lift_to_first,
        "max_no_progress_gap_s": round(max(gaps + [tail]), 3) if prog else None,
        "keydowns": rec["keydowns"], "air_s": round(air, 3),
        "elapsed_virtual_s": rec["elapsed_virtual_s"],
        "gave_up": rec["gave_up"],
        "stations": stations,
        "rungs_used": rec["rungs_used"],
        "invariants_failed": [k for k, v in rec["invariants"].items() if not v["ok"]],
        "exception": rec["exception"],
        "tx_hash": hashlib.sha1(repr(rows).encode()).hexdigest(),
    }


def run_cell(args) -> dict:
    sc_name, arm, hold_s, seed = args
    from arq import wallclock_sim as wcs
    sc = next(s for s in all_scenarios() if s.name == sc_name)
    restore = None
    if arm == "B":
        import run_short_control_protosim as h
        restore = h._arm("B full-frame fallback")
    box = {}
    orig = wcs.WallClockSim.run

    def run(self, *a, **k):
        box["sim"] = self
        return orig(self, *a, **k)
    wcs.WallClockSim.run = run
    try:
        rec = ps.run_one(sc, seed, fade_hold_s=float(hold_s))
    finally:
        wcs.WallClockSim.run = orig
        if restore is not None:
            restore()
    out = summarise(rec, box["sim"], sc, float(hold_s))
    out["arm"] = arm
    return out


def _med(xs):
    xs = [x for x in xs if x is not None]
    return None if not xs else statistics.median(xs)


def _fmt(x, nd=0):
    return "-" if x is None else f"{x:.{nd}f}"


def table(rows: list[dict]) -> str:
    ref = {(r["scenario"], r["seed"]): r["tx_hash"] for r in rows if r["arm"] == "nohold"}
    hdr = (f"{'scenario':<32}{'arm':<10}{'complete':>9}{'during':>7}{'air s':>7}{'kd':>6}"
           f"{'lift->1st':>10}{'ini end':>9}{'rsp end':>9}{'gave_up':>8}{'byhold':>7}"
           f"{'bound':>7}{'maxgap':>8}{'=nohd':>6}  invariants")
    lines = [hdr]
    order: list[tuple] = []
    for r in rows:
        k = (r["scenario"], r["arm"], r["hold_s"])
        if k not in order:
            order.append(k)
    for sc, arm, hold in order:
        rs = [r for r in rows if r["scenario"] == sc and r["arm"] == arm and r["hold_s"] == hold]
        n = len(rs)
        done = sum(r["complete"] for r in rs)
        during = sum(r["during"] for r in rs)
        bad = [f"{k}@{r['seed']}" for r in rs for k in r["invariants_failed"]]
        bad += [f"exc@{r['seed']}" for r in rs if r["exception"]]
        l2f = [r["lift_to_first_delivery_s"] for r in rs]
        byhold = sum(any(s["gave_up_by_hold"] for s in r["stations"].values()) for r in rs)
        bounds = [s["bound_ok"] for r in rs for s in r["stations"].values()
                  if s["bound_ok"] is not None]
        bound = "-" if not bounds else f"{sum(bounds)}/{len(bounds)}"
        same = "-"
        if arm != "nohold":
            same = f"{sum(ref.get((r['scenario'], r['seed'])) == r['tx_hash'] for r in rs)}"
        label = arm if arm != "hold" else f"hold@{hold:g}"
        lines.append(
            f"{sc:<32}{label:<10}{done:>5}/{n:<3}{during:>7}"
            f"{statistics.mean(r['air_s'] for r in rs):>7.0f}"
            f"{statistics.mean(r['keydowns'] for r in rs):>6.1f}"
            f"{_fmt(_med(l2f)):>6}({sum(x is not None for x in l2f):>2})"
            f"{_fmt(_med([r['stations']['initiator']['done_s'] for r in rs])):>9}"
            f"{_fmt(_med([r['stations']['responder']['done_s'] for r in rs])):>9}"
            f"{sum(r['gave_up'] for r in rs):>8}{byhold:>7}{bound:>7}"
            f"{_fmt(max(r['max_no_progress_gap_s'] or 0 for r in rs)):>8}{same:>6}"
            f"  {'clean' if not bad else ','.join(bad[:6])}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--scenario", action="append", default=None)
    ap.add_argument("--family", action="append", choices=("sweep", "deep13", "vanish", "matrix"),
                    default=None)
    ap.add_argument("--arms", default="nohold,B,hold")
    ap.add_argument("--holds", default=",".join(f"{h:g}" for h in DEFAULT_HOLDS))
    ap.add_argument("--jobs", type=int, default=MAX_JOBS, help=f"worker processes (<= {MAX_JOBS})")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    want = set(args.scenario or [])
    for f in args.family or []:
        want |= family(f)
    scs = [s.name for s in all_scenarios() if s.name in want]
    if not scs:
        ap.error("no scenario selected")
    arms = [a.strip() for a in args.arms.split(",")]
    holds = [float(h) for h in args.holds.split(",") if h.strip()]
    cells = []
    for sc in scs:
        for arm in arms:
            for hold in (holds if arm == "hold" else [0.0]):
                if arm == "hold" and hold <= 0:
                    continue
                cells += [(sc, arm, hold, seed) for seed in range(args.seeds)]
    with get_context("spawn").Pool(max(1, min(MAX_JOBS, args.jobs))) as pool:
        rows = pool.map(run_cell, cells, chunksize=1)
    print(f"S2 N=3/extra=4, A7 (a) short control; {args.seeds} seeds; evidence class sim. "
          f"'byhold' = sessions where either station's give-up was the hold's; 'bound' = "
          f"stations with done <= last_progress + T + W_own, over stations the hold ended; "
          f"'maxgap' = longest no-progress stretch (s) over the cell; '=nohold' = seeds whose "
          f"tx timeline hashes equal to nohold's")
    print(table(rows))
    if args.out:
        Path(args.out).write_text(json.dumps({"evidence": "sim", "seeds": args.seeds,
                                              "arms": arms, "holds": holds, "scenarios": scs,
                                              "runs": rows}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
