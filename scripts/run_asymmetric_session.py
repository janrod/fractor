#!/usr/bin/env python3
"""A full session over an ASYMMETRIC path: does control reach the end that hears less? (instrument)

Every session the sims had run used one SNR for both directions. Real paths are not symmetric,
and neither is the bench: on `RF-bench` 2026-10-07 (`bench_b1b_rerun_2026-10-07.md`) the responder
heard DATA at -1.4...-2.7 dB@4k while the initiator heard the responder at -3.8...-5.1, and 9 of the
responder's 24 in-session acknowledgements went out on coherent rung 3, none of which the initiator
decoded. 1 kB was not delivered in 1800 s.

The channel's per-emitter drive offset (`RadioChannel.step_drive`, the bench's own knob: one rig's
drive turned down against one band floor) makes the reverse path ``--reverse-db`` weaker than the
forward ``--snr``. Same deployable as `run_crawl_fidelity_e2e.py --ladder full`: the default ladder,
robust control advertised, robust establishment latched after the coherent CONNECT retries, the real
`StreamingReceiver` at both ends (`WallClockSim(streaming=True)`). Recorded per seed: completion,
bit-exactness, delivered bytes, virtual time, and every responder control key-down's rung.

Evidence class ``passband-sim``. BLAS pinned. Usage::

    python scripts/run_asymmetric_session.py --snr 1 --reverse-db -3 --seeds 1,2,3,4 --jobs 4
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse  # noqa: E402
import collections  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

#: Control frame types: a key-down carrying only these is an acknowledgement / keepalive turn.
CONTROL = {"KEEPALIVE", "ACK", "NAK", "IDLE", "CONNECT_ACK", "DISCONNECT", "DISCONNECT_ACK"}


def one(job):
    seed, snr, reverse_db, payload_n, max_virtual_s, dack, rule = job
    if rule == "agreed":
        # The listener rule before 2026-10-07: arm and accept a detected ACK only once the peer's
        # capability byte was heard -- the paired A/B arm for `TurnSession.detected_ack_listen`.
        from arq import turn as _turn
        _turn.TurnSession.detected_ack_listen = property(lambda self: self.detected_ack_agreed)
    from arq.protosim import _payload
    from arq.wallclock_sim import CpuModel, RadioChannel, WallClockSim, build_stations
    a, b = build_stations(_payload(payload_n), robust_control=True, detected_ack=dack)   # the call is robust (4b)
    ch = RadioChannel(a.fs, snr4k_db=snr, cfo_hz=0.0, seed=seed)
    if reverse_db:
        ch.step_drive(b.name, 0.0, float(reverse_db))
    sim = WallClockSim(a, b, ch, streaming=True, robust=False, cpu=CpuModel(), max_keydowns=200,
                       max_virtual_s=max_virtual_s)
    t0 = time.process_time()
    err = None
    try:
        res = sim.run()
        done, exact = bool(res.both_done), bool(res.bit_exact)
    except Exception as e:  # recorded, not hidden
        err = f"{type(e).__name__}: {str(e)[:200]}"
        done = exact = False
    tx = [ev for ev in sim.timeline if ev.kind == "tx"]
    ctl = [(round(ev.t, 1), ev.detail.get("rung")) for ev in tx
           if ev.station == b.name and set(ev.detail.get("types") or []) <= CONTROL]
    return {"seed": seed, "snr": snr, "reverse_db": reverse_db, "payload": payload_n,
            "detected_ack": dack, "rule": rule,
            "dack_sent": int(getattr(b.sess, "detected_acks_sent", 0)),
            "dack_accepted": int(getattr(a.sess, "detected_acks_accepted", 0)),
            "a_peer_caps_known": bool(getattr(a.sess, "_peer_caps_known", False)),
            "both_done": done, "bit_exact": exact, "error": err,
            "delivered": len(b.sess.received_data()),
            "virtual_s": round(max([ev.t for ev in sim.timeline] + [0.0]), 1),
            "cpu_s": round(time.process_time() - t0, 1),
            "a_tx_rungs": [ev.detail.get("rung") for ev in tx if ev.station == a.name],
            "b_control": ctl,
            "b_control_rungs": dict(collections.Counter(r for _t, r in ctl))}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--snr", type=float, default=1.0, help="forward path, SNR@4k dB")
    ap.add_argument("--reverse-db", type=float, default=-3.0,
                    help="the responder's signal at the initiator, dB relative to forward")
    ap.add_argument("--seeds", default="1,2,3,4")
    ap.add_argument("--payload", type=int, default=300)
    ap.add_argument("--max-virtual-s", type=float, default=3600.0)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--detected-ack", action=argparse.BooleanOptionalAction, default=True,
                    help="the deployable's default (station `--detected-ack`, on since 2026-09-30); "
                         "`build_stations` alone defaults it off")
    ap.add_argument("--rules", default="listen",
                    help="`listen` (shipped) and/or `agreed` (the listener rule before 2026-10-07)")
    ap.add_argument("--out", default="results/asymmetric_session.jsonl")
    args = ap.parse_args(argv)
    jobs = [(int(s), args.snr, args.reverse_db, args.payload, args.max_virtual_s,
             args.detected_ack, rule)
            for rule in args.rules.split(",") for s in args.seeds.split(",")]
    import multiprocessing as mp
    with mp.get_context("spawn").Pool(args.jobs, maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "a") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    print(f"passband-sim: forward {args.snr:+.1f} dB@4k, reverse {args.snr + args.reverse_db:+.1f}, "
          f"{args.payload} B")
    for r in rows:
        print(f"{r['rule']:<7}seed {r['seed']} done {r['both_done']!s:<5} exact {r['bit_exact']!s:<5} delivered "
              f"{r['delivered']:>4} B virtual {r['virtual_s']:>7.1f} s  responder control rungs "
              f"{r['b_control_rungs']} dack sent/accepted {r['dack_sent']}/{r['dack_accepted']} "
              f"initiator heard caps {r['a_peer_caps_known']}  {r['error'] or ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
