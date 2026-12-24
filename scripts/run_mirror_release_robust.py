#!/usr/bin/env python3
"""The S2 mirror lock inside the robust family, and its release (defect fix 2026-10-12). `sim`.

Traced on one seed (`dd_retry_f2_2026-10-12.md`): at a static -8 dB, 3 kB, both ends sat on rung 5
for 6600 s while both measured -8.5 dB, which selects rung 7. The fade walk had deepened
19 -> 16 -> 17, the peer mirrored it, and the mirror's release (`mirror_release_on_rx_snr`) fires only
toward a coherent rung. `AdaptiveLink.mirror_release_within_robust` also releases when our fresh rx
SNR selects a robust rung shallower than the mirrored one.

Arms: `off` (coherent-only release, as before) and `on`; paired seeds 1..16. Scenarios: the standing
matrix (`default_scenarios`), the deep fades (`deep_fade_scenarios`), and deep robust cells
(-12/-10/-8/-5 dB 3 kB, -15 dB 60 B; robust control, `moderate`).

Falsifier, written 2026-10-12 before the run:
* no scenario's median goodput is >= 5% worse with the release;
* no invariant is violated;
* the -8 dB 3 kB cell delivers in >= 8 of 16 seeds with it (else the lock is not the binding cause).

    JOBS=10 python scripts/run_mirror_release_robust.py out.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import statistics as st  # noqa: E402
import sys  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
ARMS = ("off", "on")
SEEDS = range(1, 1 + int(os.environ.get("SEEDS", "16")))


def scenarios():
    from dataclasses import replace

    from arq import protosim as ps
    if os.environ.get("LEG") == "fades20k":
        # Informative leg: since rung 13 a 3 kB transfer at +6 dB completes before these fades
        # begin, so the main matrix's fades never form a lock to release. 20 kB straddles them.
        return [replace(s, name=s.name + "-20k", payload_bytes=20000, max_virtual_s=7200.0)
                for s in ps.deep_fade_scenarios()]
    if os.environ.get("LEG") == "deep":
        # Informative leg (2026-10-12): the depths only rung 5/6 reach, where one noisy
        # report could release the mirror into a rung that does not hold.
        return [ps.Scenario.static(f"static{snr:+.0f}-robust-{n}B", snr, robust_control=True,
                                   payload_bytes=n, max_virtual_s=10800.0, progress_window_s=1800.0)
                for snr in (-20.0, -18.0, -17.0, -15.0) for n in (60, 600)]
    out = list(ps.default_scenarios()) + list(ps.deep_fade_scenarios())
    for snr in (-12.0, -10.0, -8.0, -5.0):
        out.append(ps.Scenario.static(f"static{snr:+.0f}-robust-3k", snr, robust_control=True,
                                      payload_bytes=3000, max_virtual_s=7200.0,
                                      progress_window_s=1800.0))
    out.append(ps.Scenario.static("static-15-robust-60B", -15.0, robust_control=True,
                                  payload_bytes=60, max_virtual_s=7200.0, progress_window_s=1800.0))
    return out


def one(job):
    name, seed, arm = job
    import arq.protosim as ps
    import arq.wallclock_sim as wcs
    orig = wcs.build_stations

    def build(*a, **k):
        A, B = orig(*a, **k)
        for s in (A, B):
            s.link.mirror_release_within_robust = (arm == "on")
        return A, B
    wcs.build_stations = build
    ps._wcs.build_stations = build
    sc = next(s for s in scenarios() if s.name == name)
    r = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm, "goodput_bps": r.get("goodput_bps"),
            "complete": r.get("delivery_complete"), "t_delivered_s": r.get("t_delivered_s"),
            "invariants_ok": all(v["ok"] for v in r["invariants"].values()),
            "rungs_used": r.get("rungs_used")}


def main():
    names = [s.name for s in scenarios()]
    assert len(set(names)) == len(names), "scenario names must be unique"
    jobs = [(n, sd, a) for n in names for sd in SEEDS for a in ARMS]
    with Pool(int(os.environ.get("JOBS", "10")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    worse, bad_inv = [], [r for r in rows if not r["invariants_ok"]]
    print(f"{'scenario':<34}{'off':>9}{'on':>9}{'ratio':>8}{'done off/on':>14}")
    for n in names:
        d = {a: [r for r in rows if r["scenario"] == n and r["arm"] == a] for a in ARMS}
        m = {a: st.median([r["goodput_bps"] or 0.0 for r in d[a]]) for a in ARMS}
        rat = m["on"] / m["off"] if m["off"] else (float("inf") if m["on"] else 1.0)
        done = {a: sum(bool(r["complete"]) for r in d[a]) for a in ARMS}
        print(f"{n:<34}{m['off']:>9.2f}{m['on']:>9.2f}{rat:>8.3f}{done['off']:>8}/{done['on']:<5}")
        if rat <= 0.95:
            worse.append(n)
    if os.environ.get("LEG") in ("fades20k", "deep"):
        print(f"\n(informative) >= 5% worse: {worse or '-'}; invariant violations: {len(bad_inv)}")
        return
    d8 = sum(bool(r["complete"]) for r in rows
             if r["scenario"] == "static-8-robust-3k" and r["arm"] == "on")
    ok = not worse and not bad_inv and d8 >= 8
    print(f"\n>= 5% worse: {worse or '-'}; invariant violations: {len(bad_inv)}; "
          f"-8 dB 3 kB delivered {d8}/16 with the release -> {'passes' if ok else 'FIRES'}")


if __name__ == "__main__":
    main()
