#!/usr/bin/env python3
"""F14 of the turn layer: one block decodes inside the turnaround (`prd_turn_layer_2026-11-09.md` §3.5 rule 2, §6 F14).

Rule 2 keys the reply at t0 + D + T with the frontier the receiver holds then, so the last block's decode (a train's)
or the whole frame's (an N = 1 turn) must finish inside T − j (j = 0.3 s keying jitter). Measured here: the CPU time
of one block's decode through the station receiver (`RungLink.receive_burst`, timing retry and DD retry as shipped),
`time.process_time` with BLAS threads pinned, on the 448 / 560 / 96 / 972-bit blocks at the floor and a dB below,
64 frames each, `ccir_moderate` with the 8 Hz dial offset. The Pi factor is ×4 (the WS-R record).

The falsifier, written before the run: it fires if the p90 decode, × 4, exceeds T − 0.3 s at every T the wire allows
(0.5 ... 2.55 s), i.e. exceeds 2.25 s; rule 2's N = 1 branch (§8 Q4) then applies. Run on a quiet machine: a ratio
measured under load is not the decode's.

    python scripts/run_turn_decode_cost_f14.py out.json [--frames 64]
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from functools import partial  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

#: (rung, block bits or None for today's): the turn layer's N = 1 blocks and a train's 972-bit block.
CELLS = ((4, 448), (5, 560), (6, None), (7, None), (8, None), (9, None), (14, None))
PI_FACTOR = 4.0
JITTER_S = 0.3
T_MAX_S = 2.55


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out")
    ap.add_argument("--frames", type=int, default=64)
    a = ap.parse_args()
    from arq.frame import Frame, FrameType
    from arq.phy import RungLink
    from arq.rate_control import DEFAULT_LADDER
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    rows, worst = [], 0.0
    for rung, k in CELLS:
        L = RungLink(rung) if k is None else RungLink(rung, message_len=k)
        fs = float(L.fs)
        for off in (0.0, -1.0):
            snr = float(DEFAULT_LADDER[rung].snr_floor_db) + off
            costs = []
            for seed in range(a.frames):
                rng = np.random.default_rng(seed)
                n_pay = max(0, (L.k - 104) // 8)
                f = Frame(FrameType.DATA, seq=0, session_id=1, payload=bytes(rng.integers(0, 256, n_pay, dtype=np.uint8)))
                bits = f.to_compact_bits(L.k) if L.k == 96 else f.to_bits(L.k)
                x = np.concatenate([np.zeros(int(fs)), L.transmit_burst([bits]), np.zeros(int(0.5 * fs))])
                ch = compose(make_profile("ccir_moderate", fs, snr4k_db=snr, seed=seed, single_shot=True),
                             partial(dial_offset_hz, fs=fs, offset_hz=8.0))
                y = np.asarray(ch(x), dtype=float)
                t0 = time.process_time()
                L.receive_burst(y, 1)
                costs.append(time.process_time() - t0)
            p90 = float(np.percentile(costs, 90))
            worst = max(worst, p90)
            rows.append({"rung": rung, "k": L.k, "off_db": off, "p50_s": float(np.median(costs)), "p90_s": p90,
                         "max_s": float(np.max(costs)), "pi_p90_s": PI_FACTOR * p90})
            print(f"rung {rung:>2} k {L.k:>4} floor{off:+.0f}: decode p50 {np.median(costs):.3f} s, p90 {p90:.3f} s, "
                  f"max {np.max(costs):.3f} s; Pi p90 {PI_FACTOR * p90:.2f} s", flush=True)
    fires = PI_FACTOR * worst > T_MAX_S - JITTER_S
    t_needed = PI_FACTOR * worst + JITTER_S
    print(f"\nworst p90 x {PI_FACTOR:g} = {PI_FACTOR * worst:.2f} s; rule 2 needs T >= {t_needed:.2f} s "
          f"({'F14 FIRES: no T <= 2.55 s fits' if fires else 'F14 holds'})")
    Path(a.out).write_text(json.dumps({"rows": rows, "pi_factor": PI_FACTOR, "fires": fires,
                                       "t_needed_s": t_needed}, indent=1))


if __name__ == "__main__":
    main()
