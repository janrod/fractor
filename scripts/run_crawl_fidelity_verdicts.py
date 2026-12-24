#!/usr/bin/env python3
"""Re-run the standing crawl-touching protosim verdicts under the faithful receive window (instrument).

Every C1/S2/A7/hold verdict on the crawl rungs was measured with ``arq.wallclock_sim``'s robust
scheduler, which closes a window at the peer burst's end and hears any burst that starts before
the ceiling -- a receiver that always knows when a burst ends. The deployable's
``StreamingReceiver`` resolves a crawl window at its ceiling unless its energy tracker saw the
carrier, cuts what is still on the air there, and (where the decode plan is coherent) can skip a
crawl burst's preamble. ``WallClockSim(rx_window_model="tracker")`` models that
(``arq/rx_window_model.py``, calibrated by ``scripts/run_crawl_receive_fidelity.py``). This runs
the standing matrix, the deep fades and the vanish arms PAIRED (same scenario, same seed) under
both window models, in three configurations:

* ``shipped`` -- main as it stands: S2 at N=3 / extra=4, the 900 s time-bounded hold;
* ``s2_off``  -- S2 disabled (``fade_fallback_after_silent_windows = 0``), the S2 verdict's control;
* ``hold_off`` -- the hold disabled (``fade_hold_s = 0``), the hold verdict's control.

FALSIFIERS, written before this ran (``docs/bench_results/crawl_receive_fidelity_2026-09-28.md``):

* V_sign: if, under the tracker model, the sign of a shipped verdict's comparison flips (S2 on vs
  off, hold on vs off: completions, or completions tied and key-downs/virtual time), that verdict
  is re-opened.
* V_level: a shipped delivery figure (completions per scenario) that moves by a McNemar-
  significant margin (p < 0.05) between the two window models is re-stated, even if its sign holds.
* V_safety: any invariant violation (integrity / liveness / no_exception) that appears under the
  tracker model and not the ideal one is a finding by itself.

Evidence class: ``sim`` (protosim PER replay; the window model's constants are ``passband-sim``).
At most ``--jobs`` workers, BLAS pinned.

    python scripts/run_crawl_fidelity_verdicts.py --seeds 16 --jobs 3
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse  # noqa: E402
import json  # noqa: E402
import statistics  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

CONFIGS = ("shipped", "s2_off", "hold_off")
#: The models compared by default: the ideal scheduler (every published number), main BEFORE the
#: 2026-09-28 receiver fixes (``tracker-pre``, the table published that morning) and main after
#: them (``tracker``). ``--models`` overrides; every model is paired against the FIRST listed.
MODELS = ("ideal", "tracker-pre", "tracker")


def scenarios():
    from arq import protosim as ps
    return (ps.default_scenarios() + ps.deep_fade_scenarios() + ps.peer_vanishes_scenarios())


def one(job):
    name, seed, model, config = job
    from arq import protosim as ps
    from arq import wallclock_sim as wcs
    from arq.link import AdaptiveLink
    sc = {s.name: s for s in scenarios()}[name]
    box = {}
    orig_run, orig_init = wcs.WallClockSim.run, AdaptiveLink.__init__

    def run(self, *a, **k):
        box["sim"] = self
        return orig_run(self, *a, **k)

    def init_s2_off(self, *a, **kw):
        orig_init(self, *a, **kw)
        self._ctl.fade_fallback_after_silent_windows = 0

    wcs.WallClockSim.run = run
    if config == "s2_off":
        AdaptiveLink.__init__ = init_s2_off
    try:
        kw = {"fade_hold_s": 0.0} if config == "hold_off" else {}
        rec = ps.run_one(sc, seed, rx_window_model=model, **kw)
    finally:
        wcs.WallClockSim.run = orig_run
        AdaptiveLink.__init__ = orig_init
    sim = box.get("sim")
    air = (sum(float(ev.detail.get("airtime_s", 0.0)) for ev in sim.timeline if ev.kind == "tx")
           if sim is not None else float("nan"))
    lift = ps.fade_lift_s(sc)
    td = rec.get("t_delivered_s")
    return {"scenario": name, "seed": seed, "model": model, "config": config,
            "complete": bool(rec["delivery_complete"]), "t_delivered_s": td,
            "during": bool(rec["delivery_complete"] and lift is not None and td is not None
                           and td < lift),
            "keydowns": rec["keydowns"], "virtual_s": rec["elapsed_virtual_s"],
            "airtime_s": round(air, 3), "goodput_bps": rec["goodput_bps"],
            "delivered_bytes": rec["delivered_bytes"], "terminated": rec["terminated"],
            "gave_up": rec["gave_up"], "rungs_used": rec["rungs_used"],
            "violations": [k for k, v in rec["invariants"].items() if not v["ok"]],
            "rx_window": rec.get("rx_window"), "exception": rec.get("exception")}


def mcnemar_p(b: int, c: int) -> float:
    from scipy.stats import binomtest
    n = b + c
    return 1.0 if n == 0 else float(binomtest(b, n, 0.5).pvalue)


def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else float("nan")


def report(rows: list, models=None) -> None:
    idx = {(r["scenario"], r["seed"], r["model"], r["config"]): r for r in rows}
    names = list(dict.fromkeys(r["scenario"] for r in rows))
    seeds = sorted({r["seed"] for r in rows})
    configs = [c for c in CONFIGS if any(r["config"] == c for r in rows)]
    models = list(models or dict.fromkeys(r["model"] for r in rows))
    base = models[0]
    print("evidence: sim (protosim replay); window-model constants passband-sim")
    print(f"{'scenario':<34}{'config':<10}{'model':<12}{'complete':>9}{'during':>7}{'keyd':>7}"
          f"{'virt s':>8}{'air s':>8}{'t_deliv med':>12}  viol")
    for name in names:
        for cfg in configs:
            for m in models:
                g = [idx[(name, s, m, cfg)] for s in seeds if (name, s, m, cfg) in idx]
                if not g:
                    continue
                viol = sorted({f"{v}@{r['seed']}" for r in g for v in r["violations"]})
                print(f"{name:<34}{cfg:<10}{m:<12}{sum(r['complete'] for r in g):>5}/{len(g):<3}"
                      f"{sum(r['during'] for r in g):>7}{statistics.mean(r['keydowns'] for r in g):>7.1f}"
                      f"{statistics.mean(r['virtual_s'] for r in g):>8.0f}"
                      f"{statistics.mean(r['airtime_s'] for r in g):>8.0f}"
                      f"{med([r['t_delivered_s'] for r in g]):>12.0f}  "
                      f"{','.join(viol[:4]) if viol else 'clean'}")
            # paired: every model against the first listed, same config
            for m in models[1:]:
                pr = [(idx[(name, s, base, cfg)], idx[(name, s, m, cfg)]) for s in seeds
                      if (name, s, base, cfg) in idx and (name, s, m, cfg) in idx]
                if not pr:
                    continue
                b = sum(i["complete"] and not t["complete"] for i, t in pr)
                c = sum(t["complete"] and not i["complete"] for i, t in pr)
                both = [(i, t) for i, t in pr if i["complete"] and t["complete"]]
                ratio = (med([t["t_delivered_s"] / i["t_delivered_s"] for i, t in both
                              if i["t_delivered_s"]]) if both else float("nan"))
                print(f"{'':<34}{cfg:<10}{'paired':<12} {base}-only {b}, {m}-only {c}, "
                      f"McNemar p={mcnemar_p(b, c):.3g}; t_delivered {m}/{base} median "
                      f"{ratio:.2f} over {len(both)} both-complete seeds")
        print()
    # verdict signs
    print("VERDICT SIGNS (completions; tie -> median t_delivered, lower is better)")
    for name in names:
        for ctl in ("s2_off", "hold_off"):
            if ctl not in configs:
                continue
            line = []
            for m in models:
                on = [idx[(name, s, m, "shipped")] for s in seeds if (name, s, m, "shipped") in idx]
                off = [idx[(name, s, m, ctl)] for s in seeds if (name, s, m, ctl) in idx]
                if not on or not off:
                    continue
                d = sum(r["complete"] for r in on) - sum(r["complete"] for r in off)
                if d == 0:
                    tm = med([r["t_delivered_s"] for r in on]) - med([r["t_delivered_s"] for r in off])
                    sign = "tie" if not tm == tm or abs(tm) < 1e-9 else ("+" if tm < 0 else "-")
                    line.append(f"{m}: {sum(r['complete'] for r in on)}v{sum(r['complete'] for r in off)} "
                                f"({sign} on time {tm:+.0f} s)")
                else:
                    line.append(f"{m}: {sum(r['complete'] for r in on)}v{sum(r['complete'] for r in off)} "
                                f"({'+' if d > 0 else '-'})")
            print(f"  {name:<34} shipped vs {ctl:<9} " + " | ".join(line))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--configs", default=",".join(CONFIGS))
    ap.add_argument("--models", default=",".join(MODELS),
                    help="rx window models, paired against the first (arq.rx_window_model)")
    ap.add_argument("--scenario", action="append", default=None)
    ap.add_argument("--out", default="results/crawl_fidelity_verdicts.json")
    ap.add_argument("--report", action="store_true", help="print the report of --out and exit")
    args = ap.parse_args(argv)
    out = Path(args.out)
    models = args.models.split(",")
    if args.report:
        report(json.loads(out.read_text()), models)
        return 0
    names = [s.name for s in scenarios() if not args.scenario or s.name in args.scenario]
    jobs = [(n, s, m, c) for n in names for c in args.configs.split(",") for s in range(args.seeds)
            for m in models]
    if args.jobs > 1:
        import multiprocessing as mp
        with mp.get_context("spawn").Pool(args.jobs, maxtasksperchild=64) as pool:
            rows = list(pool.imap_unordered(one, jobs, chunksize=2))
    else:
        rows = [one(j) for j in jobs]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    report(rows, models)
    print(f"rows -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
