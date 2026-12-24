#!/usr/bin/env python3
"""T-qam path step 3b: does the turn price charge the acknowledgement's real airtime? (`sim`, protosim)

`arq/airtime.py` `CostModel.cycle_s` prices a turn as burst + turnaround + ACK + turnaround, with the ACK
charged as ONE frame of the data rung (`burst_bps_s(info_bps, 1, k)`). In sessions the reply rides the rung
commanded for the return direction or the detected ACK. The dead-air term was settled on the bench 2026-10-18
(`c_turn_span_2026-10-18.md`); this measures the other term.

Per session it walks protosim's `WallClockSim.timeline`: every data burst (a `tx` carrying DATA) followed by
the peer's next `tx` is one turn, and that reply's `airtime_s` is set against the price's ACK term for the
data rung (`ctl.cost.burst_bps_s(info_bps, 1, k)` on the station's own controller).

Reading rule, written 2026-10-18 before the run, per data rung with at least 20 turns, per ACK model:
* measured / priced median > 1.5 -> the ACK term under-charges the turn on that rung (a pricing proposal);
* 0.67 ... 1.5 -> the ACK term is right there;
* < 0.67 -> it over-charges.

    JOBS=8 python scripts/run_ack_term_check.py out.json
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
SEEDS = range(1, 9)
CELLS = [("good", s) for s in (16.0, 20.0, 24.0, 28.0)] + [("moderate", s) for s in (8.0, 12.0, 16.0)]
ACKS = ("protocol", "frame")


def one(job):
    ch, snr, ack, seed = job
    import arq.protosim as ps
    import arq.wallclock_sim as w
    box = []
    orig = w.WallClockSim.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        box.append(self)
    w.WallClockSim.__init__ = init
    sc = ps.Scenario.static(f"{ch}{snr:+.0f}", snr, payload_bytes=20000, doppler=0.1)
    sc = replace(sc, surface_channel=ch, ack_model=ack, fer_source="chain")
    rec = ps.run_one(sc, seed)
    sim = box[0]
    stations = {sim.a.name: sim.a, sim.b.name: sim.b}
    from arq.rate_control import DEFAULT_LADDER
    txs = [e for e in sim.timeline if e.kind == "tx"]
    turns = []
    for cur, nxt in zip(txs, txs[1:]):
        if cur.station == nxt.station:
            continue
        frames = cur.detail.get("frames")
        names = cur.detail.get("types") or []
        if "DATA" not in names:
            continue
        r = int(cur.detail["rung"])
        op = DEFAULT_LADDER[r]
        if stations[cur.station].link.link(r).is_robust:
            continue
        ctl = stations[cur.station].link._ctl
        k = stations[cur.station].link.link(r).k
        priced = float(ctl.cost.burst_bps_s(op.info_bps, 1, k))
        turns.append({"rung": r, "priced_ack_s": round(priced, 3),
                      "reply_s": float(nxt.detail.get("airtime_s", 0.0)), "reply_rung": nxt.detail.get("rung")})
    return {"channel": ch, "snr": snr, "ack": ack, "seed": seed, "turns": turns,
            "done": rec.get("delivery_complete")}


def main():
    jobs = [(c, s, a, sd) for c, s in CELLS for a in ACKS for sd in SEEDS]
    with Pool(int(os.environ.get("JOBS", "8")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    for ack in ACKS:
        by: dict[int, list] = {}
        for r in rows:
            if r["ack"] == ack:
                for t in r["turns"]:
                    by.setdefault(t["rung"], []).append(t)
        print(f"\nACK model `{ack}`: data rung, n turns, priced ACK s, measured reply s (median), ratio, reply rungs")
        for rung in sorted(by):
            ts = by[rung]
            pr = st.median(t["priced_ack_s"] for t in ts)
            me = st.median(t["reply_s"] for t in ts)
            ratio = me / pr if pr else float("inf")
            rr = sorted({t["reply_rung"] for t in ts})
            verdict = ("" if len(ts) < 20 else " UNDER-charges" if ratio > 1.5 else
                       " right" if ratio >= 0.67 else " OVER-charges")
            print(f"  {rung:>3} {len(ts):>5} {pr:>8.3f} {me:>8.3f} {ratio:>6.2f}{verdict}  {rr}")


if __name__ == "__main__":
    main()
