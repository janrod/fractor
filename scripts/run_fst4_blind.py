#!/usr/bin/env python3
"""FST4-shaped robust rung research, Step 0: does the arm keep its advantage under BLIND acquisition?
(`docs/reference/prd_fst4_robust_rung_2026-10-12.md`; `sim`.)

WSJT-X modes take timing from a shared clock (+-1 s) and spend sync only on refinement
(`prior_art_phy.md` §11); Fractor acquires blind in a listen window. The FST4-grade arm
(`run_fst4_arm_grade.py`) searched ~1.5 s around the frame. Here the frame sits at a uniformly random
offset in a window of about twice its key-down (plus the usual 0.5 s tail), the receiver searches all
of it, and noise-only windows of the same length count false decodes (every candidate is validated
by 23 check bits, as FST4's CRC does).

Falsifier, written 2026-10-12 before the run: blind acquisition must cost the arm <= 1.0 dB at
FER <= 0.10 on `moderate` against the narrow-window arm (FST4-60 -24.38 dB@4k,
`fst4_arm_grade_2026-10-12.md`), with 0 false decodes in the noise-only windows; otherwise the arm's
advantage is the shared epoch, not the waveform.

    JOBS=11 python scripts/run_fst4_blind.py out.json
"""
import os
import sys
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json
from multiprocessing import Pool

import numpy as np

_R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [_R, os.path.join(_R, "scripts")]
import run_fst4_arm as F  # noqa: E402
import run_fst4_arm_grade as G  # noqa: E402

NARROW_DB4K = {"fst4-60": -24.38}


def trial(job):
    kind, arm, snr, seed = job
    from channel_sim.awgn import add_snr4k_noise, tx_power
    from run_per_rung_preamble import _channel
    T = F.ARMS[arm]; kd = F.keydown_s(T); c = F.code()
    rng = np.random.default_rng(31000 + seed)
    lead = rng.uniform(0.5, kd)                                  # the frame anywhere in ~2x its key-down
    msg = G.make_message(seed)
    x = F.modulate(F.tones_for(c.encode(msg)), T)
    if kind == "noise":
        x = np.zeros_like(x)
        p = tx_power(F.modulate(F.tones_for(c.encode(msg)), T))
    else:
        p = tx_power(x)
    win = np.concatenate([np.zeros(int(lead * F.FS)), x, np.zeros(int((kd - lead + 0.5) * F.FS))])
    if kind == "noise":
        y, _ = add_snr4k_noise(win, p, float(snr), F.FS, rng=np.random.default_rng(500 + seed))
    else:
        y = _channel(float(snr), 100 + seed, F.FS)(win)
    got = G.receive(np.asarray(y, float), T, 1.0)
    if kind == "noise":
        return kind, arm, float(snr), int(seed), int(got is not None)        # a false decode
    return kind, arm, float(snr), int(seed), int(got is not None and np.array_equal(got, msg))


def main():
    arm = "fst4-60"
    snrs = (-25.0, -24.0, -23.0, -22.0, -21.0, -20.0)
    jobs = [("sig", arm, s, sd) for s in snrs for sd in range(32)]
    jobs += [("noise", arm, -20.0, sd) for sd in range(64)]
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=4) as pool:
        rows = pool.map(trial, jobs, chunksize=1)
    json.dump(rows, open(sys.argv[1], "w"))
    fer = [(s, 1 - np.mean([r[4] for r in rows if r[0] == "sig" and r[2] == s])) for s in snrs]
    x10 = F.crossing(fer, 0.10)
    fa = sum(r[4] for r in rows if r[0] == "noise")
    print(" ".join(f"{s:+.0f}:{f:.2f}" for s, f in fer))
    print(f"blind FER<=0.10 from {x10} dB@4k (narrow {NARROW_DB4K[arm]}): cost "
          f"{None if x10 is None else round(x10 - NARROW_DB4K[arm], 2)} dB; false decodes {fa}/64")


if __name__ == "__main__":
    main()
