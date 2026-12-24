#!/usr/bin/env python3
"""Run the wall-clock two-station sim and print the timeline + verdict (WS0.1).

The instrument the 2026-08-29 adversarial review says the sim gate is missing: two complete
stations (the real :class:`~arq.turn.TurnSession` over the real :class:`~arq.link.AdaptiveLink`)
exchanging passband audio on one shared virtual clock, consuming ``action.listen_s`` exactly
as ``station_v0_03.live()`` does. Where ``scripts/run_station_sim.py`` hands bursts across
atemporally and passes 5/5 with a tight cadence, this consumes wall-clock and so **surfaces
review finding T1**: at the field configuration the initiator's ~2.8 s post-burst window is
shorter than the responder's reply latency (full ~4.9 s window + decode + PTT), so turns time
out into retransmits and the initiator keys into the late reply — collisions, and a
several-second re-key cadence. Delivery *limps through* on that degraded cadence (the RF
timeline is causally consistent, so a reply landing inside the window IS heard — the same
limp-along path the 2026-08-28 field contact took), so the signature is the degradation, not a
dead link.

This prints the full timeline (key-up / tx / key-down / listen-open / listen-close / decode,
each with a virtual timestamp, sorted by time) plus the session verdict. It is a diagnostic,
not a gate: the gate is ``arq/tests/test_wallclock_sim.py``, which asserts the T1 defect
signature (window < reply latency, timeout-retransmits, collisions, several-second cadence) and
is relaxed once WS2's streaming receive tightens the cadence.

Run::

    python scripts/run_wallclock_sim.py                          # field config, M4 CPU
    python scripts/run_wallclock_sim.py --snr 12 --bytes 20      # the 400 m operating point
    python scripts/run_wallclock_sim.py --cpu-factor 9 --pi      # Pi-class decode latency
    python scripts/run_wallclock_sim.py --bytes 1300 --max-burst 16   # a data-burst transfer
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Pin BLAS threads before importing numpy (CLAUDE.md: 2.4x on an identical workload).
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

from arq.wallclock_sim import (  # noqa: E402
    CpuModel,
    PttModel,
    RadioChannel,
    WallClockSim,
    build_stations,
)


def _print_timeline(events, limit: int | None) -> None:
    # Sort by virtual timestamp: the event queue appends in processing order, so a decode logged
    # at close+decode_s can land in the list before a later open — print in true time order.
    ordered = sorted(events, key=lambda ev: ev.t)
    shown = ordered if limit is None else ordered[:limit]
    for ev in shown:
        detail = {k: v for k, v in ev.detail.items()}
        print(f"  {ev.t:9.3f}  {ev.station:9s}  {ev.kind:14s}  {detail}")
    if limit is not None and len(events) > limit:
        print(f"  ... ({len(events) - limit} more events; use --full for all)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bytes", type=int, default=20,
                    help="one-way payload size (field default: a ~20 B short message)")
    ap.add_argument("--snr", type=float, default=12.0,
                    help="SNR@4k of the shared channel (400 m field point ~ +12 dB)")
    ap.add_argument("--cfo", type=float, default=8.0, help="SSB dial offset (Hz)")
    ap.add_argument("--doppler", type=float, default=None,
                    help="Doppler (Hz) reported to the peer; unknown keeps good rungs locked")
    ap.add_argument("--max-burst", type=int, default=16, help="frames per key-down cap")
    ap.add_argument("--cpu-factor", type=float, default=1.0,
                    help="decode-latency ratio: 1.0 = M4 Max, ~8-10 = Pi-4 (a RATIO, never a "
                         "wall-clock reading on this box; CLAUDE.md timing-is-a-ratio)")
    ap.add_argument("--pi", action="store_true",
                    help="shorthand for a Pi-class decode ratio (--cpu-factor 9)")
    ap.add_argument("--max-keydowns", type=int, default=40)
    ap.add_argument("--max-virtual-s", type=float, default=900.0)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--full", action="store_true", help="print every timeline event")
    ap.add_argument("--out", default=None, help="write the summary JSON here")
    ap.add_argument("--rungs", default=None,
                    help="comma-separated ladder subset to pin (e.g. '8' for the anchor, "
                         "'0,1' for a k-crossing); default = the full field ladder")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--streaming", dest="streaming", action="store_true", default=None,
                      help="WS2 reply-at-burst-end receive (the flip): window contains the reply, "
                           "T1 inverts. Default runs BOTH and prints both verdicts.")
    mode.add_argument("--legacy", dest="streaming", action="store_false",
                      help="legacy full-window receive: reproduces the T1 defect (the historical "
                           "record). Default runs BOTH and prints both verdicts.")
    args = ap.parse_args(argv)

    cpu_factor = 9.0 if args.pi else args.cpu_factor
    payload = (b"CQ DE FRACTOR V0.03 " * ((args.bytes // 20) + 1))[:args.bytes]
    rungs = [int(x) for x in args.rungs.split(",")] if args.rungs else None

    def run_one(streaming: bool):
        a, b = build_stations(payload, doppler=args.doppler, max_burst=args.max_burst,
                              rungs=rungs)
        ch = RadioChannel(a.fs, snr4k_db=args.snr, cfo_hz=args.cfo, seed=args.seed)
        sim = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=cpu_factor),
                           max_keydowns=args.max_keydowns, max_virtual_s=args.max_virtual_s,
                           streaming=streaming)
        return a, sim.run()

    def print_verdict(label: str, a, res, show_timeline: bool) -> None:
        s = res.summary()
        print(f"\n=== {label} ===")
        if show_timeline:
            print("-- timeline (virtual seconds) --")
            _print_timeline(res.timeline, None if args.full else 40)
        print("-- verdict --")
        print(f"  delivered            : {s['delivered']}/{s['wanted']} bytes  "
              f"(bit_exact={s['bit_exact']})")
        print(f"  both closed          : {s['both_done']}")
        print(f"  key-downs            : {s['keydowns']}")
        print(f"  RF collisions        : {s['collisions']}")
        print(f"  initiator timeouts   : {s['initiator_timeouts']}")
        if s["streaming"]:
            print(f"  reply contained?     : {s['observed_reply_contained']}   "
                  f"<-- WS2: True means the reply lands inside the sender's window (T1 inverted)")
        else:
            print(f"  initiator window     : {s['initiator_window_s']:.3f} s")
            print(f"  responder reply lat. : {s['responder_reply_latency_s']:.3f} s")
            print(f"  window >= reply?     : {s['window_can_contain_reply']}   "
                  f"<-- T1: False means the window structurally cannot hold the reply")
        print(f"  median cycle (same st): {s['median_cycle_s']:.3f} s   "
              f"(initiator re-key period; field log measured 8.4 s)")
        print(f"  payload share (cycle): {s['payload_airtime_share_cycle']:.3f}   "
              f"(VARA 0.85; WS2 A4 target >=0.70 at burst >=8, anchor)")
        print(f"  virtual duration     : {s['virtual_duration_s']:.3f} s")

    print(f"### wall-clock two-station sim: {len(payload)} B, SNR@4k {args.snr:+.1f} dB, "
          f"CFO {args.cfo} Hz, CPU x{cpu_factor:g} "
          f"({'Pi-class' if cpu_factor >= 5 else 'M4-class'})"
          f"{f', rungs={rungs}' if rungs else ''} ###")

    if args.streaming is None:
        # Default: run BOTH and print both verdicts (the flip, side by side).
        a_leg, res_leg = run_one(streaming=False)
        a_str, res_str = run_one(streaming=True)
        print_verdict("LEGACY full-window receive (the T1 defect, historical)",
                      a_leg, res_leg, show_timeline=False)
        print_verdict("STREAMING reply-at-burst-end (WS2 stage 2.5, the flip)",
                      a_str, res_str, show_timeline=args.full)
        print("\n-- the flip --")
        print(f"  legacy   window_can_contain_reply : {res_leg.window_can_contain_reply}   "
              f"(timeouts {res_leg.initiator_timeouts}, collisions {res_leg.collisions})")
        print(f"  streaming observed_reply_contained: {res_str.observed_reply_contained}   "
              f"(timeouts {res_str.initiator_timeouts}, collisions {res_str.collisions})")
        s = res_str.summary()
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(
                {"legacy": res_leg.summary(), "streaming": res_str.summary()}, indent=2))
            print(f"\n  summary -> {args.out}")
        # Exit 0 when the flip landed (streaming contains the reply); non-zero otherwise.
        return 0 if res_str.observed_reply_contained else 1

    # One mode explicitly requested.
    a, res = run_one(streaming=args.streaming)
    print_verdict("STREAMING reply-at-burst-end" if args.streaming
                  else "LEGACY full-window receive", a, res, show_timeline=True)
    s = res.summary()
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(s, indent=2))
        print(f"\n  summary -> {args.out}")
    if args.streaming:
        return 0 if s["observed_reply_contained"] else 1
    return 0 if s["window_can_contain_reply"] else 1


if __name__ == "__main__":
    sys.exit(main())
