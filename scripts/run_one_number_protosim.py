#!/usr/bin/env python3
"""B (ladder consistency programme): one number per rung, priced on one surface (protosim, 2026-10-11).

Two arms, both in the deployable's session code on the faithful channel (`fer_source = "chain"`,
burst cap 16, 8 paired seeds, median goodput):

* ``before`` -- the selector as shipped until 2026-10-11: rungs 0/1/2/v4-7 priced on the genie-timed
  surface (`selector_surface = "shipped+rung8"`), every hand-entered `snr_floor_db` (rungs 0-3 still
  the 2400 Bd values) driving the fallbacks, fade walk, control depth and protosim's cliff.
* ``chain_only`` -- the surface change alone: chain pricing, the hand-entered floors.
* ``after`` -- every coherent rung priced on its station-chain row (`"chain"`) and every
  `snr_floor_db` the rung's own measured FER <= 0.10 crossing (`arq.rate_control.measured_floor`).

Scenarios: static SNRs on `good` (Doppler 0.1 Hz, calm rungs unlocked) and `moderate` (0.5 Hz), an
UNKNOWN-Doppler row (where the coherent rungs fall back to the floor rule, so the floors decide), and
two fades (where the fade walk reads the floors); 3 kB and 20 kB.

Falsifier, written before the run: an arm is adopted only if no scenario's median goodput is
>= 10% below ``before``, and no scenario completes fewer sessions. (``chain_only`` was added after
a one-seed known-good pass showed the unknown-Doppler row, where only the floors act, moving both
ways; the criterion is unchanged and applies to each arm.)

    JOBS=10 python scripts/run_one_number_protosim.py out.json
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json
import statistics as st
import sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

#: The hand-entered floors the ladder carried until 2026-10-11, in v5 numbering (`v5_rung_map.md`; the
#: retired v4 rungs 1/2/4/5/7 had floors 16/12/3/12/2 dB and no v5 index).
BEFORE_FLOORS = {0: 12.0, 1: 6.0, 2: 8.0, 3: 0.0,
                 4: -11.0, 5: -17.0, 6: -22.5, 7: -11.0, 8: -2.0, 9: -7.0, 10: -3.0,
                 11: 2.0, 12: 10.0}
ARMS = {"before": "shipped+rung8", "chain_only": "chain", "after": "chain"}
GRID = (("good", 0.1, (2.0, 6.0, 10.0, 14.0, 18.0, 22.0, 26.0)),
        ("moderate", 0.5, (-8.0, -4.0, 0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 16.0, 20.0)),
        ("moderate", None, (-4.0, 0.0, 4.0, 8.0, 12.0, 16.0)))
PAYLOADS = (3000, 20000)
SEEDS = range(1, 9)


def _patch_floors(floors: dict) -> None:
    import arq.rate_control as rc
    lad = tuple(replace(p, snr_floor_db=floors[i]) if i in floors else p
                for i, p in enumerate(rc.DEFAULT_LADDER))
    for mod in list(sys.modules.values()):
        if getattr(mod, "DEFAULT_LADDER", None) is rc.DEFAULT_LADDER and mod is not rc:
            mod.DEFAULT_LADDER = lad
    rc.DEFAULT_LADDER = lad


def scenarios():
    from arq import protosim as ps
    out = []
    for surface, dop, snrs in GRID:
        tag = "unk" if dop is None else surface
        for snr in snrs:
            for pb in PAYLOADS:
                out.append(replace(ps.Scenario.static(f"{tag}{snr:+.0f}-{pb // 1000}k", snr,
                                                      payload_bytes=pb, doppler=dop),
                                   surface_channel=surface, fer_source="chain", max_burst=16))
    for hi, lo in ((12.0, -6.0), (4.0, -14.0)):
        for pb in PAYLOADS:
            out.append(replace(ps.Scenario.fade(f"fade{hi:+.0f}to{lo:+.0f}-{pb // 1000}k", hi, lo,
                                                30.0, 120.0, payload_bytes=pb, doppler=0.5),
                               surface_channel="moderate", fer_source="chain", max_burst=16))
    return out


def one(args):
    name, seed, arm = args
    import arq.protosim, arq.link, arq.phy, arq.turn  # noqa: F401
    if arm in ("before", "chain_only"):
        _patch_floors(BEFORE_FLOORS)          # "after" is the ladder as committed
    from arq import protosim as ps
    sc = replace(next(s for s in scenarios() if s.name == name), selector_surface=ARMS[arm])
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm, "goodput_bps": rec.get("goodput_bps"),
            "delivery_complete": rec.get("delivery_complete"), "rungs_used": rec.get("rungs_used"),
            "elapsed_s": rec.get("elapsed_virtual_s")}


def main() -> int:
    jobs = [(s.name, sd, a) for s in scenarios() for sd in SEEDS for a in ARMS]
    if os.environ.get("KNOWN_GOOD"):
        jobs = [j for j in jobs if j[1] == 1]
    with Pool(int(os.environ.get("JOBS", "10")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    by: dict = {}
    for r in rows:
        by.setdefault(r["scenario"], {}).setdefault(r["arm"], []).append(r)
    verdict = {}
    for arm in ("chain_only", "after"):
        worst, fewer = 9.9, []
        print(f"\n== {arm} vs before ==")
        print(f"{'scenario':<20}{'before':>9}{arm:>11}  ratio  done b/a  rungs")
        for name, d in by.items():
            m0 = st.median([r["goodput_bps"] or 0 for r in d["before"]])
            m1 = st.median([r["goodput_bps"] or 0 for r in d[arm]])
            c0 = sum(bool(r["delivery_complete"]) for r in d["before"])
            c1 = sum(bool(r["delivery_complete"]) for r in d[arm])
            ratio = m1 / m0 if m0 else (1.0 if m1 == 0 else float("inf"))
            worst = min(worst, ratio)
            if c1 < c0:
                fewer.append(name)
            rungs = sorted({u for r in d[arm] for u in (r["rungs_used"] or [])})
            print(f"{name:<20}{m0:>9.0f}{m1:>11.0f}  {ratio:5.2f}  {c0}/{c1}   {rungs}")
        verdict[arm] = worst > 0.90 and not fewer
        print(f"worst ratio {worst:.2f}; fewer completions in {fewer or 'none'} -> "
              f"falsifier {'PASSES' if verdict[arm] else 'FIRES'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
