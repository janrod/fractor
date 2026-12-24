#!/usr/bin/env python3
"""Ladder consistency programme step 2 (2026-10-11): can one NR LDPC family replace three constructions?

The coherent rungs fly three LDPC constructions: 802.11n n = 1944 (rungs 1, 2, v4-7, 3), the custom
QC of `fec.qc_ldpc` (rung 0 r3/4 n = 1944; rungs 11, 12 r1/2 n = 7776) and NR base graph 2 (rung
22). The incumbent answer is one family: 5G NR LDPC, base graph 1 or 2 by TS 38.212 §7.2.2,
lifted to any k and rate-matched to any length (`fec.nr_ldpc.make_nr_code`). This measures every
coherent rung with its shipped code against the NR code at the SAME k and the SAME transmitted
length -- same frame, same rate, pilots, modulation, receiver and decoder budget -- through the
station chain (own acquisition, the station's T/2 receiver, 8 Hz dial), paired seeds.

Arms (in-process injection; nothing on the wire changes):
  ship  the rung's own turbo_config
  nr    the same with ``code_rate = "nr-<rate>@<k>"``: rung 0 -> BG1 (r3/4), rungs 1/2/v4-7/3 -> BG2
        (k = 972, r1/2), rungs 11/12 -> BG1 (k = 3888 > 3824).

Falsifier, written before the run: the family replaces the three constructions only if, on every
rung, the NR arm's FER <= 0.10 crossing on the rung's own regime (`good` for 0/1/11, `moderate`
for 2/13/3/12) is no more than 0.2 dB worse than ship's, and its receive CPU per frame is no more
than 1.2x ship's (G4 already needs a 4x speedup). One rung failing keeps the step a measurement.

    JOBS=10 BLOCKS=128 python scripts/run_nr_family_chain.py out.jsonl
    python scripts/run_nr_family_chain.py --report out.jsonl
"""
import os
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
import json
import sys
import time
from dataclasses import replace
from multiprocessing import Pool

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO + "/scripts")
sys.path.insert(0, REPO)

BLOCKS = int(os.environ.get("BLOCKS", "128"))
RUNGS = (0, 1, 2, 13, 3, 11, 12)
#: dB@4k grids around each rung's crossings on both channels (the chain rows, rate_control)
GRID = {0: (12, 14, 16, 18, 20, 22), 1: (4, 6, 8, 10, 12, 14), 2: (4, 6, 8, 10, 12, 14),
        13: (0, 2, 4, 6, 8, 10), 3: (-4, -2, 0, 2, 4, 6), 11: (0, 2, 4, 6, 8, 10),
        12: (6, 8, 10, 12, 14, 16)}
CHANS = os.environ.get("CHANS", "good,moderate").split(",")


def _nr_rate(rung):
    from arq.rate_control import DEFAULT_LADDER
    from modem.turbo_qam import get_code
    cfg = DEFAULT_LADDER[rung].turbo_config
    code = get_code(cfg.code_rate)
    k, n = int(code.k), int(cfg.n_kept or getattr(code, "tx_idx", np.arange(code.n)).size)
    from math import gcd
    g = gcd(k, n)
    return f"nr-{k // g}/{n // g}@{k}"


def link_for(rung, arm):
    from arq import rate_control
    from arq.phy import RungLink
    if arm == "ship":
        return RungLink(rung, frac_spaced=True)
    base = rate_control.DEFAULT_LADDER[rung]
    cfg = replace(base.turbo_config, code_rate=_nr_rate(rung), n_kept=None)
    op = replace(base, name=f"bench-r{rung}-nr", turbo_config=cfg, fer_key=None,
                 note="in-process bench injection; never on the wire")
    rate_control.DEFAULT_LADDER = tuple(rate_control.DEFAULT_LADDER) + (op,)
    import arq.phy as phy
    phy.DEFAULT_LADDER = rate_control.DEFAULT_LADDER
    return RungLink(len(rate_control.DEFAULT_LADDER) - 1, frac_spaced=True)


def cell(args):
    rung, arm, chan, snr = args
    import run_surface_through_chain as rst
    from channel_sim import get_profile
    from channel_sim.awgn import add_snr4k_noise, tx_power
    from channel_sim.profiles import _watterson_real, dial_offset_hz
    link = link_for(rung, arm)
    fs = float(link.fs)
    prof = get_profile(chan)
    ok = 0
    t0 = time.process_time()
    for b in range(BLOCKS):
        seed = rst._seed(snr, b)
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
    return {"rung": rung, "arm": arm, "channel": chan, "snr": snr, "ok": ok, "n": BLOCKS,
            "k": int(link.k), "cpu_s": round(time.process_time() - t0, 2),
            "code_rate": link.plan.turbo_config.code_rate,
            "base_graph": getattr(link.code, "base_graph", None)}


def report(path):
    from arq.rate_control import DEFAULT_LADDER, fer_crossing_db, own_regime
    rows = [json.loads(x) for x in open(path)]
    ok_all = True
    print(f"{'rung':>4} {'regime':<9}{'ship dB':>9}{'nr dB':>9}{'delta':>7}{'cpu x':>7}  graph  verdict")
    for rung in RUNGS:
        reg = own_regime(DEFAULT_LADDER[rung])
        out = {}
        for arm in ("ship", "nr"):
            cells = sorted((r["snr"], 1 - r["ok"] / r["n"], r["cpu_s"], r.get("base_graph"))
                           for r in rows if r["rung"] == rung and r["arm"] == arm and r["channel"] == reg)
            if not cells:
                continue
            x, cen = fer_crossing_db([c[0] for c in cells], [c[1] for c in cells])
            out[arm] = (x, cen, sum(c[2] for c in cells), cells[0][3])
        if len(out) < 2:
            continue
        (xs, cs, us, _), (xn, cn, un, g) = out["ship"], out["nr"]
        delta = None if xs is None or xn is None else xn - xs
        cpu = un / us if us else float("nan")
        good = delta is not None and delta <= 0.2 and cpu <= 1.2
        ok_all &= good
        print(f"{rung:>4} {reg:<9}{xs if xs is not None else float('nan'):>+9.2f}"
              f"{xn if xn is not None else float('nan'):>+9.2f}"
              f"{delta if delta is not None else float('nan'):>+7.2f}{cpu:>7.2f}  BG{g}   "
              f"{'pass' if good else 'FAIL'}{' (' + cs + '/' + cn + ')' if cs or cn else ''}")
    print(f"\nfalsifier {'PASSES' if ok_all else 'FIRES'}")


if __name__ == "__main__":
    if sys.argv[1] == "--report":
        report(sys.argv[2])
        sys.exit(0)
    out = sys.argv[1]
    cells = [(r, a, c, float(s)) for c in CHANS for r in RUNGS for a in ("ship", "nr")
             for s in GRID[r]]
    cells.sort(key=lambda c: -(c[0] in (11, 12)))            # the slowest cells first
    with Pool(int(os.environ.get("JOBS", "10")), maxtasksperchild=1) as pool, open(out, "w") as f:
        for res in pool.imap_unordered(cell, cells):
            f.write(json.dumps(res) + "\n")
            f.flush()
            print(res, flush=True)
