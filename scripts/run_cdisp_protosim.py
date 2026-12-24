#!/usr/bin/env python3
"""C-disp A/B in protosim: the Doppler gate on rungs 0-1 kept (today) vs dropped (copy Mercury).

Owner decision 2026-10-10: drop the gate if its protosim falsifier does not fire
(`docs/reference/prd_delay_spread_gate_2026-10-09.md` §5: with the gate removed, sessions on a
dispersive scenario deliver >= 10% less, or any scenario gets worse by >= 10%). Each (scenario,
seed) runs twice, paired, `doppler_gate` True / False on both stations. Scenarios:

* the standing matrix (`default_scenarios` + the c1, deep-fade, fade-duration and peer-vanishes
  sets) -- Doppler unknown in most, which is where dropping the gate admits rungs 0-1 by SNR;
* `dop1-static+N`: a non-dispersive path with a KNOWN 1 Hz Doppler (the gate locks 0-4 out);
* `disp4-static+N`: the same with the MEASURED per-rung loss of a two-path 4.2 ms channel
  (`isi_rung_loss`, each coherent rung's FER floor at +20/+30 dB through the station chain,
  `results/disp_all_2026-10-10/cells.jsonl`; robust rungs erase nothing -- their 20-140 ms
  symbols are assumed to ride a 4 ms echo, unmeasured).

Evidence class `sim`. Usage::

    JOBS=10 python scripts/run_cdisp_protosim.py results/cdisp_ab_2026-10-10.json --seeds 8
    DISP_CELLS=results/disp_shipped_2026-10-11/cells.jsonl ARMS=today,gate_off,gate_off_3_23 \
        JOBS=10 python scripts/run_cdisp_protosim.py out.json --seeds 8     # the 2026-10-11 re-run
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse
import json
import statistics as st
import sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

#: The per-rung dispersion table. ``DISP_CELLS`` overrides it (inherited by the pool's workers): the
#: 2026-10-11 re-run reads `results/disp_shipped_2026-10-11/cells.jsonl`, the same channels measured
#: on the receiver after the long-delay fit went default (`cdisp_rerun_2026-10-11.md`).
MEASURED = Path(os.environ.get("DISP_CELLS") or
                _REPO / "results" / "disp_all_2026-10-10" / "cells.jsonl")


def isi_table(channel: str = "d4.2_noshift") -> tuple[tuple[int, float], ...]:
    """Each coherent rung's high-SNR FER floor on ``channel`` (min of +20 / +30 dB)."""
    rows = [json.loads(l) for l in open(MEASURED)]
    out = {}
    for r in rows:
        if r["channel"] == channel and r["snr"] >= 20.0:
            fer = 1.0 - r["ok"] / r["n"]
            out[r["rung"]] = min(out.get(r["rung"], 1.0), fer)
    return tuple(sorted(out.items()))


def scenarios():
    from arq import protosim as ps
    S = ps.Scenario
    matrix = (ps.default_scenarios() + ps.c1_scenarios() + ps.deep_fade_scenarios()
              + ps.fade_duration_scenarios() + ps.peer_vanishes_scenarios())
    extra = []
    table = isi_table()
    for n in (8.0, 14.0, 20.0):
        extra.append(replace(S.static(f"dop1-static{n:+.0f}", n, payload_bytes=3000), doppler=1.0))
        extra.append(replace(S.static(f"disp4-static{n:+.0f}", n, payload_bytes=3000),
                             doppler=1.0, isi_rung_loss=table))
    return matrix + extra


#: arm -> doppler_gate. ARMS env picks which run (default: both). The B2 latch arms
#: (`cdisp_b2_2026-10-10.md`) were deleted with the latch.
ARMS = {"today": True, "gate_off": False, "gate_off_3_23": True}
#: The `gate_off_3_23` arm (2026-10-11, `cdisp_rerun_2026-10-11.md`): the gate dropped on rungs 1 and
#: 23 only -- the gated rungs that hold FER <= 0.03 on 2.8/4.2 ms on today's receiver -- and kept on
#: rung 0, the structural exception (FER 0.83 there). Patched in-process on both controllers' ladders.
UNGATED_NAMES = frozenset({"turbo-good-qpsk-lift4x-1747bps"})  # rung 1 deleted 2026-12-10


def one(args):
    name, seed, arm = args
    from arq import protosim as ps
    gate = ARMS[arm]
    if arm == "gate_off_3_23":
        real = ps._wcs.build_stations

        def build(*a_, **kw):
            a, b = real(*a_, **kw)
            for st_ in (a, b):
                c = st_.link._ctl
                c.ladder = tuple(replace(p, max_doppler_hz=None) if p.name in UNGATED_NAMES else p
                                 for p in c.ladder)
            return a, b
        ps._wcs.build_stations = build
    sc = next(s for s in scenarios() if s.name == name)
    # ACK=protocol runs the station's detected ACK (protosim's default is the coded-frame ACK).
    rec = ps.run_one(replace(sc, doppler_gate=gate, ack_model=os.environ.get("ACK", "frame")),
                     int(seed))
    return {"scenario": name, "seed": seed, "gate": arm,
            **{k: rec.get(k) for k in ("goodput_bps", "delivery_complete", "bit_exact",
                                       "elapsed_virtual_s", "keydowns", "gave_up")}}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out")
    ap.add_argument("--seeds", type=int, default=8)
    a = ap.parse_args()
    arms = os.environ.get("ARMS", "today,gate_off").split(",")
    jobs = [(s.name, seed, arm) for s in scenarios() for seed in range(1, a.seeds + 1)
            for arm in arms]
    with Pool(int(os.environ.get("JOBS", "10")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(a.out).write_text(json.dumps({"isi_table": isi_table(), "rows": rows}, indent=1))
    by = {}
    for r in rows:
        by.setdefault(r["scenario"], {}).setdefault(r["gate"], {})[r["seed"]] = r
    base, others = arms[0], arms[1:]
    print(f"{'scenario':<28} " + " ".join(f"{a:>12}" for a in arms) + "  ratios vs " + base)
    worst = {a: [] for a in others}
    for name, by_arm in by.items():
        seeds = sorted(set.intersection(*(set(by_arm[a]) for a in arms)))
        med = {a: st.median([by_arm[a][s]["goodput_bps"] or 0.0 for s in seeds]) for a in arms}
        rat = {a: (med[a] / med[base]) if med[base] > 0 else float("nan") for a in others}
        for a in others:
            worst[a].append((rat[a], name))
        print(f"{name:<28} " + " ".join(f"{med[a]:>12.1f}" for a in arms) + "  "
              + " ".join(f"{a}={rat[a]:.2f}" for a in others))
    for a in others:
        fired = [n for r, n in worst[a] if r == r and r < 0.90]
        print(f"\n{a}: " + ("worse by >= 10% on: " + ", ".join(fired) if fired else "no scenario >= 10% worse"))


if __name__ == "__main__":
    main()
