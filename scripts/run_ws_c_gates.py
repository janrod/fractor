#!/usr/bin/env python3
"""Re-measure the WS-C fade verdicts under the 2026-09-28 pricing, at both SNR timings (``sim``).

``docs/bench_results/ws_c_gates_2026-09-28.md``. Owner gates 4, 5 and 6 of 2026-09-28
(``docs/devlog.md`` "Owner gates taken 2026-09-28"):

* **4** -- the selector prices rung 3 on its station-chain row
  (:data:`arq.rate_control.DEFAULT_SELECTOR_SURFACE` = ``"shipped+rung8"``);
* **5** -- a burst-priced (coherent) rung's goodput is charged the end-of-turn frame and the ACK,
  ``x (1 - FER)**2`` (:meth:`arq.airtime.CostModel.turn_goodput_bps`);
* **6** -- protosim's per-frame SNR timing (``Scenario.snr_timing = "frame"``) becomes the
  default, but only after the fade verdicts are re-measured on it. If a shipped verdict changes
  sign between the two timings, the default does not flip and the owner gate re-opens.

The verdicts (each the paired ship-vs-knob delta, knob installed in the worker):

* ``s2off``    -- C1 S2 off (N = 0; with it short control and the hold go inert);
* ``shortoff`` -- A7 (a) short control off. In the current tree this is ALSO the anchor-pin
  verdict: short control is the implementation of "control does not stay pinned to the anchor
  while a fallback is armed", so turning it off pins lean control back on rung 3 (the knob the
  repricing package called "the anchor-pin verdict");
* ``holdoff``  -- the 900 s time-bounded hold off (``fade_hold_s = 0``).

Arms. The pricing only acts when the Doppler is KNOWN (``rate_control._channel_for``), so:

* ``Dm-Wc`` -- Doppler 0.5 Hz (``moderate``), FER truth = the station-chain rows. The primary arm:
  the deployable knows its Doppler after its first coherent decode, and the chain rows are the
  receiver it runs.
* ``Dm-Wg`` -- Doppler 0.5 Hz, FER truth = the genie surface (rung 3 on its 0.5 dB cliff).
* ``D0-Wg`` -- Doppler unknown, genie truth: the arm every earlier WS-C verdict was measured on.
  Pricing is inert here; it is the continuity control.

``--pricing old`` re-installs the pre-gate pricing (``"shipped"`` surface, no end-of-turn/ACK
charge) in the worker, to report what gates 4+5 moved with knob ``ship``.

Falsifiers, written before the sweep:

* **G6.** A verdict changes sign between ``keydown`` and ``frame`` timing if, on some scenario of
  the standard matrix or a fade arm, the paired ship-vs-knob goodput delta is significant (sign
  test p < 0.05) in opposite directions under the two timings, or completions differ by >= 2 in
  opposite directions. Prediction: no sign change (the known-Doppler doc found the timing moved
  the arms' levels, not the knobs' directions).
* **G45.** Under frame timing, final pricing against old must not lose any scenario at
  p < 0.05 with ratio < 0.95 on ``Dm-Wc``. If it does, say where.
* **P0.** On ``D0-Wg`` final and old pricing must be IDENTICAL on every (scenario, seed).

Pin BLAS threads; at most 3 worker processes.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import json
import math
import multiprocessing as mp
import sys
import time
from dataclasses import replace
from pathlib import Path

import numpy as np

_REPO = Path(__file__).resolve().parents[1]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

KNOBS = ("ship", "s2off", "shortoff", "holdoff")
TIMINGS = ("keydown", "frame")
#: label -> (doppler, surface_channel, fer_source)
ARMS = {
    "Dm-Wc": (0.5, "moderate", "chain"),
    "Dm-Wg": (0.5, "moderate", "shipped"),
    "D0-Wg": (None, "moderate", "shipped"),
}


def _apply_pricing(pricing: str):
    """``final`` = the tree as it is; ``old`` = the pre-gate-4/5 selector."""
    from arq import protosim as ps
    from arq.rate_control import RateController
    if pricing == "final":
        return lambda: None
    if pricing not in ("old", "g4only"):   # g4only: gate 4 kept, gate 5 undone
        raise ValueError(pricing)
    orig_gp = RateController.goodput_bps
    orig_build = ps._wcs.build_stations

    def goodput_bps(self, p, snr4k_db, channel):
        fer = self._fer(p, snr4k_db, channel)
        if fer is None:
            fer = 0.0 if snr4k_db >= p.snr_floor_db + self.margin_db else 1.0
        k = p.block_bits or self.cost.k
        if p.frame_airtime_s is not None:
            got = self.cost.keydown_goodput_bps(p.frame_airtime_s, fer, k)
        else:
            got = self.cost.goodput_bps(p.info_bps, self.burst_frames, fer, k)
        if self.pricing == "block":
            return got
        from arq.airtime import priced_bits
        return got * priced_bits(k, self.pricing) / k

    RateController.goodput_bps = goodput_bps

    def undo():
        RateController.goodput_bps = orig_gp
        ps._wcs.build_stations = orig_build
    return undo


def _apply_knob(knob: str):
    from arq import protosim as ps
    from arq.link import AdaptiveLink
    if knob in ("ship", "holdoff"):
        return lambda: None
    if knob == "s2off":
        orig = ps._wcs.build_stations

        def build(*a, **k):
            A, B = orig(*a, **k)
            for st in (A, B):
                st.link._ctl.fade_fallback_after_silent_windows = 0
            return A, B
        ps._wcs.build_stations = build

        def undo():
            ps._wcs.build_stations = orig
        return undo
    if knob == "shortoff":
        tx = AdaptiveLink.__dict__["_short_control_tx"]
        rx = AdaptiveLink.__dict__["_short_control_rx"]
        AdaptiveLink._short_control_tx = property(lambda self: False)
        AdaptiveLink._short_control_rx = property(lambda self: False)

        def undo():
            AdaptiveLink._short_control_tx = tx
            AdaptiveLink._short_control_rx = rx
        return undo
    raise ValueError(knob)


def _job(job: tuple) -> dict:
    from arq import protosim as ps
    from arq import wallclock_sim as wcs

    arm, pricing, timing, knob, sc_dict, seed = job
    sc = ps.Scenario.from_dict(sc_dict)
    undo_p = _apply_pricing(pricing)
    undo_k = _apply_knob(knob)
    try:
        hold = 0.0 if knob == "holdoff" else wcs.DEFAULT_FADE_HOLD_S
        rec = ps.run_one(sc, int(seed), fade_hold_s=hold)
    finally:
        undo_k()
        undo_p()
    keep = ("scenario", "seed", "delivery_complete", "goodput_bps", "keydowns",
            "t_delivered_s", "elapsed_virtual_s", "delivered_bytes", "exception", "gave_up")
    out = {k: rec.get(k) for k in keep}
    out["violations"] = [n for n in ps.INVARIANTS if not rec["invariants"][n]["ok"]]
    out.update(arm=arm, pricing=pricing, timing=timing, knob=knob)
    rk: dict[str, int] = {}
    for hist in rec["rung_history"].values():
        for _t, rung, _n in hist:
            rk[str(int(rung))] = rk.get(str(int(rung)), 0) + 1
    out["rung_keydowns"] = rk
    return out


def sign_p(w: int, l: int) -> float:
    n = w + l
    if n == 0:
        return 1.0
    k = min(w, l)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def paired(base: list[dict], other: list[dict]) -> dict:
    """``other`` against ``base`` per scenario, paired by seed."""
    bi = {(r["scenario"], r["seed"]): r for r in base}
    oi = {(r["scenario"], r["seed"]): r for r in other}
    res = {}
    for sc in sorted({k[0] for k in bi}):
        keys = sorted(k for k in bi if k[0] == sc and k in oi)
        if not keys:
            continue
        g0 = np.array([bi[k]["goodput_bps"] for k in keys], float)
        g1 = np.array([oi[k]["goodput_bps"] for k in keys], float)
        c0 = sum(bool(bi[k]["delivery_complete"]) for k in keys)
        c1 = sum(bool(oi[k]["delivery_complete"]) for k in keys)
        w, l = int(np.sum(g1 > g0 + 1e-9)), int(np.sum(g1 < g0 - 1e-9))
        res[sc] = {"n": len(keys), "compl": (c0, c1),
                   "gp": (round(float(g0.mean()), 2), round(float(g1.mean()), 2)),
                   "ratio": (round(float(g1.mean() / g0.mean()), 3) if g0.mean() > 0 else None),
                   "wl": (w, l), "p": sign_p(w, l),
                   "kd": (round(float(np.mean([bi[k]["keydowns"] for k in keys])), 1),
                          round(float(np.mean([oi[k]["keydowns"] for k in keys])), 1)),
                   "viol": (sum(bool(bi[k]["violations"]) for k in keys),
                            sum(bool(oi[k]["violations"]) for k in keys)),
                   "identical": all(bi[k]["goodput_bps"] == oi[k]["goodput_bps"]
                                    and bi[k]["keydowns"] == oi[k]["keydowns"] for k in keys)}
    return res


def _sel(recs, **kw):
    return [r for r in recs if all(r[k] == v for k, v in kw.items())]


def _direction(v: dict) -> int:
    """+1 ship better, -1 knob better, 0 not significant (the G6 rule, from ship's side)."""
    c0, c1 = v["compl"]
    w, l = v["wl"]              # computed as knob against ship: w = knob wins
    if v["p"] < 0.05:
        return -1 if w > l else 1
    if abs(c0 - c1) >= 2:
        return 1 if c0 > c1 else -1
    return 0


def report(recs: list[dict]) -> dict:
    out: dict = {"verdicts": {}, "pricing": {}, "flips": []}
    arms = [a for a in ARMS if _sel(recs, arm=a)]
    print("\n== WS-C verdicts, final pricing: ship vs knob (compl ship/knob, ratio ship/knob, "
          "W/L for ship, sign p)")
    for arm in arms:
        for knob in KNOBS[1:]:
            for timing in TIMINGS:
                ship = _sel(recs, arm=arm, pricing="final", timing=timing, knob="ship")
                kn = _sel(recs, arm=arm, pricing="final", timing=timing, knob=knob)
                if not ship or not kn:
                    continue
                res = paired(ship, kn)
                out["verdicts"][f"{arm}|{knob}|{timing}"] = res
        for knob in KNOBS[1:]:
            k_res = out["verdicts"].get(f"{arm}|{knob}|keydown")
            f_res = out["verdicts"].get(f"{arm}|{knob}|frame")
            if not k_res or not f_res:
                continue
            print(f"\n-- {arm}  ship vs {knob}:  keydown timing  ||  frame timing")
            for sc in k_res:
                a, b = k_res[sc], f_res.get(sc)
                if b is None:
                    continue
                inv = lambda v: (round(1 / v["ratio"], 3) if v["ratio"] else None)  # noqa: E731
                da, db = _direction(a), _direction(b)
                flip = da != 0 and db != 0 and da != db
                if flip:
                    out["flips"].append({"arm": arm, "knob": knob, "scenario": sc,
                                         "keydown": a, "frame": b})
                print(f"  {sc:22s} {a['compl'][0]:2d}/{a['compl'][1]:<2d} {str(inv(a)):>6} "
                      f"{a['wl'][1]:2d}/{a['wl'][0]:<2d} p{a['p']:.2g} [{'+-0'[[1, -1, 0].index(da)]}]"
                      f"  ||  {b['compl'][0]:2d}/{b['compl'][1]:<2d} {str(inv(b)):>6} "
                      f"{b['wl'][1]:2d}/{b['wl'][0]:<2d} p{b['p']:.2g} [{'+-0'[[1, -1, 0].index(db)]}]"
                      f"{'   <-- SIGN FLIP' if flip else ''}")
    print("\n== gates 4+5: final pricing / old pricing, knob ship")
    for arm in arms:
        for timing in TIMINGS:
            old = _sel(recs, arm=arm, pricing="old", timing=timing, knob="ship")
            new = _sel(recs, arm=arm, pricing="final", timing=timing, knob="ship")
            if not old or not new:
                continue
            res = paired(old, new)
            out["pricing"][f"{arm}|{timing}"] = res
            print(f"\n-- {arm} {timing}")
            for sc, v in res.items():
                print(f"  {sc:22s} {v['compl'][0]:2d}/{v['compl'][1]:<2d} {str(v['ratio']):>6} "
                      f"{v['wl'][0]:2d}/{v['wl'][1]:<2d} (p {v['p']:.2g}) kd {v['kd'][0]}/{v['kd'][1]}"
                      f" viol {v['viol'][0]}/{v['viol'][1]}{'  IDENTICAL' if v['identical'] else ''}")
    print("\n== timing: frame / keydown, final pricing, knob ship")
    out["timing"] = {}
    for arm in arms:
        k = _sel(recs, arm=arm, pricing="final", timing="keydown", knob="ship")
        f = _sel(recs, arm=arm, pricing="final", timing="frame", knob="ship")
        if not k or not f:
            continue
        res = paired(k, f)
        out["timing"][arm] = res
        print(f"\n-- {arm}")
        for sc, v in res.items():
            print(f"  {sc:22s} {v['compl'][0]:2d}/{v['compl'][1]:<2d} {str(v['ratio']):>6} "
                  f"{v['wl'][0]:2d}/{v['wl'][1]:<2d} (p {v['p']:.2g}) kd {v['kd'][0]}/{v['kd'][1]}"
                  f"{'  IDENTICAL' if v['identical'] else ''}")
    viol = sum(bool(r["violations"]) for r in recs)
    exc = sum(bool(r["exception"]) for r in recs)
    print(f"\ninvariant violations: {viol} of {len(recs)} runs; exceptions: {exc}")
    print(f"sign flips (G6): {len(out['flips'])}")
    for fl in out["flips"]:
        print(f"  FLIP {fl['arm']} {fl['knob']} {fl['scenario']}")
    out["violations"], out["exceptions"], out["runs"] = viol, exc, len(recs)
    return out


def main(argv=None) -> int:
    from arq import protosim as ps
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seeds", type=int, default=24)
    ap.add_argument("--seed0", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--knobs", default=",".join(KNOBS))
    ap.add_argument("--timings", default=",".join(TIMINGS))
    ap.add_argument("--pricings", default="final,old",
                    help="old runs knob=ship only (the gates-4+5 contrast)")
    ap.add_argument("--scenarios", default=None, help="comma-separated names (default all)")
    ap.add_argument("--out", default=str(_REPO / "results" / "ws_c_gates.json"))
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args(argv)
    out = Path(args.out)
    if args.report_only:
        recs = json.loads(out.read_text())["runs"]
        report(recs)
        return 0
    scenarios = ps.default_scenarios() + ps.deep_fade_scenarios()
    if args.scenarios:
        want = set(args.scenarios.split(","))
        scenarios = [s for s in scenarios if s.name in want]
    seeds = list(range(args.seed0, args.seed0 + args.seeds))
    jobs = []
    for arm in args.arms.split(","):
        dop, chan, world = ARMS[arm]
        for pricing in args.pricings.split(","):
            for timing in args.timings.split(","):
                for knob in args.knobs.split(","):
                    if pricing != "final" and knob != "ship":
                        continue
                    for sc in scenarios:
                        # "old" = BOTH gates undone: the genie-only surface (gate 4) here, and
                        # the selective-repeat goodput (gate 5) in `_apply_pricing`.
                        surf = "shipped" if pricing == "old" else sc.selector_surface
                        s = replace(sc, doppler=dop, surface_channel=chan, fer_source=world,
                                    snr_timing=timing, selector_surface=surf)
                        for seed in seeds:
                            jobs.append((arm, pricing, timing, knob, s.to_dict(), seed))
    nj = min(args.jobs, 3)
    print(f"{len(jobs)} runs, jobs={nj}", flush=True)
    t0 = time.time()
    recs: list[dict] = []
    with mp.Pool(nj, maxtasksperchild=100) as pool:
        for i, r in enumerate(pool.imap_unordered(_job, jobs, chunksize=4), 1):
            recs.append(r)
            if i % 200 == 0 or i == len(jobs):
                print(f"  [{i}/{len(jobs)} {time.time() - t0:6.0f}s]", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"evidence": "sim", "git": ps._git_rev(), "seeds": seeds,
                               "runs": recs}))
    print(f"wrote {out}")
    summary = report(recs)
    out.with_name(out.stem + "_summary.json").write_text(json.dumps(summary, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
