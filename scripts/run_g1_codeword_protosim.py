#!/usr/bin/env python3
"""N4 lever (b): does rung 11 (rung v4-4 with a 4x codeword) beat rung v4-4 as SESSION goodput? (protosim)

Rung 11 replaced rung v4-4 in selection on 2026-10-10 (`docs/bench_results/rung23_lift4x_2026-10-10.md`).
Through the station chain its FER <= 0.10 crossing is ~0.9 dB lower on `good`; the cost is a 2.48 s
frame against 0.72 s, so a lost frame costs more air, a burst carries fewer frames and a reply waits
longer. This A/B prices both in the deployable's own session code (`arq.protosim`), at both burst
caps that matter: protosim's `Scenario` default (8) and the station's `--max-burst` default (16).

Arms (in-process; `arq.phy.RETIRED_FROM_SELECTION` patched, nothing on disk changes):
  rung4   the ladder as it was before 2026-10-10: rung v4-4 selectable, rung 11 retired;
  rung23  the ladder as shipped: rung 11 selectable, rung v4-4 retired.
Each prices its rung as the ladder does: rung v4-4 on its genie surface row, rung 11 on its measured
station-chain row.

History: the first version (committed 2026-10-10) swapped rung v4-4 in place for a 4x / 8x twin priced
by a shifted surface row: the 4x arm 1.35-1.98x faster at +2...+8 dB, the 8x arm failed its
falsifier (`g1_codeword_protosim_2026-10-10.md`), so the 8x arm is deleted. Once rung 11 shipped
and rung v4-4 was retired, that version measured nothing (every arm identical).

Scenarios: `good` surface, Doppler known 0.1 Hz, static +2 ... +12 dB@4k, 3 kB and 20 kB payloads.
Falsifier (inherited, written before the first run): rung23 must deliver >= 10% more median
goodput than rung4 in at least one scenario, with no scenario >= 10% worse.

    MAXBURST=16 JOBS=11 python scripts/run_g1_codeword_protosim.py out.json --seeds 8
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import argparse, json, statistics as st, sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
ARMS = {"rung4": frozenset({1, 23}), "rung23": None}     # arm -> retired set (None = as shipped)


def _patch(arm: str) -> None:
    retired = ARMS[arm]
    if retired is not None:
        import arq.phy as phy
        phy.RETIRED_FROM_SELECTION = retired


def scenarios():
    from arq import protosim as ps
    out = []
    for n in (2.0, 4.0, 6.0, 8.0, 10.0, 12.0):
        for pb in (3000, 20000):
            out.append(replace(ps.Scenario.static(f"good{n:+.0f}-{pb // 1000}k", n, payload_bytes=pb),
                               doppler=0.1, surface_channel="good",
                               # protosim's default 8; the station's --max-burst default is 16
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
    _patch(arm)                       # before any session ladder is built in this process
    from arq import protosim as ps
    sc = next(s for s in scenarios() if s.name == name)
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm,
            **{k: rec.get(k) for k in ("goodput_bps", "delivery_complete", "bit_exact",
                                       "elapsed_virtual_s", "t_delivered_s", "keydowns",
                                       "gave_up", "rungs_used")}}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out")
    ap.add_argument("--seeds", type=int, default=8)
    a = ap.parse_args()
    jobs = [(s.name, seed, arm) for s in scenarios() for seed in range(1, a.seeds + 1) for arm in ARMS]
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(a.out).write_text(json.dumps(rows, indent=1))
    by = {}
    for r in rows:
        by.setdefault(r["scenario"], {}).setdefault(r["arm"], []).append(r)
    print(f"{'scenario':<14}{'rung4':>10}{'rung23':>10}  ratio  session end med (s)  complete  flew 4 / 23")
    for name, d in by.items():
        med = {x: st.median([r["goodput_bps"] or 0.0 for r in d[x]]) for x in ARMS}
        end = {x: st.median([r["elapsed_virtual_s"] for r in d[x]]) for x in ARMS}
        done = "/".join(str(sum(bool(r["delivery_complete"]) for r in d[x])) for x in ARMS)
        flew = (f"{sum(4 in (r['rungs_used'] or []) for r in d['rung4'])}/"
                f"{sum(23 in (r['rungs_used'] or []) for r in d['rung23'])}")
        print(f"{name:<14}{med['rung4']:>10.0f}{med['rung23']:>10.0f}  {med['rung23'] / med['rung4']:.2f}   "
              f"{end['rung4']:>6.0f} / {end['rung23']:<6.0f}    {done}   {flew}")


if __name__ == "__main__":
    main()
