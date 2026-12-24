#!/usr/bin/env python3
"""Idle blind gap sweep: where in a responder's idle cycle does an initiator's first CONNECT go unheard?

The quantitative input for the owner's option choice on the idle blind gap (classified 2026-09-14
night, ``docs/bench_results/ws2_on_air_2026-09-14.md``; options in ``prd_streaming_receive.md``).
An IDLE streaming responder listens in back-to-back windows. Each window that times out resolves
at its ceiling poll, then spends the resolution cost (localize + decode + post-decode,
``arq.wallclock_sim.CpuModel.resolution_s``) before the next capture opens. A CONNECT whose
energy begins after that ceiling poll (less the carrier tracker's energy latency) and early enough
that its preamble has passed before the next window opens is heard by neither window.

For each (SNR@4k, CPU class) this measures one noise-only idle cycle ``T`` from the receiver's own
ledger, then places the initiator's first CONNECT energy start at phases ``[0, T)`` in fine steps
(``initiator_start_s = phase - key_up_s - LEAD_SILENCE_S``, negative when the initiator must have
started first). Each point runs the full wall-clock two-station sim (the real ``TurnSession`` over
the real ``AdaptiveLink`` and ``StreamingReceiver``) to establishment, and records:

* ``first_heard``: the responder decoded the FIRST CONNECT (it answered with a CONNECT_ACK before
  the initiator keyed its second CONNECT);
* ``connects``: CONNECT key-downs the initiator made in total, so ``connects - 1`` extra attempts.
  This counts every cause of a retry, including a heard CONNECT whose late, ceiling-resolved reply
  the initiator's window missed; ``heard_but_retried`` separates that case out.

Operating point, all of it: ``build_stations(b"CQ DE FRACTOR TEST 20B", max_burst=16)`` (full
ladder, anchor rung 3), CFO 8 Hz, AWGN (no fade), seed 1, streaming receive with the receiver's
default detect budget, PTT 0.15 + 0.15 s, capture paced in 512-sample blocks at 48 kHz (the
IC-7300 grid the on-air replay reproduced; ``--block none`` for the ideal backend). Evidence class
``sim``. CPU class is a RATIO (CLAUDE.md): 1 = M4 anchor, 10 = Pi-class.

Run::

    python scripts/run_idle_gap_sweep.py                       # 0.05 s steps, SNR 10/17/25, cpu 1/10
    python scripts/run_idle_gap_sweep.py --step 0.1 --snr 17 --cpu 1 --workers 4

Results land in ``--out`` (default ``~/fractor-bench-data/2026-09-14_idlegap_sweep/``): one JSONL row
per point and ``summary.json`` with the per-(SNR, CPU) miss fraction and expected extra attempts.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Pin BLAS threads before numpy is imported anywhere (CLAUDE.md: every parallel sweep, 2.4x).
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

PAYLOAD = b"CQ DE FRACTOR TEST 20B"
CFO_HZ = 8.0


def idle_cycle(snr: float, cpu: float, block: int | None, seed: int) -> dict:
    """One noise-only idle window, measured on the receiver: ceiling poll, resolution cost, cycle."""
    from arq.turn import TurnAction
    from arq.wallclock_sim import (CpuModel, RadioChannel, build_stations,
                                   ceiling_poll_elapsed_s)
    a, b = build_stations(PAYLOAD)
    ch = RadioChannel(a.fs, snr4k_db=snr, cfo_hz=CFO_HZ, seed=seed)
    audio, _ = a.link.transmit(a.sess.start().frames)
    # A far-past emission only calibrates the band floor (RadioChannel sets its noise from the last
    # emission's power); it overlaps nothing the window reads.
    ch.emit("reference", -1000.0, audio)
    cpu_m = CpuModel(cpu_factor=cpu)
    listen = b.sess._recovery_listen()
    _nxt, _n, stop, acct, reason = b.receive_streaming(
        ch, 0.0, TurnAction(listen_s=listen),
        detect_cost_s=cpu_m.detect_per_slot_s * cpu_m.cpu_factor, block_samples=block)
    gap = cpu_m.resolution_s(acct.localize_passes, acct.decode_frames)
    return dict(listen_s=listen, ceiling_poll_s=ceiling_poll_elapsed_s(listen, fs=a.fs,
                                                                       block_samples=block),
                stop_s=stop, reason=reason, localize_passes=acct.localize_passes,
                decode_frames=acct.decode_frames, gap_s=gap, cycle_s=stop + gap)


def connect_stats(res) -> dict:
    """First-CONNECT outcome and CONNECT attempt count, read off the timeline."""
    ev = sorted(res.timeline, key=lambda e: e.t)
    ctx = [e.t for e in ev if e.station == "initiator" and e.kind == "tx"
           and e.detail.get("types") == ["CONNECT"]]
    acks = [e.t for e in ev if e.station == "responder" and e.kind == "decode"
            and "CONNECT_ACK" in (e.detail.get("next_frames") or [])]
    first_heard = bool(acks) and (len(ctx) < 2 or acks[0] < ctx[1])
    return dict(connects=len(ctx), first_heard=first_heard,
                heard_but_retried=bool(first_heard and len(ctx) > 1),
                established=bool(acks) and res.bit_exact, bit_exact=res.bit_exact,
                both_done=res.both_done, keydowns=res.keydowns)


def run_point(job: tuple) -> dict:
    snr, cpu, block, seed, phase_s = job
    from arq.phy import RungLink
    from arq.wallclock_sim import CpuModel, PttModel, RadioChannel, WallClockSim, build_stations
    ptt = PttModel()
    a, b = build_stations(PAYLOAD)
    ch = RadioChannel(a.fs, snr4k_db=snr, cfo_hz=CFO_HZ, seed=seed)
    start = phase_s - ptt.key_up_s - RungLink.LEAD_SILENCE_S
    sim = WallClockSim(a, b, ch, ptt=ptt, cpu=CpuModel(cpu_factor=cpu), streaming=True,
                       max_keydowns=16, initiator_start_s=start, capture_block_samples=block)
    res = sim.run()
    return dict(snr4k_db=snr, cpu_factor=cpu, block=block, seed=seed,
                rf_phase_s=round(phase_s, 4), initiator_start_s=round(start, 4),
                **connect_stats(res))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--snr", default="10,17,25", help="SNR@4k points (dB)")
    ap.add_argument("--cpu", default="1,10", help="cpu_factor classes (1 = M4, 10 = Pi-class)")
    ap.add_argument("--step", type=float, default=0.05, help="phase step (s)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--block", default="512", help="capture pacing block (samples) or 'none'")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default=os.path.expanduser(
        "~/fractor-bench-data/2026-09-14_idlegap_sweep"))
    args = ap.parse_args(argv)
    from multiprocessing import get_context

    snrs = [float(x) for x in args.snr.split(",")]
    cpus = [float(x) for x in args.cpu.split(",")]
    block = None if args.block == "none" else int(args.block)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    cycles = {}
    for snr in snrs:
        for cpu in cpus:
            cycles[(snr, cpu)] = idle_cycle(snr, cpu, block, args.seed)
            print(f"idle cycle snr {snr:+g} cpu {cpu:g}: {cycles[(snr, cpu)]}", flush=True)
    jobs = []
    for (snr, cpu), c in cycles.items():
        n = int(c["cycle_s"] / args.step)
        jobs += [(snr, cpu, block, args.seed, i * args.step) for i in range(n)]
    rows = []
    with get_context("spawn").Pool(args.workers, maxtasksperchild=1) as pool, \
            open(out / "points.jsonl", "w") as fh:
        for r in pool.imap_unordered(run_point, jobs):
            rows.append(r)
            fh.write(json.dumps(r) + "\n")
            fh.flush()
    summary = {"evidence": "sim",
               "point": (f"sim, build_stations({PAYLOAD!r}, max_burst=16), full ladder, cfo "
                         f"{CFO_HZ:g} Hz, AWGN, seed {args.seed}, streaming (default detect budget), "
                         f"PTT 0.15+0.15 s, capture block {block}, phase step {args.step:g} s"),
               "cells": []}
    for (snr, cpu), c in cycles.items():
        cell = sorted((r for r in rows if r["snr4k_db"] == snr and r["cpu_factor"] == cpu),
                      key=lambda r: r["rf_phase_s"])
        n = len(cell)
        missed = [r["rf_phase_s"] for r in cell if not r["first_heard"]]
        summary["cells"].append(dict(
            snr4k_db=snr, cpu_factor=cpu, idle_cycle=c, points=n,
            first_connect_miss_fraction=round(len(missed) / n, 4) if n else None,
            missed_phases_s=missed,
            heard_but_retried_fraction=round(sum(r["heard_but_retried"] for r in cell) / n, 4),
            expected_extra_connects=round(sum(r["connects"] - 1 for r in cell) / n, 4),
            max_connects=max(r["connects"] for r in cell),
            not_established=sum(not r["established"] for r in cell)))
        s = summary["cells"][-1]
        print(f"snr {snr:+g} cpu {cpu:g}: cycle {c['cycle_s']:.3f} s (gap {c['gap_s']:.3f}), "
              f"first-CONNECT miss {s['first_connect_miss_fraction']}, heard-but-retried "
              f"{s['heard_but_retried_fraction']}, extra CONNECTs {s['expected_extra_connects']}, "
              f"max {s['max_connects']}, not established {s['not_established']}/{n}", flush=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(f"-> {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
