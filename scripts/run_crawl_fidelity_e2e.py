#!/usr/bin/env python3
"""End-to-end check of the tracker window model against the REAL streaming receiver (instrument).

``WallClockSim(streaming=True, robust=False)`` drives both stations through the real
``StreamingReceiver`` lock-step with the event queue (``_close_and_decode_streaming``), over real
audio -- the deployable's receive, carrier tracker, ceiling, whole-buffer crawl decode and all.
``robust=True`` is the scheduler protosim uses: ``rx_window_model="ideal"`` (every published
number) or ``"tracker"`` (``arq.rx_window_model``). Same stations, same channel seed, three
receivers; if the tracker model is faithful its session should look like the real receiver's,
and the ideal one should not.

Scenario: the robust-only wallclock test (``test_robust_only_session_is_byte_identical_after_
the_fs_change``): ladder [16,17,18], robust control engaged at both ends, 4 kHz capture,
"CQ DEEP FRACTOR", SNR@4k given (default -17). Evidence class: ``passband-sim`` (real audio,
``RadioChannel``); protosim-free.

    python scripts/run_crawl_fidelity_e2e.py --seeds 3,1,2,4 --jobs 3
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

ARMS = ("ideal", "tracker", "real")


def one(job):
    arm, seed, snr, max_virtual_s, ladder, rx_arm = job
    import arq.streaming_rx as srx
    from arq.wallclock_sim import CpuModel, RadioChannel, WallClockSim, build_stations
    if rx_arm in ("det", "nodet", "idledet"):
        # The real receiver with / without the crawl burst detector (owner gate 12): the sim
        # builds `StreamingReceiver` from the module name, so each arm binds the setting
        # EXPLICITLY -- the default flipped to off on 2026-10-05, and an arm that leaned on the
        # default would silently become the other arm.
        orig_init = srx.StreamingReceiver.__init__
        on = {"det": True, "nodet": False, "idledet": "idle"}[rx_arm]

        def init_arm(self, *a, **kw):
            kw.setdefault("crawl_detector", on)
            orig_init(self, *a, **kw)
        srx.StreamingReceiver.__init__ = init_arm
    if ladder == "robust-only":
        a, b = build_stations(b"CQ DEEP FRACTOR", rungs=[4, 5, 6], robust_control=True,
                              max_burst=1)
        a.link.engage_robust_establishment()
        b.link.engage_robust_establishment()
    else:
        # The deployable's own ladder (anchor rung 3, 48 kHz card), robust control advertised: the call is robust
        # from its first CONNECT (4b), so nothing here latches it.
        from arq.protosim import _payload
        a, b = build_stations(_payload(60), robust_control=True)
    ch = RadioChannel(a.fs, snr4k_db=snr, cfo_hz=0.0, seed=seed)
    kw = dict(cpu=CpuModel(), max_keydowns=80, max_virtual_s=max_virtual_s)
    if arm == "real":
        sim = WallClockSim(a, b, ch, streaming=True, robust=False, **kw)
    else:
        sim = WallClockSim(a, b, ch, robust=True, rx_window_model=arm, rx_window_seed=seed, **kw)
    t0 = time.process_time()
    err = None
    try:
        res = sim.run()
        out = {"bit_exact": bool(res.bit_exact), "both_done": bool(res.both_done),
               "keydowns": int(a.keydowns + b.keydowns)}
    except Exception as e:  # recorded, not hidden
        err = f"{type(e).__name__}: {str(e)[:200]}"
        out = {"bit_exact": False, "both_done": False, "keydowns": int(a.keydowns + b.keydowns)}
    tx = [ev for ev in sim.timeline if ev.kind == "tx"]
    closes = [ev for ev in sim.timeline if ev.kind in ("listen-close", "stream-stop", "decode")]
    delivered = b.sess.received_data()
    t_last = max([ev.t for ev in sim.timeline] + [0.0])
    # reply latency: from each tx end to the next tx start by the other station
    lat = []
    for i, ev in enumerate(tx[:-1]):
        nxt = tx[i + 1]
        if nxt.station != ev.station:
            lat.append(round(nxt.t - float(ev.detail.get("t_end", ev.t)), 2))
    # Establishment: the first initiator key-down after a CONNECT_ACK that is not another CONNECT
    # (the session left CONNECTING), and when that CONNECT_ACK was keyed.
    established_at = ack_at = None
    for i, ev in enumerate(tx):
        types = ev.detail.get("types") or []
        if ev.station == b.name and "CONNECT_ACK" in types:
            ack_at = round(ev.t, 1)
            for nxt in tx[i + 1:]:
                if nxt.station == a.name:
                    if "CONNECT" not in (nxt.detail.get("types") or []):
                        established_at = round(nxt.t, 1)
                    break
            if established_at is not None:
                break
    return {"arm": arm, "rx_arm": rx_arm, "seed": seed, "snr": snr, "ladder": ladder, **out,
            "error": err, "connect_ack_at_s": ack_at, "established_at_s": established_at,
            "delivered": delivered.decode(errors="replace"),
            "virtual_s": round(t_last, 1), "cpu_s": round(time.process_time() - t0, 1),
            "tx": [(round(ev.t, 1), ev.station[:1], ev.detail.get("rung"),
                    ev.detail.get("types")) for ev in tx],
            "reply_latency_s": lat,
            "rx_window": (dict(sim._tracker.counts) if getattr(sim, "_tracker", None) else None),
            "n_close_events": len(closes)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", default="3,1,2,4")
    ap.add_argument("--snr", type=float, default=-17.0)
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--max-virtual-s", type=float, default=14000.0)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--ladder", choices=("robust-only", "full"), default="robust-only")
    ap.add_argument("--rx-arms", default="det",
                    help="for the `real` arm: `det` (crawl burst detector on every window), `nodet` "
                         "(off, owner gate 12's A/B) and/or `idledet` (idle windows only), "
                         "comma-separated")
    ap.add_argument("--out", default="results/crawl_fidelity_e2e.json")
    args = ap.parse_args(argv)
    jobs = [(arm, int(s), args.snr, args.max_virtual_s, args.ladder, rx_arm)
            for s in args.seeds.split(",") for arm in args.arms.split(",")
            for rx_arm in (args.rx_arms.split(",") if arm == "real" else ["det"])]
    if args.jobs > 1:
        import multiprocessing as mp
        with mp.get_context("spawn").Pool(args.jobs, maxtasksperchild=1) as pool:
            rows = pool.map(one, jobs, chunksize=1)
    else:
        rows = [one(j) for j in jobs]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(rows, indent=1))
    print(f"passband-sim: {args.ladder} ladder session at {args.snr:+.1f} dB@4k")
    for r in rows:
        lat = r["reply_latency_s"]
        med = sorted(lat)[len(lat) // 2] if lat else float("nan")
        print(f"seed {r['seed']} {r['arm']:<8}{r['rx_arm']:<6} bit_exact {r['bit_exact']!s:<5} done "
              f"{r['both_done']!s:<5} keydowns {r['keydowns']:>3} virtual {r['virtual_s']:>8.1f} s "
              f"median reply latency {med:>6.2f} s  ack {r['connect_ack_at_s']} established "
              f"{r['established_at_s']}  {r['error'] or ''} {r['rx_window'] or ''}")
    print(f"rows -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
