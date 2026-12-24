#!/usr/bin/env python3
"""Goal 2: does a 64-QAM r2/3 top rung survive as SESSION goodput? (protosim, 2026-10-10 night)

Through the station chain 64-QAM r2/3 on rung 0's frame reaches FER <= 0.10 from +23.5 dB@4k on
`good` and is 0.03 at +26...+29 (`g1_chain_diversity_rungs23_2026-10-10.md`), about +15% delivered
over rung 0 per frame. This asks whether the deployable's sessions (`arq.protosim`) turn that into
delivered goodput once the selector, OLLA, bursts and turns are in the loop.

Arms (in-process; `DEFAULT_LADDER` on disk untouched):
  ladder  today's ladder;
  q64     the same plus a 64-QAM r2/3 rung appended (rung 0's frame and receiver, Doppler-gated
          like rung 0), priced on a chain row built from the measured 128-block T/2 cells
          (`results/g1_chain_2026-10-10/cells_r23.jsonl`, arm `q64r23_ship`; FER 1.0 below the
          lowest measured SNR, held at the top value above it);
  q64x4   the same with the 4x code ("2/3@z324", k = 5184), cells arm `q64r23_q7776` -- added
          after the known-good run showed the turn's fixed overhead, not the constellation,
          capping the top: the controller priced q64 only +2.7% over rung 0 at +28 dB.

Scenarios: `good` surface, Doppler known 0.1 Hz, static +16 ... +30 dB@4k, 3 kB and 20 kB.

Falsifier, written before the run: if `q64` does not deliver >= 10% more median goodput than
`ladder` in at least one scenario at >= +24 dB, or leaves any scenario >= 10% worse, the 64-QAM
r2/3 rung is not proposed.
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse, json, statistics as st, sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path
import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
CELLS = _REPO / "results" / "g1_chain_2026-10-10" / "cells_r23.jsonl"
NAME = "bench-64qam-r23"
#: arm -> (code rate, measured cell arm)
VARIANTS = {"q64": ("2/3", "q64r23_ship"), "q64x4": ("2/3@z324", "q64r23_q7776")}


def _row(channel: str, grid, cell_arm: str) -> tuple:
    pts = sorted((r["snr"], 1 - r["ok"] / r["n"]) for r in map(json.loads, open(CELLS))
                 if r["arm"] == cell_arm and r["channel"] == channel)
    s, f = np.array([p[0] for p in pts]), np.array([p[1] for p in pts])
    return tuple(float(1.0 if g < s[0] else np.interp(g, s, f)) for g in grid)


def _patch(variant: str = "q64") -> None:
    import arq.rate_control as rc
    import arq.fer_surface_chain as fsc
    code_rate, cell_arm = VARIANTS[variant]
    base = rc.DEFAULT_LADDER[0]
    fsc.FER_SURFACE_CHAIN[NAME] = {ch: _row(ch, fsc.SNR_GRID_DB, cell_arm) for ch in ("good", "moderate")}
    fsc.FER_SURFACE_CHAIN[NAME]["awgn"] = tuple(0.0 for _ in fsc.SNR_GRID_DB)
    cfg = replace(base.turbo_config, constellation="64qam", code_rate=code_rate, n_kept=None)
    from modem.turbo_qam import build_qam_link
    link = build_qam_link(cfg)
    info = link.code.k / link.frame_symbols() * 2000.0
    op = replace(base, name=NAME, info_bps=round(info, 1), snr_floor_db=24.0, fer_key=None,
                 turbo_config=cfg, block_bits=int(link.code.k),
                 note="in-process bench injection; never on the wire")
    lad = tuple(rc.DEFAULT_LADDER) + (op,)
    for mod in list(sys.modules.values()):
        if getattr(mod, "DEFAULT_LADDER", None) is rc.DEFAULT_LADDER and mod is not rc:
            mod.DEFAULT_LADDER = lad
    rc.DEFAULT_LADDER = lad


def scenarios():
    from arq import protosim as ps
    out = []
    for n in (16.0, 20.0, 24.0, 26.0, 28.0, 30.0):
        for pb in (3000, 20000):
            out.append(replace(ps.Scenario.static(f"good{n:+.0f}-{pb // 1000}k", n, payload_bytes=pb),
                               doppler=0.1, surface_channel="good",
                               max_burst=int(os.environ.get("MAXBURST", "8")),
                               # FERSRC=chain replays every coherent rung from its measured
                               # station-chain row; the default "shipped" prices chain-priced
                               # rungs (8, 22, 23, injected ones) on a cliff at their DECLARED
                               # floor, which flattered rung 11 and killed the 4x 64-QAM arm
                               # (`qam_protosim_chain_2026-10-11.md`)
                               fer_source=os.environ.get("FERSRC", "shipped")))
    return out


def one(args):
    name, seed, arm = args
    import arq.protosim, arq.link, arq.phy  # noqa: F401  (bind, then patch)
    if arm != "ladder":
        _patch(arm)
    from arq import protosim as ps
    sc = next(s for s in scenarios() if s.name == name)
    # No `rungs` override: after the patch `session_rungs()` already carries the appended rung in
    # its ordered place. An override sorted by index made rung 0 the anchor and cold-start rung,
    # which voided the first run of this script (2026-10-10: +17-31% where the top rung never flew).
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm,
            **{k: rec.get(k) for k in ("goodput_bps", "delivery_complete", "bit_exact",
                                       "elapsed_virtual_s", "t_delivered_s", "rungs_used")}}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out")
    ap.add_argument("--seeds", type=int, default=8)
    a = ap.parse_args()
    arms = ("ladder", "q64", "q64x4")
    jobs = [(s.name, seed, arm) for s in scenarios() for seed in range(1, a.seeds + 1) for arm in arms]
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(a.out).write_text(json.dumps(rows, indent=1))
    by = {}
    for r in rows:
        by.setdefault(r["scenario"], {}).setdefault(r["arm"], []).append(r)
    print(f"{'scenario':<14}" + "".join(f"{x:>10}" for x in arms) + "   ratios   complete   top rung flown")
    for name, d in by.items():
        med = {x: st.median([r["goodput_bps"] or 0.0 for r in d[x]]) for x in arms}
        used = "/".join(str(sum(24 in (r["rungs_used"] or []) for r in d[x])) for x in arms[1:])
        done = "/".join(str(sum(bool(r["delivery_complete"]) for r in d[x])) for x in arms)
        rat = " ".join(f"{med[x] / med['ladder']:.2f}" for x in arms[1:])
        print(f"{name:<14}" + "".join(f"{med[x]:>10.0f}" for x in arms) + f"   {rat}   {done}   {used}")


if __name__ == "__main__":
    main()
