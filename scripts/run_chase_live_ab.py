#!/usr/bin/env python3
"""A6 Step 0: does Chase combining already pay inside a LIVE session on today's stack?

`docs/reference/prd_a6_ack_state_out_of_data_2026-10-06.md`. A6 (acknowledgement state out of
the data codeword, frame v5) is a wire change justified by Chase. D4 measured the EFFECT of
bit-identical repeats at the frame level (5880 B vs 560 B at -5 dB@4k) and found that live
sessions already produce bit-identical repeats in the total-loss regime, the one Chase is for;
H3b found that combining in the partial-loss regime adds no bytes. What has never been measured
is the thing the decision turns on: in a whole session on today's stack, does Chase on beat
Chase off? This runs exactly that, paired.

Two complete stations (the real `TurnSession` over the real `AdaptiveLink`) on the wall-clock
simulator's virtual clock and passband channel, `streaming` receive, rung pinned (default 8) so
rate control cannot confound the arms. Arms differ only in `chase=`; same seed, same payload,
same channel draws. Evidence class `passband-sim`.

Usage::

    python scripts/run_chase_live_ab.py --snr -6 -5 -4 --seeds 12 --jobs 4
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import json
import multiprocessing as mp
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _one(task: dict) -> dict:
    import numpy as np
    from arq.wallclock_sim import (CpuModel, PttModel, RadioChannel, WallClockSim,
                                   build_stations)
    rng = np.random.default_rng(1000 + task["seed"])
    payload = bytes(rng.integers(32, 127, task["bytes"], dtype=np.uint8))   # incompressible-ish ASCII
    a, b = build_stations(payload, max_burst=task["max_burst"], rungs=[task["rung"]],
                          chase=task["chase"], adaptive=False)
    fade = None
    if task.get("fade"):
        from channel_sim import get_profile
        fade = get_profile(task["fade"])
    ch = RadioChannel(a.fs, snr4k_db=task["snr"], cfo_hz=8.0, seed=task["seed"], fade_profile=fade)
    sim = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=1.0),
                       max_keydowns=task["max_keydowns"], max_virtual_s=task["max_virtual_s"],
                       streaming=True)
    res = sim.run()
    s = res.summary()
    combines = sum(int(getattr(st.link, "combines", 0)) for st in (a, b))
    # Delivery is all-or-nothing since the integrity gate (received_data() is b"" until the
    # message verifies), which hides partial progress; count chunks committed in order instead.
    chunks = len(getattr(b.sess, "_rx_buf", []))
    return {**task, "delivered": int(s["delivered"]), "wanted": int(s["wanted"]),
            "bit_exact": bool(s["bit_exact"]), "both_done": bool(s["both_done"]),
            "keydowns": int(s["keydowns"]), "virtual_s": float(s["virtual_duration_s"]),
            "combines": combines, "chunks": chunks}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--snr", nargs="+", type=float, default=[-6.0, -5.0, -4.0])
    ap.add_argument("--seeds", type=int, default=12)
    ap.add_argument("--rung", type=int, default=3)
    ap.add_argument("--bytes", type=int, default=400)
    ap.add_argument("--max-burst", type=int, default=4)
    ap.add_argument("--max-keydowns", type=int, default=80)
    ap.add_argument("--max-virtual-s", type=float, default=1800.0)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--fade", default=None, help="channel_sim profile name, e.g. ccir_moderate; default AWGN")
    ap.add_argument("--out", default="results/chase_live_ab.jsonl")
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            r = json.loads(line)
            done.add((r["snr"], r["seed"], r["chase"]))
    tasks = [dict(snr=s, seed=k, chase=c, rung=args.rung, bytes=args.bytes,
                  max_burst=args.max_burst, max_keydowns=args.max_keydowns,
                  max_virtual_s=args.max_virtual_s, fade=args.fade)
             for s in args.snr for k in range(args.seeds) for c in (True, False)
             if (s, k, c) not in done]
    print(f"{len(tasks)} sessions to run ({len(done)} already in {out}); jobs={args.jobs}", flush=True)
    with mp.Pool(args.jobs, maxtasksperchild=1) as pool, open(out, "a") as fh:
        for r in pool.imap_unordered(_one, tasks):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"  snr {r['snr']:+.1f} seed {r['seed']:2d} chase={str(r['chase']):5s} "
                  f"delivered {r['delivered']:4d}/{r['wanted']} done={r['both_done']} "
                  f"kd {r['keydowns']:3d} combines {r['combines']} chunks {r.get('chunks')}", flush=True)

    rows = [json.loads(l) for l in out.read_text().splitlines()]
    print("\n SNR   chase   delivered B (sum)   complete   combines | paired: on>off  off>on")
    for s in sorted({r["snr"] for r in rows}):
        by = {(r["seed"], r["chase"]): r for r in rows if r["snr"] == s}
        seeds = sorted({k for k, _ in by})
        for c in (True, False):
            rs = [by[(k, c)] for k in seeds if (k, c) in by]
            print(f" {s:+5.1f}  {str(c):5s}  {sum(r['delivered'] for r in rs):10d}       "
                  f"{sum(r['both_done'] for r in rs):3d}/{len(rs):<3d}  {sum(r['combines'] for r in rs):6d}", end="")
            if c:
                pairs = [(by[(k, True)], by[(k, False)]) for k in seeds
                         if (k, True) in by and (k, False) in by]
                on = sum(p[0]["delivered"] > p[1]["delivered"] for p in pairs)
                off = sum(p[0]["delivered"] < p[1]["delivered"] for p in pairs)
                print(f"   | {on:3d}     {off:3d}")
            else:
                print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
