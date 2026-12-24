"""Falsifier for crawl-rung selection on the FER surface: robust-only wall-clock sessions, per cell.

Owner gate 2026-09-17 (crawl-rung selection option (b), `docs/bench_results/ws2_on_air_2026-09-14.md`):
robust-session goodput must not fall below the tree without the in-burst N0 estimator on static or
fading channels at any measured SNR, and no session may lose delivery. This runs the
`test_robust_only_session_is_byte_identical_after_the_fs_change` scenario family (rungs 4/5/6,
robust control engaged at both ends, `b"CQ DEEP FRACTOR"`, one frame per key-down, CFO 0,
`CpuModel()`, `robust=True`) over a grid of SNR x channel x seed, on the code tree named by
``--tree`` (so paired arms run the same harness on different code). The key-down and virtual-time
caps are raised above the test's (50 / 14000 s) so a slow arm is measured, not truncated.

Goodput = delivered bits (8 x payload bytes, only when bit-exact) / virtual session time.
Channels: ``static`` (no fading) and ``moderate`` (`channel_sim.profiles.get_profile("moderate")`,
CCIR 1 ms / 0.5 Hz, the coherent FER surface's `moderate`). Evidence class: sim.

Usage: run_crawl_selection_falsifier.py --tree DIR --out FILE.json [--snrs ...] [--channels ...]
       [--seeds ...] [--procs N]
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse
import json
import sys
from multiprocessing import get_context

PAYLOAD = b"CQ DEEP FRACTOR"
MAX_KEYDOWNS = 120
MAX_VIRTUAL_S = 40000.0


def job(task):
    tree, channel, snr, seed = task
    sys.path.insert(0, tree)
    import arq.link
    assert arq.link.__file__.startswith(tree), arq.link.__file__
    from arq.wallclock_sim import CpuModel, RadioChannel, WallClockSim, build_stations
    fade = None
    if channel != "static":
        from channel_sim import get_profile
        fade = get_profile(channel)
    a, b = build_stations(PAYLOAD, rungs=[4, 5, 6], robust_control=True, max_burst=1)
    a.link.engage_robust_establishment()
    b.link.engage_robust_establishment()
    ch = RadioChannel(a.fs, snr4k_db=float(snr), cfo_hz=0.0, seed=int(seed), fade_profile=fade)
    res = WallClockSim(a, b, ch, cpu=CpuModel(), max_keydowns=MAX_KEYDOWNS, robust=True,
                       max_virtual_s=MAX_VIRTUAL_S).run()
    keyups = [ev for ev in res.timeline if ev.kind == "key-up"]
    data_rungs = [ev.detail.get("rung") for ev in res.timeline
                  if ev.kind == "tx" and "DATA" in (ev.detail.get("types") or [])]
    bits = 8 * len(PAYLOAD) if res.bit_exact else 0
    return dict(channel=channel, snr=float(snr), seed=int(seed), bit_exact=bool(res.bit_exact),
                both_done=bool(res.both_done), keydowns=int(res.keydowns),
                virtual_s=float(res.virtual_duration_s),
                goodput_bps=bits / float(res.virtual_duration_s) if res.virtual_duration_s else 0.0,
                keyup_rungs=[ev.detail.get("rung") for ev in keyups], data_rungs=data_rungs)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tree", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--snrs", nargs="+", type=float,
                    default=[-20.0, -19.0, -18.0, -17.0, -16.0, -15.0, -13.0, -11.0])
    ap.add_argument("--channels", nargs="+", default=["static", "moderate"])
    ap.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3, 4])
    ap.add_argument("--procs", type=int, default=4)
    a = ap.parse_args(argv)
    tree = os.path.abspath(a.tree)
    tasks = [(tree, c, s, seed) for c in a.channels for s in a.snrs for seed in a.seeds]
    out = []
    with get_context("spawn").Pool(a.procs, maxtasksperchild=1) as pool:
        for r in pool.imap_unordered(job, tasks):
            out.append(r)
            print(json.dumps({k: v for k, v in r.items() if k not in ("keyup_rungs",)}),
                  flush=True)
            with open(a.out, "w") as fh:
                json.dump({"tree": tree, "rows": out}, fh)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
