#!/usr/bin/env python3
"""N4 lever (b) Step 1 (top goal 1, 2026-10-10): does a longer codeword buy its dB through the chain?

Step 0 (`docs/bench_results/g1_long_codeword_2026-10-07.md`, genie-timed baseband) measured a 4x
codeword +1.40 dB on rung v4-4 and +1.46 on rung 0 on `moderate`, and nothing on `good` (+0.16 /
-0.69): a 1-2 s codeword is still one fade at 0.1 Hz. Step 1 asks the same through the station
chain (own acquisition, the station's T/2 receiver with today's defaults), adds an 8x codeword for
the diversity-span curve, and adds the 64-QAM r5/6 top-rung candidate, whose 0.14-0.20 FER floor on
`good` looks like the same fade outage (`qam_top_2026-10-10.md`).

Arms: rung v4-4 (QPSK r1/2), rung 0 (16-QAM r3/4) and 64-QAM r5/6 on rung 0's frame, each with the
shipped code and with the same-construction QC-LDPC at 4x (n = 7776, z = 324) and 8x (n = 15552,
z = 648). Codes come from `run_g1_long_codeword.py --build-codes`'s cache; the code rate string
``"<rate>@<arm>"`` selects one, injected into `modem.turbo_qam`'s code cache in-process (never on
the wire). Pilots, modulation, turbo passes and decoder budget are unchanged.

Falsifiers (PRD `prd_g1_path_2026-10-07.md` §4(b) / §6, written 2026-10-07):
* if no span gains >= 1.0 dB on `good`, rungs 0-1 cannot reach 30% by diversity;
* if the chain gain is < half the baseband gain (moderate: rung v4-4 +1.40, rung 0 +1.46 dB),
  acquisition or tracking eats it and the ladder change is not proposed.

    JOBS=11 BLOCKS=128 python scripts/run_g1_chain_diversity.py out.jsonl

Codes are built through `modem.turbo_qam.get_code` (`"<rate>@z<lift>"`). Records: `docs/bench_results/g1_chain_diversity_2026-10-10.md`.
"""
import os
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
import json, sys, time
from dataclasses import replace
from multiprocessing import Pool
import numpy as np
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO + "/scripts"); sys.path.insert(0, REPO)

BLOCKS = int(os.environ.get("BLOCKS", "128"))

#: arm -> (base rung, constellation, code rate, code arm or None = shipped)
ARMS = {
    "r4_ship": (4, None, "1/2", None), "r4_q7776": (4, None, "1/2", "q7776"),
    "r4_q15552": (4, None, "1/2", "q15552"),
    "r0_ship": (0, None, "3/4", None), "r0_q7776": (0, None, "3/4", "q7776"),
    "r0_q15552": (0, None, "3/4", "q15552"),
    "q64_ship": (0, "64qam", "5/6", None), "q64_q7776": (0, "64qam", "5/6", "q7776"),
    "q64_q15552": (0, "64qam", "5/6", "q15552"),
    # added 2026-10-10 evening (owner: "follow your recs"): rungs v4-2 and 1, and 64-QAM r2/3
    "r2_ship": (2, None, "1/2", None), "r2_q7776": (2, None, "1/2", "q7776"),
    "r2_q15552": (2, None, "1/2", "q15552"),
    "r3_ship": (3, None, "1/2", None), "r3_q7776": (3, None, "1/2", "q7776"),
    "r3_q15552": (3, None, "1/2", "q15552"),
    "q64r23_ship": (0, "64qam", "2/3", None), "q64r23_q7776": (0, "64qam", "2/3", "q7776"),
    # the moderate-safe rungs 2-3 (G1 scores them on `moderate`, 3.4-5.3 dB short of 30%)
    **{f"r{r}_{c}": (r, None, "1/2", None if c == "ship" else c)
       for r in (5, 6, 7, 8) for c in ("ship", "q7776", "q15552")},
    # ladder consistency step 3 (2026-10-11): rung v4-7 at 2x (n = 3888, 1.53 s of codeword), the
    # duration hypothesis's pick for rung v4-7 against its 4x (3.06 s)
    "r7_q3888": (7, None, "1/2", "q3888"),
    # rung 0's fading excess (2026-10-22, `rung0_fading_excess_2026-10-22.md`): the same 3 coded
    # bits per symbol as 16-QAM r3/4, at a lower code rate, on rung 0's frame
    "q64r12_ship": (0, "64qam", "1/2", None), "q64r12_q7776": (0, "64qam", "1/2", "q7776"),
}
#: SNR grids around each family's crossings, dB@4k
GRID = {4: (-1, 1, 3, 5, 7, 9, 11), 0: (8, 10, 12, 14, 16, 18, 20, 22), "64qam": (14, 17, 20, 23, 26, 29),
        2: (6, 8, 10, 12, 14, 16, 18), 3: (2, 4, 6, 8, 10, 12, 14),
        5: (6, 8, 10, 12, 14, 16, 18), 6: (2, 4, 6, 8, 10, 12, 14), 7: (-2, 0, 2, 4, 6, 8, 10),
        8: (-6, -4, -2, 0, 2, 4, 6)}
CHANS = os.environ.get("CHANS", "good,moderate").split(",")
#: Per-arm grid overrides (`GRID=<lo>:<hi>:<step>` in the environment applies one grid to every
#: selected arm; added 2026-10-22 for the rung-0 pair's 1 dB grid).
GRID_ENV = os.environ.get("GRID")


def link_for(arm):
    from arq import rate_control
    from arq.phy import RungLink
    base, const, rate, code_arm = ARMS[arm]
    cfg = rate_control.DEFAULT_LADDER[base].turbo_config
    if const is None and code_arm is None:
        return RungLink(base, frac_spaced=True)
    cfg = replace(cfg, constellation=const or cfg.constellation, n_kept=None)
    if code_arm is not None:
        # the shipped construction path (`modem.turbo_qam.get_code`, "<rate>@z<lift>"), which
        # builds the identical code the npz cache held (`fec/tests/test_qc_ldpc.py`)
        cfg = replace(cfg, code_rate=f"{rate}@z{ {'q3888': 162, 'q7776': 324, 'q15552': 648}[code_arm] }")
    else:
        cfg = replace(cfg, code_rate=rate)
    op = replace(rate_control.DEFAULT_LADDER[base], name=f"bench-{arm}", turbo_config=cfg,
                 fer_key=None, note="in-process bench injection; never on the wire")
    rate_control.DEFAULT_LADDER = tuple(rate_control.DEFAULT_LADDER) + (op,)
    import arq.phy as phy
    if hasattr(phy, "DEFAULT_LADDER"):
        phy.DEFAULT_LADDER = rate_control.DEFAULT_LADDER
    return RungLink(len(rate_control.DEFAULT_LADDER) - 1, frac_spaced=True)


def cell(args):
    arm, chan, snr = args
    import run_surface_through_chain as rst
    from channel_sim import get_profile
    from channel_sim.profiles import _watterson_real, dial_offset_hz
    from channel_sim.awgn import add_snr4k_noise, tx_power
    link = link_for(arm)
    fs = float(link.fs)
    prof = None if chan == "awgn" else get_profile(chan)
    r0 = np.random.default_rng(1)
    one = link.transmit_burst([r0.integers(0, 2, link.k)]).size
    two = link.transmit_burst([r0.integers(0, 2, link.k) for _ in range(2)]).size
    frame_air = (two - one) / fs                  # one frame's own airtime, preamble excluded
    ok = 0
    t0 = time.process_time()
    for b in range(BLOCKS):
        seed = rst._seed(snr, b)
        rng = np.random.default_rng(seed)
        bits = rng.integers(0, 2, link.k)
        tx = link.transmit_burst([bits]); p_tx = tx_power(tx)
        faded = _watterson_real(prof, tx, fs, seed) if prof is not None else tx
        faded = dial_offset_hz(lambda x: x, fs, offset_hz=rst.CFO_HZ)(faded)
        win_n = int(round(rst.WINDOW_X * tx.size)); lo = int(rst.GUARD_S * fs)
        hi = max(lo + 1, win_n - faded.size - lo); off = int(rng.integers(lo, hi))
        window = np.zeros(win_n); window[off:off + faded.size] = faded
        noisy, _ = add_snr4k_noise(window, p_tx, float(snr), fs, rng=rng)
        ok += rst._decode_ok(link, noisy.astype(np.float32), bits)
    return {"arm": arm, "channel": chan, "snr": snr, "ok": ok, "n": BLOCKS, "k": int(link.k),
            "frame_air_s": round(frame_air, 4), "cpu_s": round(time.process_time() - t0, 1)}


if __name__ == "__main__":
    out = sys.argv[1]
    only = [a for a in os.environ.get("ONLY", "").split(",") if a]
    cells = []
    for chan in CHANS:
        for arm, (base, const, _r, _c) in ARMS.items():
            if only and arm not in only:
                continue
            grid = (np.arange(*(float(t) for t in GRID_ENV.split(":"))) if GRID_ENV
                    else GRID["64qam" if const else base])
            for snr in grid:
                cells.append((arm, chan, float(snr)))
    cells.sort(key=lambda c: -("q15552" in c[0]))            # the slowest cells first
    # RESUME=1 keeps the cells already in `out` and appends the rest (cells are seeded per
    # (snr, block), so a re-run cell is identical to the one it replaces; added 2026-10-22).
    resume = os.environ.get("RESUME") == "1" and os.path.exists(out)
    if resume:
        done = {(r["arm"], r["channel"], float(r["snr"])) for r in map(json.loads, open(out))}
        cells = [c for c in cells if c not in done]
        print(f"resume: {len(done)} cells kept, {len(cells)} to run", flush=True)
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=1) as pool, \
            open(out, "a" if resume else "w") as f:
        for res in pool.imap_unordered(cell, cells):
            f.write(json.dumps(res) + "\n"); f.flush()
            print(res, flush=True)
