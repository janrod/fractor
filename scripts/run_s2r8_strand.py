#!/usr/bin/env python3
"""BACKLOG S2-r8: the S2 mirror release lands on a stale report (`s2r8_strand_2026-10-16.md`). `sim`.

On the standing matrix's 20 kB fade to -6 dB, seed 8 strands: each end's mirror of the other's robust
rung is released toward a shallower robust rung, the release returns *no mirror*, and ``tx_rung`` falls
back to the peer's report, which a deaf peer left stale on a coherent rung.
``AdaptiveLink.mirror_release_to_measured`` mirrors the rung the measurement selected instead.

Arms (paired seeds): ``shipped`` (the flag off, today's tree) and ``fix`` (on). Legs, the release's
own (`run_mirror_release_robust.scenarios`, selected by ``LEG``): the main matrix (default), ``deep``
and ``fades20k``; plus ``LEG=strand``, the -6 dB fade alone.

Falsifier (record, written before the run): the -6 dB fade delivers 16/16 with the fix; on the main
matrix no scenario's median goodput falls more than 5% below shipped and none completes fewer;
zero invariant or integrity failures.

    LEG=strand JOBS=8 python scripts/run_s2r8_strand.py results/s2r8/strand.json
    JOBS=8 python scripts/run_s2r8_strand.py results/s2r8/main.json
    python scripts/run_s2r8_strand.py --trace 8 [fix]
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
ARMS = ("shipped", "fix")
SEEDS = range(1, 1 + int(os.environ.get("SEEDS", "16")))
STRAND = "fade+6-to--6@10s"


def scenarios():
    from arq import protosim as ps
    if os.environ.get("LEG") == "strand":
        return [s for s in ps.default_scenarios() if s.name == STRAND]
    import run_mirror_release_robust as mr
    return mr.scenarios()


def _install(arm: str) -> None:
    import arq.protosim as ps
    import arq.wallclock_sim as wcs
    orig = wcs.build_stations

    def build(*a, **k):
        A, B = orig(*a, **k)
        for s in (A, B):
            s.link.mirror_release_to_measured = (arm == "fix")
        return A, B
    wcs.build_stations = build
    ps._wcs.build_stations = build


def one(job):
    name, seed, arm = job
    import arq.protosim as ps
    _install(arm)
    sc = next(s for s in scenarios() if s.name == name)
    r = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm, "goodput_bps": r.get("goodput_bps"),
            "complete": r.get("delivery_complete"), "bit_exact": r.get("bit_exact"),
            "invariants_ok": all(v["ok"] for v in r["invariants"].values()),
            "elapsed_s": r.get("elapsed_virtual_s")}


def trace(seed: int, arm: str) -> None:
    """One seed, window by window: who keyed what, and what each end's S2 state was."""
    import arq.protosim as ps
    import arq.wallclock_sim as w
    _install(arm)
    box: dict = {"rows": []}
    orig = w.WallClockSim.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        box["sim"] = self
        for stn in (a[0], a[1]):
            inner = stn.receive_and_advance

            def wrapped(capture, listen_s, stn=stn, inner=inner):
                L = stn.link
                plan = L.rx_pass_plan(False)
                out = inner(capture, listen_s)
                box["rows"].append((float(getattr(self, "_now", 0.0)), "RX", stn.name, out[1],
                                    stn.sess.state.name, L.tx_rung, plan, L._consecutive_silent,
                                    L.fade_fallback_rung, L._peer_fade_mirror(), L._peer_tx_rung,
                                    [f.type.name for f in out[0].frames][:2]))
                return out
            stn.receive_and_advance = wrapped
    w.WallClockSim.__init__ = init
    sc = next(s for s in ps.default_scenarios() if s.name == STRAND)
    r = ps.run_one(sc, seed)
    keys = [(e.t, "KEY", e.station, e.detail.get("rung"), e.detail.get("frames"))
            for e in box["sim"].timeline if e.kind == "key-up"]
    for row in sorted(keys + box["rows"], key=lambda x: x[0]):
        if row[1] == "KEY":
            print(f"{row[0]:8.1f} KEY {row[2]:<9} rung {row[3]:>2} {row[4][0]} x{len(row[4])}")
        else:
            t, _, name, heard, state, tx, plan, sil, fb, mir, ptx, nxt = row
            print(f"{t:8.1f} RX  {name:<9} heard={heard} {state:<10} tx={tx} plan={plan} sil={sil} "
                  f"fb={fb} mirror={mir} peer_tx={ptx} next={nxt}")
    print(f"complete={r['delivery_complete']} goodput={r.get('goodput_bps')} "
          f"t={r.get('elapsed_virtual_s')}")


def main() -> int:
    if sys.argv[1] == "--trace":
        trace(int(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "shipped")
        return 0
    names = [s.name for s in scenarios()]
    jobs = [(n, sd, a) for n in names for sd in SEEDS for a in ARMS]
    with Pool(int(os.environ.get("JOBS", "8")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    print(f"{'scenario':<30}{'shipped':>10}{'fix':>10}{'ratio':>8}{'done':>9}")
    worst, fewer = [], []
    for n in names:
        d = {a: [r for r in rows if r["scenario"] == n and r["arm"] == a] for a in ARMS}
        m = {a: st.median([r["goodput_bps"] or 0.0 for r in d[a]]) for a in ARMS}
        c = {a: sum(bool(r["complete"]) for r in d[a]) for a in ARMS}
        rat = m["fix"] / m["shipped"] if m["shipped"] else (float("inf") if m["fix"] else 1.0)
        print(f"{n:<30}{m['shipped']:>10.1f}{m['fix']:>10.1f}{rat:>8.3f}{c['shipped']:>5}/{c['fix']}")
        if rat < 0.95:
            worst.append(n)
        if c["fix"] < c["shipped"]:
            fewer.append(n)
    bad = sum(not r["invariants_ok"] or (r["bit_exact"] is False and r["complete"]) for r in rows)
    print(f"\nbelow 0.95x: {worst or '-'}; fewer completions: {fewer or '-'}; "
          f"invariant/integrity failures: {bad}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
