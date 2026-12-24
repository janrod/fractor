#!/usr/bin/env python3
"""BACKLOG P-mid, the session-level falsifier: does the new mid rung deliver more, end to end?

A rung that wins its FER surface can still lose a session: control and acknowledgements ride
the anchor (rung 3), whose floor sits above the new rung's, and selection has to find it. So the
rung is judged where the deployable lives -- ``arq.protosim``, the real ``TurnSession`` over
``AdaptiveLink`` with the station's wiring, the PHY replaced by the measured station-chain rows
(``fer_source="chain"``), the detected ACK on (``ack_model="protocol"``, its fate drawn from the
route rung's FER: conservative), robust establishment on and bursts of 16 (the station defaults).

Arms, paired seed for seed on the same static channel: ``with`` = every session rung,
``without`` = the same minus the new rung. Evidence class of every number: ``sim``.

    python scripts/run_p_mid_session_ab.py --jobs 6
    python scripts/run_p_mid_session_ab.py --report
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from arq.phy import session_rungs  # noqa: E402
from arq.protosim import Scenario, run_one  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402

DEFAULT_OUT = _REPO / "results" / "p_mid_session_ab.jsonl"
SNRS = (-5.0, -4.0, -3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0)
#: Doppler as the station's tracker reports it per channel (`moderate` 0.5 Hz, `good` 0.1 Hz), and
#: unknown (a session with no coherent decode yet prices coherent rungs on their floors only).
CHANNEL_DOPPLER = {"moderate": 0.5, "good": 0.1}


def new_rung() -> int:
    """The rung under test: the P-mid rung, found by name so the script survives a renumber."""
    return next(i for i, p in enumerate(DEFAULT_LADDER) if p.name.startswith("turbo-bpsk-nr"))


def scenario(snr: float, doppler, arm: str, channel: str = "moderate") -> Scenario:
    rungs = tuple(r for r in session_rungs() if arm == "with" or r != new_rung())
    return Scenario.static(f"{channel}{snr:+.0f}-d{doppler}-{arm}", snr,
                           surface_channel=channel, fer_source="chain",
                           ack_model="protocol", robust_control=True, max_burst=16,
                           payload_bytes=3000, rungs=rungs, doppler=doppler,
                           max_virtual_s=3600.0)


def _task(t: dict) -> dict:
    rec = run_one(scenario(t["snr"], t["doppler"], t["arm"], t["channel"]), t["seed"])
    keep = ("goodput_bps", "delivery_complete", "bit_exact", "elapsed_virtual_s",
            "t_delivered_s", "rungs_used", "retransmits", "detected_acks", "gave_up",
            "fer_sources")
    return {**t, **{k: rec.get(k) for k in keep}}


MATRIX_OUT = _REPO / "results" / "p_mid_matrix.jsonl"


def matrix_scenarios() -> list[Scenario]:
    """Protosim's whole scenario set: the one `run_protosim.py run --all` sweeps."""
    from arq import protosim as ps
    return (ps.default_scenarios() + ps.c1_scenarios() + ps.deep_fade_scenarios()
            + ps.fade_duration_scenarios() + ps.peer_vanishes_scenarios())


def _matrix_task(t: dict) -> dict:
    """One scenario, one seed, one arm: ``with`` is the scenario as shipped (its own rungs, or the
    whole session ladder), ``without`` the same with rung 10 taken off it."""
    from dataclasses import replace
    sc = next(x for x in matrix_scenarios() if x.name == t["scenario"])
    if t["arm"] == "without":
        base = sc.rungs if sc.rungs else tuple(session_rungs())
        sc = replace(sc, rungs=tuple(r for r in base if r != new_rung()))
    rec = run_one(sc, t["seed"])
    viol = sorted(k for k, v in rec["invariants"].items() if not v["ok"])
    return {**t, "goodput_bps": rec["goodput_bps"], "delivery_complete": rec["delivery_complete"],
            "bit_exact": rec["bit_exact"], "rungs_used": rec["rungs_used"], "violations": viol}


def matrix_report(recs: list[dict]) -> None:
    from scipy.stats import wilcoxon

    print(f"protosim scenario matrix, rung {new_rung()} on vs off; evidence: sim")
    print(f"{'scenario':34s} {'with':>8s} {'without':>8s} {'ratio':>6s}  complete  used-22  p     viol")
    for name in [x.name for x in matrix_scenarios()]:
        w = {r["seed"]: r for r in recs if r["scenario"] == name and r["arm"] == "with"}
        o = {r["seed"]: r for r in recs if r["scenario"] == name and r["arm"] == "without"}
        seeds = sorted(set(w) & set(o))
        if not seeds:
            continue
        gw = np.array([w[k]["goodput_bps"] for k in seeds])
        go = np.array([o[k]["goodput_bps"] for k in seeds])
        p = wilcoxon(gw, go).pvalue if np.any(gw != go) else 1.0
        cw = sum(w[k]["delivery_complete"] for k in seeds)
        co = sum(o[k]["delivery_complete"] for k in seeds)
        used = sum(new_rung() in (w[k]["rungs_used"] or []) for k in seeds)
        vw = sum(bool(w[k]["violations"]) for k in seeds)
        vo = sum(bool(o[k]["violations"]) for k in seeds)
        ratio = gw.mean() / go.mean() if go.mean() > 0 else float("nan")
        print(f"{name:34s} {gw.mean():8.1f} {go.mean():8.1f} {ratio:6.2f}  {cw:2d}/{co:2d}     "
              f"{used:2d}/{len(seeds):2d}  {p:5.2g}  {vw}/{vo}")


def _load(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def report(recs: list[dict], channel: str = "moderate") -> None:
    from scipy.stats import wilcoxon

    recs = [r for r in recs if r.get("channel", "moderate") == channel]
    dopplers = (CHANNEL_DOPPLER[channel], None)

    print(f"new rung {new_rung()} ({DEFAULT_LADDER[new_rung()].name}), {channel}; evidence: sim")
    print("doppler  SNR   with bps  without bps  ratio   complete w/wo   used-new  wilcoxon p")
    for d in dopplers:
        for s in SNRS:
            w = {r["seed"]: r for r in recs if r["arm"] == "with" and r["snr"] == s
                 and r["doppler"] == d}
            o = {r["seed"]: r for r in recs if r["arm"] == "without" and r["snr"] == s
                 and r["doppler"] == d}
            seeds = sorted(set(w) & set(o))
            if not seeds:
                continue
            gw = np.array([w[k]["goodput_bps"] for k in seeds])
            go = np.array([o[k]["goodput_bps"] for k in seeds])
            cw = sum(w[k]["delivery_complete"] for k in seeds)
            co = sum(o[k]["delivery_complete"] for k in seeds)
            used = sum(new_rung() in (w[k]["rungs_used"] or []) for k in seeds)
            p = wilcoxon(gw, go).pvalue if np.any(gw != go) else 1.0
            ratio = gw.mean() / go.mean() if go.mean() > 0 else float("inf")
            print(f"{str(d):7s} {s:+4.0f}  {gw.mean():9.1f}  {go.mean():11.1f}  {ratio:5.2f}x"
                  f"   {cw:2d}/{co:2d} of {len(seeds):2d}   {used:2d}/{len(seeds):2d}"
                  f"   {p:9.2g}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--channel", default="moderate", choices=sorted(CHANNEL_DOPPLER))
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--matrix", action="store_true",
                    help="protosim's whole scenario set, rung 10 on vs off (M1)")
    args = ap.parse_args(argv)
    if args.matrix:
        recs = _load(MATRIX_OUT)
        if args.report:
            matrix_report(recs)
            return 0
        done = {(r["scenario"], r["arm"], r["seed"]) for r in recs}
        tasks = [{"scenario": sc.name, "arm": a, "seed": 1 + i}
                 for sc in matrix_scenarios() for a in ("with", "without")
                 for i in range(args.seeds) if (sc.name, a, 1 + i) not in done]
        print(f"{len(tasks)} matrix runs", flush=True)
        MATRIX_OUT.parent.mkdir(parents=True, exist_ok=True)
        with mp.Pool(args.jobs, maxtasksperchild=8) as pool, open(MATRIX_OUT, "a") as fh:
            for i, r in enumerate(pool.imap_unordered(_matrix_task, tasks), 1):
                fh.write(json.dumps(r) + "\n")
                fh.flush()
                if i % 20 == 0:
                    print(f"[{i}/{len(tasks)}]", flush=True)
        matrix_report(_load(MATRIX_OUT))
        return 0
    out = Path(args.out)
    recs = _load(out)
    if args.report:
        report(recs, args.channel)
        return 0
    ch = args.channel
    done = {(r.get("channel", "moderate"), r["arm"], r["snr"], r["doppler"], r["seed"]) for r in recs}
    tasks = [{"channel": ch, "arm": a, "snr": s, "doppler": d, "seed": 1000 + i}
             for d in (CHANNEL_DOPPLER[ch], None) for s in SNRS for a in ("with", "without")
             for i in range(args.seeds) if (ch, a, s, d, 1000 + i) not in done]
    print(f"{len(tasks)} sessions to run; new rung {new_rung()}", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    with mp.Pool(args.jobs, maxtasksperchild=8) as pool, open(out, "a") as fh:
        for i, r in enumerate(pool.imap_unordered(_task, tasks), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            if i % 20 == 0:
                print(f"[{i}/{len(tasks)}]", flush=True)
    report(_load(out), ch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
