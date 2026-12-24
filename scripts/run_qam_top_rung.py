#!/usr/bin/env python3
"""Goal 2 (owner, 2026-10-10): is there a 64-QAM top rung on TODAY's receiver?

The 2026-09-23 dead end (`LESSONS.md` "Shipping a 64-QAM rung": 0/6 through the chain, last on
`moderate`) was measured under the two-symbol timing defect that cost 16-QAM up to 24.9 dB
(`candidate_chain_2026-09-23.md` says the constellation was not shown to be at fault). Gate 11
(opt3) and the CFO-wrap fix have removed that defect since; this re-measures.

Candidates are rung 0's shipped `turbo_config` (lean pilots, opt3 receiver settings) with only
the constellation and code rate changed, injected in-process (never on the wire), flown through
the station chain on the station's T/2 receiver. Rung 0 is the control.

Falsifier, written before the run: if no 64-QAM variant beats rung 0's delivered rate
(bits per frame / measured per-frame airtime of a 9-frame burst, x (1 - FER)) at any SNR up to
+30 dB@4k on `good`, a 64-QAM rung has no place on this receiver.

    JOBS=11 BLOCKS=64 python scripts/run_qam_top_rung.py out.jsonl   # ONLY=<arms> CHANS= SNRS= narrow it

Record: `docs/bench_results/qam_top_2026-10-10.md`.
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

BLOCKS = int(os.environ.get("BLOCKS", "64"))
ARMS = {  # name -> (constellation, code_rate) over rung 0's config
    "r0_16qam_r34": None,
    "64qam_r23": ("64qam", "2/3"),
    "64qam_r34": ("64qam", "3/4"),
    "64qam_r56": ("64qam", "5/6"),
    # diagnostics of the fading floor (2026-10-10, after the first sweep)
    "64qam_r56_dense": ("64qam", "5/6", 5),          # rung v4-5's dense-pilot frame (20 per 48)
    "64qam_r56_dd": ("64qam", "5/6", 0, "dd"),       # rung 0's frame + the long-delay DD fit
}
CHANS = os.environ.get("CHANS", "awgn,good,moderate,d2.8").split(",")
SNRS = tuple(float(x) for x in os.environ.get("SNRS", "12,14,16,18,20,22,24,26,28,30").split(","))


def link_for(arm):
    from arq import rate_control
    from arq.rate_control import OperatingPoint
    from arq.phy import RungLink
    if ARMS[arm] is None:
        return RungLink(0, frac_spaced=True)
    const, rate, base, *extra = ARMS[arm] + ((0,) if len(ARMS[arm]) == 2 else ())
    cfg = replace(rate_control.DEFAULT_LADDER[base].turbo_config, constellation=const,
                  code_rate=rate, n_kept=None)
    if "dd" in extra:
        cfg = replace(cfg, **rate_control.DD_LONG_DELAY)
    op = replace(rate_control.DEFAULT_LADDER[base], name=f"bench-{arm}", turbo_config=cfg,
                 fer_key=None, note="in-process bench injection; never on the wire")
    rate_control.DEFAULT_LADDER = tuple(rate_control.DEFAULT_LADDER) + (op,)
    import arq.phy as phy
    if hasattr(phy, "DEFAULT_LADDER"):
        phy.DEFAULT_LADDER = rate_control.DEFAULT_LADDER
    return RungLink(len(rate_control.DEFAULT_LADDER) - 1, frac_spaced=True)


def profile(chan):
    from channel_sim import get_profile
    if chan == "awgn":
        return None
    if chan == "d2.8":
        import run_coherent_dispersion_sweep as R
        os.environ["SPLIT"] = "1"
        return R.profiles()["d2.8_noshift"]
    return get_profile(chan)


def cell(args):
    arm, chan, snr = args
    import run_surface_through_chain as rst
    from channel_sim.profiles import _watterson_real, dial_offset_hz
    from channel_sim.awgn import add_snr4k_noise, tx_power
    link = link_for(arm)
    fs = float(link.fs)
    prof = profile(chan)
    # per-frame airtime, measured: a 9-frame burst's audio / 9 (the coherent burst the session keys)
    rng0 = np.random.default_rng(1)
    burst = link.transmit_burst([rng0.integers(0, 2, link.k) for _ in range(9)])
    air = burst.size / fs / 9
    ok = 0
    t0 = time.process_time()
    for b in range(BLOCKS):
        seed = rst._seed(snr, b) + 7919 * 0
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
    fer = 1 - ok / BLOCKS
    return {"arm": arm, "channel": chan, "snr": snr, "ok": ok, "n": BLOCKS, "k": int(link.k),
            "frame_air_s": round(air, 4), "rate_bps": round(link.k / air, 1),
            "delivered_bps": round(link.k / air * (1 - fer), 1),
            "cpu_s": round(time.process_time() - t0, 1)}


if __name__ == "__main__":
    out = sys.argv[1]
    only = [a for a in os.environ.get("ONLY", "").split(",") if a]
    cells = [(a, c, s) for c in CHANS for a in ARMS if not only or a in only for s in SNRS]
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=1) as pool, open(out, "w") as f:
        for res in pool.imap_unordered(cell, cells):
            f.write(json.dumps(res) + "\n"); f.flush()
            print(res, flush=True)
