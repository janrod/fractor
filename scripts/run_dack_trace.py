#!/usr/bin/env python3
"""Trace one deep session: where each detected ACK lands, and when each window stops. `passband-sim`.

The trace behind `docs/bench_results/dack_trace_2026-10-18.md` (H-dack20). One full-ladder session of
`scripts/run_dack_depth.py` (1500 B, the detected ACK on), logging as they happen:

* ``dack_tx``  every detected ACK keyed: who, code, length in chips, the route rung that sized it, and the
               peer's report it was sized under;
* ``det``      every span `DackPhy.detect` is handed: who, the listening window's open time, its length,
               what it found;
* ``window``   every streaming window: who, opened when, its ceiling, how long after opening it stopped
               (a window that waits for its ceiling and decodes the handoff there still reports
               `end_of_turn`, so compare the stop with the ceiling), frames heard, and the receiver's
               accounting (crawl-detector decodes, hits, refusals).

At the end it places each keyed ACK in the listener's span (its start in seconds from the span's start;
the shipped search covers the first `DackPhy.search_s`).

    python scripts/run_dack_trace.py results/dack_trace/s3 -20 3
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
BYTES = int(os.environ.get("BYTES", "1500"))


def main() -> int:
    out, snr, seed = Path(sys.argv[1]), float(sys.argv[2]), int(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    log = (out / "events.jsonl").open("w")

    def emit(**k):
        log.write(json.dumps(k, default=str) + "\n")
        log.flush()

    import arq.link as L
    import arq.protosim as P
    import arq.wallclock_sim as W
    import run_crawl_fidelity_e2e as e2e
    names: dict = {}
    t_open_of: dict = {}
    orig_tx, orig_det = L.DackPhy.transmit, L.DackPhy.detect
    orig_rs = W.WallClockStation.receive_streaming

    def tx(self, link, code, chips, route_rung):
        emit(ev="dack_tx", who=names.get(id(link)), code=int(code), chips=int(chips),
             route=int(route_rung), peer_snr=link._peer_snr)
        return orig_tx(self, link, code, chips, route_rung)

    def det(self, link, audio, fs):
        got = orig_det(self, link, audio, fs)
        who = names.get(id(link))
        emit(ev="det", who=who, t_open=t_open_of.get(who), dur_s=len(audio) / float(fs), got=got)
        return got

    def rs(self, channel, t_open, action, **k):
        names[id(self.link)] = self.name
        t_open_of[self.name] = float(t_open)
        res = orig_rs(self, channel, t_open, action, **k)
        _nxt, n_heard, stop_s, acct, reason = res
        emit(ev="window", who=self.name, t_open=round(float(t_open), 2),
             ceiling_s=round(float(getattr(action, "listen_s", 0.0) or 0.0), 1),
             stop_after_s=round(float(stop_s), 2), reason=str(reason), heard=int(n_heard),
             state=str(self.sess.state),
             acct={k: v for k, v in vars(acct).items() if isinstance(v, (int, float)) and v})
        return res

    L.DackPhy.transmit, L.DackPhy.detect = tx, det
    W.WallClockStation.receive_streaming = rs
    orig_payload = P._payload
    P._payload = lambda n: orig_payload(BYTES)       # one() hard-codes 60 B
    orig_build = W.build_stations

    def build(*a, **k):
        k["detected_ack"] = True
        return orig_build(*a, **k)
    W.build_stations = build
    row = e2e.one(("real", seed, snr, 6000.0, "full", "det"))
    (out / "row.json").write_text(json.dumps(row, indent=1, default=str))
    log.close()

    ev = [json.loads(x) for x in (out / "events.jsonl").read_text().splitlines()]
    dets = [e for e in ev if e["ev"] == "det"]
    print(f"bit_exact {row['bit_exact']} both_done {row['both_done']} key-downs {row['keydowns']} "
          f"virtual {row['virtual_s']} s")
    # A detected ACK keys at the anchor (rung 3) as a lone KEEPALIVE; a coded one rides a robust rung.
    for t, who, rung, types in row["tx"]:
        if rung != 3 or types != ["KEEPALIVE"]:
            continue
        on = t + L.DackPhy.LEAD_S
        listener = "initiator" if who == "r" else "responder"
        hit = [d for d in dets if d["who"] == listener and d["t_open"] is not None
               and d["t_open"] <= on <= d["t_open"] + d["dur_s"]]
        where = (f"+{on - hit[-1]['t_open']:.1f} s into a {hit[-1]['dur_s']:.1f} s span, "
                 f"{'heard' if hit[-1]['got'] is not None else 'missed'}") if hit else "in no searched span"
        print(f"  detected ACK keyed at {t:.1f} s: {where}")
    win = [e for e in ev if e["ev"] == "window" and e["who"] == "responder" and e["heard"]
           and "IDLE" not in e["state"] and "CONNECTING" not in e["state"]]
    early = sum(1 for e in win if e["stop_after_s"] < e["ceiling_s"] - 0.5)
    print(f"  responder in-session windows that heard a frame: {early} of {len(win)} stopped before the ceiling")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
