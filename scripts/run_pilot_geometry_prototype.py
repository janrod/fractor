#!/usr/bin/env python3
"""Pilot geometry sized to the channel memory: a sim prototype for the ladder PRD's Step 3.

Why (2026-10-09): rung v4-4 (lean QPSK, 12-symbol pilot runs every 96 data symbols, 6 taps, an
equalizer span of ~2.5 ms at 2000 Bd) floors at FER 0.17-0.23 on two-path channels 2.8-6 ms
apart even at +30 dB@4k, and a 12-tap receiver (the station's `--taps 12` opt-in) cannot use its
pilot runs at all (least squares needs 2L - 1 = 23). PACTOR-4 trains on 32 known symbols (2 x CAZAC-16) per ~207,
estimating 16 taps (~9 ms) at 13.4% overhead (`docs/reference/prior_art_phy.md` section 15).
This asks whether rung v4-4's waveform with PACTOR-4-like training lifts that floor, and what it
costs on `ccir_moderate`.

Candidates are rung v4-4 with ONLY the pilot run, the data block between runs and the tap count
changed (same QPSK, same code, same preamble), injected into the in-memory ladder the way
`run_candidate_through_chain.py` does -- nothing on disk moves and no `rate_idx` changes, so
this is an instrument, not a ladder change. The chain is `run_surface_through_chain.py`'s
(RungLink transmit -> Watterson on the analytic passband -> +8 Hz dial -> random offset in a 3x
window -> AWGN on the keyed power -> RungLink.receive_burst). Seeds are shared across
candidates at each (channel, SNR, block), so the comparison is paired on the noise draw.

Falsifier, written before the run (`prd_engineered_ladder_2026-10-09.md` Step 3): the PACTOR-like
geometry's FER stays > 0.10 at +30 dB on the 4.2 / 6 ms channels, or it costs >= 1 dB on
`ccir_moderate` (FER at +6 dB worse than the shipped geometry's by more than one 2 dB-grid
step's worth).

    BLOCKS=96 JOBS=6 python scripts/run_pilot_geometry_prototype.py out.jsonl
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json
import sys
import time
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO)); sys.path.insert(0, str(_REPO / "scripts"))

BLOCKS = int(os.environ.get("BLOCKS", "96"))
BASE_RUNG = 11
#: name -> (pilot_len, data_block, n_taps). "shipped" reproduces rung v4-4 exactly (the control).
GEOMETRIES = {
    "shipped": (12, 96, 6),        # 11.1% pilots, span ~2.5 ms
    "p24d150t12": (24, 150, 12),   # 13.8%, ~6 ms
    "p32d200t16": (32, 200, 16),   # 13.8%, ~8 ms (PACTOR-4-like)
}
SNRS = (6.0, 10.0, 20.0, 30.0)


def channels():
    from channel_sim.profiles import two_path_profile
    return {"moderate": two_path_profile("m", 1.0, 0.5), "poor": two_path_profile("p", 2.0, 1.0),
            "d2.8": two_path_profile("d28", 2.8, 0.5), "d4.2": two_path_profile("d42", 4.2, 0.5),
            "d6": two_path_profile("d6", 6.0, 0.5)}


def inject() -> dict[str, int]:
    """Append the candidate geometries to the in-memory ladder; return name -> rate_idx."""
    from arq import phy, rate_control
    base = rate_control.DEFAULT_LADDER[BASE_RUNG]
    idx = {}
    for name, (pl, db, nt) in GEOMETRIES.items():
        if name == "shipped":
            idx[name] = BASE_RUNG
            continue
        cfg = replace(base.turbo_config, pilot_len=pl, data_block=db, n_taps=nt)
        op = replace(base, name=f"proto-{name}", turbo_config=cfg)
        rate_control.DEFAULT_LADDER = tuple(rate_control.DEFAULT_LADDER) + (op,)
        idx[name] = len(rate_control.DEFAULT_LADDER) - 1
    phy.DEFAULT_LADDER = rate_control.DEFAULT_LADDER
    return idx


def cell(args):
    geom, chan, snr = args
    idx = inject()
    import run_surface_through_chain as rst
    from channel_sim.profiles import _watterson_real, dial_offset_hz
    from channel_sim.awgn import add_snr4k_noise, tx_power
    from arq.phy import RungLink
    link = RungLink(idx[geom])
    prof = channels()[chan]
    fs = float(link.fs)
    ok = 0
    t0 = time.process_time()
    for b in range(BLOCKS):
        seed = rst._seed(snr, b)                     # shared across geometries: paired draws
        rng = np.random.default_rng(seed)
        bits = rng.integers(0, 2, link.k)
        tx = link.transmit_burst([bits])
        p_tx = tx_power(tx)
        faded = _watterson_real(prof, tx, fs, seed)
        faded = dial_offset_hz(lambda x: x, fs, offset_hz=rst.CFO_HZ)(faded)
        win_n = int(round(rst.WINDOW_X * tx.size))
        lo = int(rst.GUARD_S * fs)
        hi = max(lo + 1, win_n - faded.size - lo)
        off = int(rng.integers(lo, hi))
        window = np.zeros(win_n)
        window[off:off + faded.size] = faded
        noisy, _ = add_snr4k_noise(window, p_tx, float(snr), fs, rng=rng)
        ok += rst._decode_ok(link, noisy.astype(np.float32), bits)
    # Airtime MEASURED from the emitted audio (`frame_airtime_s` is a declared price and does
    # not move with the injected geometry: CLAUDE.md "frame_airtime_s is a price").
    keyed_s = float(tx.size) / fs
    return {"geometry": geom, "channel": chan, "snr": snr, "ok": ok, "n": BLOCKS,
            "keyed_s": round(keyed_s, 4), "k": int(link.k),
            "cpu_s": round(time.process_time() - t0, 1)}


if __name__ == "__main__":
    out = sys.argv[1]
    cells = [(g, c, s) for c in channels() for g in GEOMETRIES for s in SNRS]
    with Pool(int(os.environ.get("JOBS", "6")), maxtasksperchild=1) as pool, open(out, "w") as f:
        for res in pool.imap_unordered(cell, cells):
            f.write(json.dumps(res) + "\n"); f.flush()
            print(res, flush=True)
