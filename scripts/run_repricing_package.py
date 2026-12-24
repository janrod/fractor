#!/usr/bin/env python3
"""The WS-C repricing decision package: what changes if the SELECTOR prices on the chain column?

INSTRUMENT (not a gate). Nothing here moves a default: `RateController.selector_surface` and
`protosim.Scenario.selector_surface` are built default-off ("shipped") and this harness sets them
per arm. `docs/bench_results/repricing_package_2026-09-28.md` carries the outcome.

Three selector pricings (the controller's BELIEF about coherent FER):

  A  shipped         `arq.fer_surface` via fer_key (genie-timed baseband); rung 3 on its floor rule
  B  shipped+rung8   A, plus rung 3 on its CHAIN row (the shipped receiver, `FER_SURFACE_CHAIN`)
  C  chain           every coherent rung on its chain row
  D  genie-extended  (diagnostic, harness-only) the GENIE rows on the chain's -2..+26 grid, so
                     C - D is the receiver and D - A is the grid's extent below +4 dB

and two channel TRUTHS for protosim's frame draws (`Scenario.fer_source`): `shipped` (the genie
surface, rung 3 on the 0.5 dB cliff -- what every WS-C verdict so far was measured on) and
`chain` (`FER_SURFACE_CHAIN`, the receiver the station runs since 2026-09-28). The honest world
is `chain`; the question the owner gate asks is which BELIEF to select on inside it.

Legs:
  knee      per coherent rung, chain vs genie FER near the knee and the FER <= 0.10 crossing
            (read from results/surface_through_chain.jsonl: arms C = shipped chain rx, S = the
            campaign/genie convention, B = genie with the ladder's config; rung 3's genie is B).
  shape     `run_ladder_profile`-style table per pricing: which rung `select_stateless` picks at
            each SNR, and what it delivers on the CHAIN truth (and on its own belief).
  protosim  default_scenarios() + deep_fade_scenarios(), paired by seed, under
            {world} x {selector} x {WS-C knob}; knobs: ship (tree as shipped: S2 N=3/extra=4,
            short control, 900 s hold), s2off (N=0 -- S2, and with it short control and the hold,
            off), shortoff (short control disabled: control pinned to the anchor while a fallback
            is armed -- the anchor-pin verdict), holdoff (fade_hold_s=0).

IMPORTANT, found reading the code before any sweep: the selector reads a coherent row ONLY when
the Doppler is known (`rate_control._channel_for`). protosim's scenarios default to
`doppler=None`, under which every coherent rung is ranked on raw `info_bps` behind its floor
rule and ALL THREE PRICINGS ARE THE SAME CONTROLLER. The deployable station does know its
Doppler once a coherent frame decodes (`station_v0_03.py`: `eff_doppler = link.last_doppler_hz`),
so the protosim leg runs the matrix at `doppler=0.5` (the `moderate` curve) and `doppler=0.1`
(`good`), and ALSO at `doppler=None` as the control that must come out identical across A/B/C.

FALSIFIERS, written before the sweeps ran:

  R1 (rung 3's row). Written expectation from the emitted chain row: on `moderate` rung 3 first
     reads FER <= 0.10 at +4 dB on the grid (0.1016 at +2), i.e. ~2 dB above its declared 0.0 dB
     floor, where its genie row crosses at ~0.0. On `poor` (2 ms / 1 Hz) the chain crossing is
     expected higher than on moderate; on `flutter` (10 Hz) expected never below +10 dB. If the
     chain row on moderate crosses at or below +0.5 dB, "the anchor's floor is 2 dB optimistic
     through the chain" is false.
  K1 (knee). The 2026-09-28 doc states chain crossings sit 2-6 dB above the genie rows. If any
     rung's chain crossing is within 1 dB of its genie crossing on `moderate`, that claim does
     not hold for that rung and the knee argument for repricing it is void.
  P0 (harness). With doppler=None, arms A/B/C must produce IDENTICAL records (same keydowns,
     goodput, rungs) on every (scenario, seed); if not, the option leaks where it claims to be
     inert. And A with world=shipped must equal a plain `run_one` of the unmodified scenario.
  P1 (does repricing matter?). World=chain, doppler=0.5: if C vs A moves no scenario's goodput
     ratio outside 0.95-1.05 AND flips no completion, repricing is inert on this matrix and the
     gate is moot.
  P2 (direction). Prediction: C >= A on world=chain wherever the session lives at the knee
     (static+4, fade+6-to-0@8s, h6-static0), because A over-selects rungs whose chain crossing is
     2-6 dB higher. If C loses (ratio < 0.95 with losses > wins) on any scenario, pricing on the
     truth costs goodput somewhere, and the recommendation must say where and why.
  P3 (WS-C verdict signs). For each knob, the verdict is the paired delta ship - knob per
     scenario (completions; goodput W/L). A verdict CHANGES SIGN under a pricing when, on some
     scenario, the paired W/L sign test is significant (p < 0.05) in opposite directions under
     two pricings, or completions differ by >= 2 in opposite directions. Prediction: no sign
     change -- the WS-C mechanisms act below rung 7's floor, where the coherent pricing is not
     consulted.

Evidence class: `sim` (protosim, the selector), reading `passband-sim` rows.

    python scripts/run_repricing_package.py knee
    python scripts/run_repricing_package.py shape
    python scripts/run_repricing_package.py protosim --seeds 48 --jobs 3
"""
from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import sys
import time
from dataclasses import replace
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from arq import fer_surface_chain as fsc  # noqa: E402
from arq.fer_surface_crawl import FER_SURFACE as CRAWL  # noqa: E402
from arq.fer_surface_crawl import SNR_GRID_DB as CRAWL_GRID  # noqa: E402
from arq.rate_control import (DEFAULT_LADDER, SELECTOR_SURFACES, RateController,  # noqa: E402
                              _interp, expected_fer)

PRICING_LABEL = {"shipped": "A", "shipped+rung8": "B", "chain": "C", "genie_ext": "D"}
COHERENT = tuple(i for i, p in enumerate(DEFAULT_LADDER) if p.mode == "turbo")
CHAIN_JSONL = _REPO / "results" / "surface_through_chain.jsonl"


# ----------------------------------------------------------------------------------------- #
# knee
# ----------------------------------------------------------------------------------------- #
def _load_cells(path: Path = CHAIN_JSONL) -> dict:
    out = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if int(r.get("blocks", 0)) != 256:
            continue
        out[(r["arm"], int(r["rung"]), r["channel"], float(r["snr"]))] = r
    return out


def _row(cells, arm, rung, ch, grid):
    v = [cells.get((arm, rung, ch, float(s))) for s in grid]
    return None if any(x is None for x in v) else [x["fer"] for x in v]


def crossing(row, grid, thr=0.10):
    """(first grid SNR with FER <= thr, linearly interpolated crossing SNR) -- never on a clamp.

    The interpolated crossing is the SNR where the row first falls through ``thr`` between two
    grid points; ``None`` if it never does. A row that starts at or below ``thr`` returns its
    bottom grid point for both (the crossing is below the measured range)."""
    if row is None:
        return None, None
    for i, v in enumerate(row):
        if v <= thr:
            if i == 0:
                return grid[0], None
            lo, hi = row[i - 1], v
            x = grid[i - 1] + (lo - thr) / (lo - hi) * (grid[i] - grid[i - 1])
            return grid[i], round(float(x), 2)
    return None, None


def knee(args) -> dict:
    cells = _load_cells()
    grid = list(fsc.SNR_GRID_DB)
    res = {"rung8": {}, "knee": {}}
    print("== rung 3 (turbo-bpsk, the anchor), 256 blocks/cell: chain C (shipped rx) / genie B\n")
    for ch in ("moderate", "good", "poor", "flutter", "awgn"):
        c = _row(cells, "C", 8, ch, grid)
        g = _row(cells, "B", 8, ch, grid)
        if c is None:
            print(f"  {ch}: chain row incomplete")
            continue
        cf, cx = crossing(c, grid)
        gf, gx = crossing(g, grid) if g else (None, None)
        res["rung8"][ch] = {"chain": c, "genie": g, "chain_first": cf, "chain_x": cx,
                            "genie_first": gf, "genie_x": gx}
        print(f"  {ch:8s} chain  " + " ".join(f"{v:.3f}" for v in c) + f"   first<=0.10 {cf} (interp {cx})")
        if g:
            print(f"  {'':8s} genie  " + " ".join(f"{v:.3f}" for v in g) + f"   first<=0.10 {gf} (interp {gx})")
    print("\n   grid " + " ".join(f"{s:+5.0f}" for s in grid))
    print("\n== knee per coherent rung: FER <= 0.10 crossing, chain C vs genie (S = shipped-surface "
          "convention; B for rung 3)\n")
    for ch in ("moderate", "good", "awgn"):
        res["knee"][ch] = {}
        print(f"-- {ch}")
        print(f"{'rung':>4} {'name':32s} {'genie x':>8} {'chain x':>8} {'gap dB':>7}   FER chain/genie at the knee")
        for r in COHERENT:
            c = _row(cells, "C", r, ch, grid)
            gs = _row(cells, "B" if r == 8 else "S", r, ch, grid)
            if c is None or gs is None:
                print(f"{r:4d} incomplete")
                continue
            cf, cx = crossing(c, grid)
            gf, gx = crossing(gs, grid)
            gap = (None if cx is None or gx is None else round(cx - gx, 2))
            # the knee window: from 2 dB below the genie crossing to 2 dB above the chain one
            lo = (gx if gx is not None else grid[0]) - 2.0
            hi = (cx if cx is not None else grid[-1]) + 2.0
            pts = [(s, c[i], gs[i]) for i, s in enumerate(grid) if lo <= s <= hi]
            res["knee"][ch][r] = {"name": DEFAULT_LADDER[r].name, "genie_x": gx, "chain_x": cx,
                                  "genie_first": gf, "chain_first": cf, "gap_db": gap,
                                  "chain": c, "genie": gs}
            print(f"{r:4d} {DEFAULT_LADDER[r].name:32s} {str(gx):>8} {str(cx):>8} {str(gap):>7}   "
                  + "  ".join(f"{s:+.0f}:{a:.2f}/{b:.2f}" for s, a, b in pts))
        print()
    if args.out:
        Path(args.out).write_text(json.dumps(res, indent=1))
    return res


# ----------------------------------------------------------------------------------------- #
# shape
# ----------------------------------------------------------------------------------------- #
def genie_ext_table() -> dict:
    """Arm D's belief: the GENIE rows (campaign arm S; B for the anchor) on the chain grid
    (-2..+26), keyed like FER_SURFACE_CHAIN. Selecting on it with ``selector_surface="chain"``
    separates the two things pricing C changes at once -- the receiver (chain vs genie) and the
    grid's extent (the shipped rows start at +4, so below it A falls back to floor rules)."""
    cells = _load_cells()
    grid = list(fsc.SNR_GRID_DB)
    out = {}
    for r in COHERENT:
        out[DEFAULT_LADDER[r].name] = {
            ch: _row(cells, "B" if r == 8 else "S", r, ch, grid) for ch in ("good", "moderate")}
    return out


def _patch_genie_ext():
    from arq import rate_control as rc
    orig = rc.FER_SURFACE_CHAIN
    rc.FER_SURFACE_CHAIN = genie_ext_table()

    def undo():
        rc.FER_SURFACE_CHAIN = orig
    return undo


def truth_fer(rung: int, snr: float, channel: str) -> float | None:
    """The CHAIN truth for a coherent rung (FER_SURFACE_CHAIN), the crawl surface otherwise."""
    p = DEFAULT_LADDER[rung]
    if p.mode == "turbo":
        row = fsc.FER_SURFACE_CHAIN.get(p.name, {}).get(channel)
        return None if row is None else _interp(row, fsc.SNR_GRID_DB, snr)
    if p.fer_key in CRAWL:
        row = CRAWL[p.fer_key].get(channel)
        return None if row is None else _interp(row, CRAWL_GRID, snr)
    return None


def shape(args) -> dict:
    import run_ladder_profile as lp
    from arq.phy import session_rungs

    by_name = {p.name: i for i, p in enumerate(DEFAULT_LADDER)}
    out = {}
    for ch in ("moderate", "good"):
        dop = lp.CHANNEL_DOPPLER_HZ[ch]
        out[ch] = {}
        ctls = {s: RateController(ladder=tuple(DEFAULT_LADDER[i] for i in sorted(session_rungs())),
                                  criterion="goodput", selector_surface=s)
                for s in SELECTOR_SURFACES}
        ctls["genie_ext"] = RateController(
            ladder=tuple(DEFAULT_LADDER[i] for i in sorted(session_rungs())),
            criterion="goodput", selector_surface="chain")
        print(f"\n== shape on `{ch}` (doppler {dop} Hz): rung selected, and DELIVERED = info_bps x "
              f"(1 - FER) on the CHAIN truth; belief = the FER the selector priced it at")
        hdr = f"{'SNR':>4} | " + " | ".join(f"{PRICING_LABEL[s]}: rung  belief  truth  deliv  %Sh"
                                           for s in ctls)
        print(hdr)
        for snr in lp.SNR_GRID:
            row = {}
            cells = []
            for s, ctl in ctls.items():
                undo = _patch_genie_ext() if s == "genie_ext" else (lambda: None)
                try:
                    op = ctl.select_stateless(float(snr), fast_fading=False, doppler_hz=dop)
                    belief = expected_fer(op, float(snr), ch, "chain" if s == "genie_ext" else s)
                finally:
                    undo()
                idx = by_name[op.name]
                tf = truth_fer(idx, float(snr), ch)
                deliv = op.info_bps * (1.0 - tf) if tf is not None else None
                pct = (100.0 * deliv / lp.capacity_bps(float(snr), lp.rung_bandwidth_hz(idx))
                       if deliv is not None else None)
                gp_truth = None
                row[s] = {"rung": idx, "belief": belief, "truth": tf, "delivered": deliv,
                          "pct_shannon": pct, "info_bps": op.info_bps, "goodput_truth": gp_truth}
                cells.append(f"{PRICING_LABEL[s]}: {idx:4d}  "
                             f"{('%.2f' % belief) if belief is not None else ' flr':>6} "
                             f"{('%.2f' % tf) if tf is not None else '  - ':>6} "
                             f"{('%.0f' % deliv) if deliv is not None else '-':>6} "
                             f"{('%.1f' % pct) if pct is not None else '-':>5}")
            out[ch][snr] = row
            print(f"{snr:+4d} | " + " | ".join(cells))
    if args.out:
        Path(args.out).write_text(json.dumps(out, indent=1))
    return out


# ----------------------------------------------------------------------------------------- #
# protosim
# ----------------------------------------------------------------------------------------- #
KNOBS = ("ship", "s2off", "shortoff", "holdoff")
#: (label, doppler, surface_channel, fer_source=world, selector_surface)
ARMS = [
    ("D0-Wg-A", None, "moderate", "shipped", "shipped"),
    ("D0-Wc-A", None, "moderate", "chain", "shipped"),
    ("D0-Wc-C", None, "moderate", "chain", "chain"),        # P0 control: must equal D0-Wc-A
    ("Dm-Wg-A", 0.5, "moderate", "shipped", "shipped"),
    ("Dm-Wc-A", 0.5, "moderate", "chain", "shipped"),
    ("Dm-Wc-B", 0.5, "moderate", "chain", "shipped+rung8"),
    ("Dm-Wc-C", 0.5, "moderate", "chain", "chain"),
    ("Dm-Wc-D", 0.5, "moderate", "chain", "genie_ext"),
    ("Dg-Wg-A", 0.1, "good", "shipped", "shipped"),
    ("Dg-Wc-A", 0.1, "good", "chain", "shipped"),
    ("Dg-Wc-B", 0.1, "good", "chain", "shipped+rung8"),
    ("Dg-Wc-C", 0.1, "good", "chain", "chain"),
    ("Dg-Wc-D", 0.1, "good", "chain", "genie_ext"),
]


def _apply_knob(knob: str):
    """Install the knob in THIS worker process; returns an undo callable."""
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
        tx, rx = AdaptiveLink.__dict__["_short_control_tx"], AdaptiveLink.__dict__["_short_control_rx"]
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

    arm, knob, sc_dict, seed = job
    sc = ps.Scenario.from_dict(sc_dict)
    undo = _apply_knob(knob)
    undo2 = _patch_genie_ext() if arm.endswith("-D") else (lambda: None)
    try:
        hold = 0.0 if knob == "holdoff" else wcs.DEFAULT_FADE_HOLD_S
        rec = ps.run_one(sc, int(seed), fade_hold_s=hold)
    finally:
        undo2()
        undo()
    keep = ("scenario", "seed", "delivery_complete", "goodput_bps", "keydowns", "rungs_used",
            "t_delivered_s", "elapsed_virtual_s", "delivered_bytes", "frames_failed",
            "frames_drawn", "exception", "gave_up")
    out = {k: rec.get(k) for k in keep}
    out["violations"] = [n for n in ps.INVARIANTS if not rec["invariants"][n]["ok"]]
    out["arm"], out["knob"] = arm, knob
    out["selector_surface"] = rec["pricing"].get("selector_surface", {"both": "shipped"})
    out["belief_table"] = "genie_ext" if arm.endswith("-D") else "module"
    out["rung_keydowns"] = {}
    for hist in rec["rung_history"].values():
        for _t, rung, _n in hist:
            out["rung_keydowns"][str(int(rung))] = out["rung_keydowns"].get(str(int(rung)), 0) + 1
    return out


def sign_p(w: int, l: int) -> float:
    """Exact two-sided sign test."""
    n = w + l
    if n == 0:
        return 1.0
    k = min(w, l)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def paired(base: list[dict], other: list[dict]) -> dict:
    bi = {(r["scenario"], r["seed"]): r for r in base}
    oi = {(r["scenario"], r["seed"]): r for r in other}
    res = {}
    for sc in sorted({k[0] for k in bi}):
        keys = sorted(k for k in bi if k[0] == sc and k in oi)
        g0 = np.array([bi[k]["goodput_bps"] for k in keys], float)
        g1 = np.array([oi[k]["goodput_bps"] for k in keys], float)
        c0 = sum(bi[k]["delivery_complete"] for k in keys)
        c1 = sum(oi[k]["delivery_complete"] for k in keys)
        w, l = int(np.sum(g1 > g0 + 1e-9)), int(np.sum(g1 < g0 - 1e-9))
        res[sc] = {"n": len(keys), "compl": (c0, c1),
                   "gp": (round(float(g0.mean()), 2), round(float(g1.mean()), 2)),
                   "ratio": (round(float(g1.mean() / g0.mean()), 3) if g0.mean() > 0 else None),
                   "wl": (w, l), "p": round(sign_p(w, l), 4),
                   "kd": (round(float(np.mean([bi[k]["keydowns"] for k in keys])), 1),
                          round(float(np.mean([oi[k]["keydowns"] for k in keys])), 1)),
                   "viol": (sum(bool(bi[k]["violations"]) for k in keys),
                            sum(bool(oi[k]["violations"]) for k in keys)),
                   "identical": all(bi[k]["goodput_bps"] == oi[k]["goodput_bps"]
                                    and bi[k]["keydowns"] == oi[k]["keydowns"] for k in keys)}
    return res


def protosim_leg(args) -> dict:
    from arq import protosim as ps

    scenarios = ps.default_scenarios() + ps.deep_fade_scenarios()
    seeds = list(range(args.seed0, args.seed0 + args.seeds))
    arms = [a for a in ARMS if not args.arms or a[0] in args.arms.split(",")]
    knobs = args.knobs.split(",") if args.knobs else list(KNOBS)
    jobs = []
    for label, dop, chan, world, sel in arms:
        for knob in knobs:
            for sc in scenarios:
                s = replace(sc, doppler=dop, surface_channel=chan, fer_source=world,
                            selector_surface="chain" if sel == "genie_ext" else sel)
                for seed in seeds:
                    jobs.append((label, knob, s.to_dict(), seed))
    print(f"{len(jobs)} runs: {len(arms)} arms x {len(knobs)} knobs x {len(scenarios)} scenarios x "
          f"{len(seeds)} seeds; jobs={min(args.jobs, 3)}", flush=True)
    t0 = time.time()
    recs: list[dict] = []
    with mp.Pool(min(args.jobs, 3), maxtasksperchild=200) as pool:
        for i, r in enumerate(pool.imap_unordered(_job, jobs, chunksize=8), 1):
            recs.append(r)
            if i % 500 == 0 or i == len(jobs):
                print(f"  [{i}/{len(jobs)} {time.time() - t0:5.0f}s]", flush=True)
    out = Path(args.out or (_REPO / "results" / "repricing_protosim.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"evidence": "sim", "git": ps._git_rev(), "seeds": seeds,
                               "arms": ARMS, "knobs": knobs, "runs": recs}))
    print(f"wrote {out}")
    report(recs)
    return {"runs": recs}


def _by(recs, arm, knob):
    return [r for r in recs if r["arm"] == arm and r["knob"] == knob]


def report(recs: list[dict]) -> None:
    arms = sorted({r["arm"] for r in recs}, key=lambda a: [x[0] for x in ARMS].index(a))
    knobs = [k for k in KNOBS if any(r["knob"] == k for r in recs)]
    print("\n== per arm, knob=ship: completions / mean goodput / key-downs / violations / rungs")
    for arm in arms:
        rs = _by(recs, arm, "ship")
        print(f"\n-- {arm}")
        for sc in sorted({r['scenario'] for r in rs}):
            x = [r for r in rs if r["scenario"] == sc]
            rk = {}
            for r in x:
                for k, v in r["rung_keydowns"].items():
                    rk[int(k)] = rk.get(int(k), 0) + v
            print(f"  {sc:22s} {sum(r['delivery_complete'] for r in x):3d}/{len(x):<3d} "
                  f"gp {np.mean([r['goodput_bps'] for r in x]):9.2f}  kd {np.mean([r['keydowns'] for r in x]):6.1f}  "
                  f"viol {sum(bool(r['violations']) for r in x)}  rungs(kd) "
                  + ",".join(f"{k}:{v}" for k, v in sorted(rk.items())))
    print("\n== pricing contrasts, knob=ship (branch / base): compl b/r, ratio of means, W/L (sign p), kd b/r")
    for base, br in (("D0-Wc-A", "D0-Wc-C"), ("Dm-Wg-A", "Dm-Wc-A"), ("Dm-Wc-A", "Dm-Wc-B"),
                     ("Dm-Wc-A", "Dm-Wc-C"), ("Dm-Wc-B", "Dm-Wc-C"), ("Dm-Wc-A", "Dm-Wc-D"),
                     ("Dm-Wc-D", "Dm-Wc-C"), ("Dg-Wc-A", "Dg-Wc-B"), ("Dg-Wc-A", "Dg-Wc-C"),
                     ("Dg-Wc-A", "Dg-Wc-D"), ("Dg-Wc-D", "Dg-Wc-C"), ("D0-Wc-A", "Dm-Wc-C")):
        if base not in arms or br not in arms:
            continue
        print(f"\n-- {br} / {base}")
        for sc, v in paired(_by(recs, base, "ship"), _by(recs, br, "ship")).items():
            print(f"  {sc:22s} {v['compl'][0]:3d}/{v['compl'][1]:<3d} {str(v['ratio']):>6} "
                  f"{v['wl'][0]:3d}/{v['wl'][1]:<3d} (p {v['p']:.3g})  kd {v['kd'][0]}/{v['kd'][1]}"
                  f"  viol {v['viol'][0]}/{v['viol'][1]}{'  IDENTICAL' if v['identical'] else ''}")
    print("\n== WS-C verdicts: ship vs knob, per arm (compl ship/knob, goodput ratio ship/knob, W/L for ship)")
    for knob in knobs:
        if knob == "ship":
            continue
        print(f"\n#### verdict: ship vs {knob}")
        for arm in arms:
            print(f"-- {arm}")
            for sc, v in paired(_by(recs, arm, knob), _by(recs, arm, "ship")).items():
                print(f"  {sc:22s} compl {v['compl'][1]:3d}/{v['compl'][0]:<3d} ratio {str(v['ratio']):>6} "
                      f"W/L {v['wl'][0]:3d}/{v['wl'][1]:<3d} (p {v['p']:.3g})  kd {v['kd'][1]}/{v['kd'][0]}"
                      f"  viol {v['viol'][1]}/{v['viol'][0]}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("leg", choices=("knee", "shape", "protosim", "report"))
    ap.add_argument("--seeds", type=int, default=48)
    ap.add_argument("--seed0", type=int, default=1)
    ap.add_argument("--arms", default=None)
    ap.add_argument("--knobs", default=None)
    ap.add_argument("--jobs", type=int, default=3, help="worker processes (hard cap 3)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    if args.leg == "knee":
        knee(args)
    elif args.leg == "shape":
        shape(args)
    elif args.leg == "protosim":
        protosim_leg(args)
    else:
        path = Path(args.out or (_REPO / "results" / "repricing_protosim.json"))
        report(json.loads(path.read_text())["runs"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
