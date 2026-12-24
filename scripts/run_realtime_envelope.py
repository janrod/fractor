#!/usr/bin/env python3
"""The real-time envelope: CPU seconds per second of airtime, per rung, on named hardware.

Alpha blocker 3 (`docs/reference/alpha_v0.1_spec.md`): "measure the receiver on named desktop
hardware and publish 'X× real time at rung N'". For every rung a session can select
(`arq.phy.session_rungs()`), this transmits a burst (8 frames on a coherent rung, the rung's one
frame on a robust rung), passes it through the calibrated passband channel at the rung's declared
floor + 3 dB (where rate control actually holds it), and times one `RungLink.receive_burst` with
`time.process_time`, BLAS pinned to one thread. It reports the real-time factor
RTF = receive CPU / burst airtime (airtime = `audio.size / fs`, never `frame_airtime_s`) — below 1
keeps up, and 1/RTF is "X× real time".

What it is not: the station's whole receive. The streaming receiver runs a pass plan (the
commanded rung, the previous command, the anchor, robust candidates), so a window can cost several
single-rung passes when the first fails; on a decoding window the bench logs one pass. Evidence
class `passband-sim`; the ratio is quoted with its platform, never as a Pi budget.

Usage::

    python scripts/run_realtime_envelope.py --seeds 3 --reps 3
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from arq.phy import RungLink, session_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from radio.tnc import make_hf_channel  # noqa: E402

COHERENT_BURST = 8


def _cpu_name() -> str:
    try:
        return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return platform.processor() or platform.machine()


def measure(rung: int, seeds: int, reps: int, t2: bool = True) -> dict:
    rl = RungLink(rung, frac_spaced=t2)
    n = COHERENT_BURST if not rl.is_robust else 1
    rng = np.random.default_rng(_v4(rung))
    frames = [rng.integers(0, 2, rl.k) for _ in range(n)]
    audio = rl.transmit_burst(frames)
    airtime = audio.size / rl.fs
    snr = float(DEFAULT_LADDER[rung].snr_floor_db) + 3.0
    costs, decoded, slots = [], 0, 0
    for seed in range(seeds):
        rx = make_hf_channel(rl.fs, cfo_hz=8.0, snr4k_db=snr, seed=seed)(audio)
        for rep in range(reps):
            t0 = time.process_time()
            res, _ = rl.receive_burst(rx, n)
            costs.append(time.process_time() - t0)
            if rep == 0:
                slots += n
                decoded += sum(1 for r, f in zip(res, frames)
                               if r.bits is not None and np.array_equal(r.bits, f))
    med = median(costs)
    return {"rung": rung, "name": DEFAULT_LADDER[rung].name, "frames": n, "snr4k_db": snr,
            "airtime_s": round(airtime, 3), "cpu_s_min": round(min(costs), 4),
            "cpu_s_median": round(med, 4), "cpu_s_max": round(max(costs), 4),
            "rtf_median": round(med / airtime, 4), "x_real_time": round(airtime / med, 1),
            "decoded": f"{decoded}/{slots}"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--out", default="results/realtime_envelope.json")
    ap.add_argument("--no-t2", dest="t2", action="store_false",
                    help="measure the ladder's symbol-spaced receiver instead of the station's "
                         "default T/2 fractionally-spaced one")
    args = ap.parse_args(argv)
    cpu = _cpu_name()
    print(f"platform: {cpu}, {platform.system()} {platform.release()}, python "
          f"{platform.python_version()}, numpy {np.__version__}, BLAS threads pinned to 1, "
          f"receiver {'T/2 (the station default)' if args.t2 else 'symbol-spaced'}")
    rows = []
    print(f"{'rung':>4} {'frames':>6} {'SNR@4k':>7} {'airtime s':>9} {'CPU s (min/med/max)':>22} "
          f"{'RTF':>7} {'x real time':>11} {'decoded':>8}")
    for r in session_rungs():
        row = measure(r, args.seeds, args.reps, args.t2)
        rows.append(row)
        print(f"{r:>4} {row['frames']:>6} {row['snr4k_db']:>+7.1f} {row['airtime_s']:>9.2f} "
              f"{row['cpu_s_min']:>6.3f}/{row['cpu_s_median']:.3f}/{row['cpu_s_max']:.3f}"
              f"{row['rtf_median']:>9.3f} {row['x_real_time']:>11.1f} {row['decoded']:>8}", flush=True)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"platform": cpu, "t2": args.t2, "seeds": args.seeds, "reps": args.reps,
                               "rows": rows}, indent=2))
    print(f"-> {out}")
    return 0


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    sys.exit(main())
