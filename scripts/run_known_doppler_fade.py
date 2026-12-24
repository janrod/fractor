#!/usr/bin/env python3
"""Why knowing the Doppler halves the fade arms' goodput -- per-seed mechanism trace (``sim``).

``docs/bench_results/known_doppler_fade_2026-09-28.md``. The repricing package
(``repricing_package_2026-09-28.md`` section 4) found that with a KNOWN Doppler (0.5 Hz,
``moderate``) protosim's fade arms deliver 0.41-0.71x what they deliver at unknown Doppler, under
every pricing. This harness runs the same sessions and records, per (scenario, seed, arm), what
decided each one: the rung, size and outcome of the first DATA burst, how many DATA frames the
responder held when the fade began, whether the burst's end-of-turn frame arrived, when the
initiator first keyed a robust rung, and the session's delivery time.

Arms vary four things, one at a time:

* **Doppler** -- ``None`` (unknown; every WS-C verdict), ``0.1`` (``good``), ``0.5`` (``moderate``).
* **world** -- the FER model's truth: ``shipped`` (genie rows, the package's ``Wg``) or ``chain``.
* **snr_timing** -- ``keydown`` (today: every frame of a key-down drawn at the SNR at its start)
  or ``frame`` (each frame at the SNR at its own midpoint; :attr:`arq.protosim.Scenario.snr_timing`).
* **rungs** -- ``full`` or ``no-good-family`` (rungs 0-1 removed: the Doppler-gated family whose
  gate the goodput criterion bypasses when a curve exists).

Falsifiers, written before the sweep (the doc repeats them with their outcomes):

* **M1 (one pre-fade burst decides the session).** If the known-Doppler penalty persists among
  seeds where both arms' responders hold the same number of DATA frames at fade onset, M1 is false.
* **M2 (the key-down SNR draw credits the slow rung's fade-straddling frames).** Under
  ``snr_timing=frame`` the known/unknown ratio on the fade arms must move toward 1; if it stays at
  or below 0.6 on ``fade+6-to--6@10s``, M2 is not the main mechanism. Static arms must be
  byte-identical between timings (the control).
* **M3 (the descent is worse).** If the known-Doppler initiator keys its first robust rung no
  later than the unknown-Doppler one (median, paired), the descent is not what is worse.
* **M5 (the goodput criterion prices a burst as selective repeat).** ``CostModel.goodput_bps``
  charges a lost frame one slot in a later burst. The turn protocol does not work that way: a
  lost end-of-turn frame leaves the receiver silent and the sender resends the WHOLE burst, and a
  lost ACK does the same. If charging those two events (option ``eotack``) or refusing FER > 0.10
  (``fercap``) does not recover the known-Doppler static+12 and fade losses, M5 is false.
* **M4 (the bypassed Doppler gate).** If removing rungs 0-1 at known Doppler does NOT restore the
  unknown-Doppler goodput, admission of the gated family is not the mechanism.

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

GOOD_FAMILY = (0, 1, 2, 3, 4)


def _scenarios():
    from arq import protosim as ps
    out = ps.default_scenarios() + ps.deep_fade_scenarios()
    for snr in (2.0, 6.0, 8.0, 10.0):
        out.append(ps.Scenario.static(f"static{snr:+g}", snr, payload_bytes=3000))
    return out


def _fade_start(sc) -> float | None:
    ks = sc.snr_knots
    for (t0, v0), (_t1, v1) in zip(ks, ks[1:]):
        if v1 < v0:
            return float(t0)
    return None


def _job(job: tuple) -> dict:
    from arq import protosim as ps
    from arq.phy import session_rungs

    label, sc_dict, seed, rung_set = job[:4]
    option = job[4] if len(job) > 4 else "shipped"
    sc = ps.Scenario.from_dict(sc_dict)
    undo = _apply_option(option)
    if rung_set == "no-good-family":
        sc = replace(sc, rungs=tuple(r for r in session_rungs() if r not in GOOD_FAMILY))
    log: list[tuple[float, str, int, float, bool, int]] = []    # (t_start, st, rung, snr, ok, n)
    orig = ps.ReplayChannel.emit

    def emit(self, station, t_start, audio, fs_tx=None):
        n0 = len(self.draws)
        em = orig(self, station, t_start, audio, fs_tx)
        new = self.draws[n0:]
        for r, s, ok in new:
            log.append((float(t_start), station, int(r), float(s), bool(ok), len(new)))
        return em

    ps.ReplayChannel.emit = emit
    try:
        rec = ps.run_one(sc, int(seed))
    finally:
        ps.ReplayChannel.emit = orig
        undo()
    tf = _fade_start(sc)
    ini = [x for x in log if x[1] == "initiator"]
    kd = {}
    for t, _st, r, s, ok, n in ini:
        kd.setdefault(t, []).append((r, s, ok, n))
    kds = sorted(kd.items())
    # First DATA key-down: the first initiator key-down after the CONNECT (skip index 0).
    first = kds[1] if len(kds) > 1 else None
    robust_t = next((t for t, v in kds if v[0][0] >= 16), None)
    held = None
    if tf is not None:
        held = sum(1 for t, v in kds[1:] for (_r, _s, ok, _n) in v if ok and t < tf)
    out = {k: rec.get(k) for k in ("scenario", "seed", "delivery_complete", "goodput_bps",
                                    "keydowns", "t_delivered_s", "delivered_bytes", "rungs_used")}
    out["violations"] = [n for n in ps.INVARIANTS if not rec["invariants"][n]["ok"]]
    out["arm"] = label
    out["first_rung"] = first[1][0][0] if first else None
    out["first_n"] = len(first[1]) if first else 0
    out["first_ok"] = sum(x[2] for x in first[1]) if first else 0
    out["first_eot_ok"] = bool(first[1][-1][2]) if first else None
    out["first_t"] = first[0] if first else None
    out["held_at_fade"] = held
    out["t_first_robust"] = robust_t
    out["fade_start"] = tf
    out["ini_rungs"] = [v[0][0] for _t, v in kds]
    return out


#: Selector options measured for the doc's options section -- HARNESS-ONLY monkeypatches of
#: :meth:`arq.rate_control.RateController.goodput_bps`, applied to burst-priced (coherent) rungs on a
#: measured curve only; floor-priced rung 3 and the key-down-priced robust/floor rungs are untouched.
#: Nothing shipped constructs them.
#:
#: * ``fercap`` -- a coherent rung whose priced FER exceeds 0.10 scores 0 (the ladder's own
#:   FER <= 0.10 declaration criterion, applied at selection).
#: * ``eotack`` -- charge the turn's two single points of failure: the burst's end-of-turn frame
#:   (lost -> no reply, the sender times out and resends the whole burst, ``TurnSession.on_burst``
#:   "R1 degraded path") and the acknowledgement (assumed at the same FER): x (1 - fer)^2.
OPTIONS = ("shipped", "fercap", "eotack")


def _apply_option(option: str):
    from arq.rate_control import RateController
    if option == "shipped":
        return lambda: None
    orig = RateController.goodput_bps

    def goodput_bps(self, p, snr4k_db, channel):
        got = orig(self, p, snr4k_db, channel)
        if p.frame_airtime_s is not None or channel is None:
            return got
        fer = self._fer(p, snr4k_db, channel)
        if fer is None:
            return got
        if option == "fercap":
            return got if fer <= 0.10 else 0.0
        if option == "eotack":
            return got * (1.0 - fer) ** 2
        raise ValueError(option)

    RateController.goodput_bps = goodput_bps

    def undo():
        RateController.goodput_bps = orig
    return undo


def _arms(names: list[str] | None):
    # label: (doppler, surface_channel, world, snr_timing, rung_set)
    arms = {
        "D0-Wg-kd": (None, "moderate", "shipped", "keydown", "full"),
        "Dm-Wg-kd": (0.5, "moderate", "shipped", "keydown", "full"),
        "Dg-Wg-kd": (0.1, "good", "shipped", "keydown", "full"),
        "D0-Wg-fr": (None, "moderate", "shipped", "frame", "full"),
        "Dm-Wg-fr": (0.5, "moderate", "shipped", "frame", "full"),
        "Dg-Wg-fr": (0.1, "good", "shipped", "frame", "full"),
        "Dm-Wg-kd-ng": (0.5, "moderate", "shipped", "keydown", "no-good-family"),
        "Dm-Wg-fr-ng": (0.5, "moderate", "shipped", "frame", "no-good-family"),
        "D0-Wc-kd": (None, "moderate", "chain", "keydown", "full"),
        "Dm-Wc-kd": (0.5, "moderate", "chain", "keydown", "full"),
        "D0-Wc-fr": (None, "moderate", "chain", "frame", "full"),
        "Dm-Wc-fr": (0.5, "moderate", "chain", "frame", "full"),
        # the options (harness-only; see OPTIONS)
        "Dm-Wg-fr-cap": (0.5, "moderate", "shipped", "frame", "full", "fercap"),
        "Dm-Wg-fr-eot": (0.5, "moderate", "shipped", "frame", "full", "eotack"),
        "Dg-Wg-fr-cap": (0.1, "good", "shipped", "frame", "full", "fercap"),
        "Dg-Wg-fr-eot": (0.1, "good", "shipped", "frame", "full", "eotack"),
        "Dm-Wc-fr-cap": (0.5, "moderate", "chain", "frame", "full", "fercap"),
        "Dm-Wc-fr-eot": (0.5, "moderate", "chain", "frame", "full", "eotack"),
        "D0-Wg-fr-cap": (None, "moderate", "shipped", "frame", "full", "fercap"),
        "D0-Wg-fr-eot": (None, "moderate", "shipped", "frame", "full", "eotack"),
    }
    if names:
        arms = {k: v for k, v in arms.items() if k in names}
    return arms


def sign_p(w: int, l: int) -> float:
    n = w + l
    if n == 0:
        return 1.0
    k = min(w, l)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def report(recs: list[dict]) -> None:
    arms = sorted({r["arm"] for r in recs})
    scs = sorted({r["scenario"] for r in recs})
    print("\n== per arm: compl / mean goodput / median tdel / first burst rung:n:ok / EOT ok / "
          "held@fade / median t_first_robust")
    for sc in scs:
        print(f"\n-- {sc}")
        for arm in arms:
            x = [r for r in recs if r["arm"] == arm and r["scenario"] == sc]
            if not x:
                continue
            fr = {}
            for r in x:
                fr[r["first_rung"]] = fr.get(r["first_rung"], 0) + 1
            held = [r["held_at_fade"] for r in x if r["held_at_fade"] is not None]
            tr = [r["t_first_robust"] for r in x if r["t_first_robust"] is not None]
            td = [r["t_delivered_s"] for r in x if r["t_delivered_s"] is not None]
            print(f"  {arm:13s} {sum(r['delivery_complete'] for r in x):3d}/{len(x):<3d} "
                  f"gp {np.mean([r['goodput_bps'] for r in x]):8.1f} "
                  f"tdel {np.median(td) if td else float('nan'):7.1f} "
                  f"first {dict(sorted(fr.items(), key=lambda kv: (kv[0] is None, kv[0])))} "
                  f"n {np.mean([r['first_n'] for r in x]):4.1f} ok {np.mean([r['first_ok'] for r in x]):4.1f} "
                  f"EOT {np.mean([bool(r['first_eot_ok']) for r in x]):4.2f} "
                  f"held {np.mean(held) if held else float('nan'):4.1f} "
                  f"robust@ {np.median(tr) if tr else float('nan'):6.1f} "
                  f"viol {sum(bool(r['violations']) for r in x)}")


def paired(recs, base, br):
    bi = {(r["scenario"], r["seed"]): r for r in recs if r["arm"] == base}
    oi = {(r["scenario"], r["seed"]): r for r in recs if r["arm"] == br}
    print(f"\n-- {br} / {base}: ratio of mean goodput, W/L (sign p), compl, IDENTICAL?")
    for sc in sorted({k[0] for k in bi}):
        ks = [k for k in bi if k[0] == sc and k in oi]
        if not ks:
            continue
        g0 = np.array([bi[k]["goodput_bps"] for k in ks])
        g1 = np.array([oi[k]["goodput_bps"] for k in ks])
        w, l = int(np.sum(g1 > g0 + 1e-9)), int(np.sum(g1 < g0 - 1e-9))
        ident = all(bi[k]["goodput_bps"] == oi[k]["goodput_bps"]
                    and bi[k]["keydowns"] == oi[k]["keydowns"] for k in ks)
        c0 = sum(bi[k]["delivery_complete"] for k in ks)
        c1 = sum(oi[k]["delivery_complete"] for k in ks)
        print(f"  {sc:22s} {g1.mean() / g0.mean() if g0.mean() else float('nan'):6.3f} "
              f"{w:3d}/{l:<3d} (p {sign_p(w, l):.3g}) compl {c0}/{c1}{'  IDENTICAL' if ident else ''}")


CONTRASTS = [("D0-Wg-kd", "Dm-Wg-kd"), ("D0-Wg-kd", "Dg-Wg-kd"), ("D0-Wg-fr", "Dm-Wg-fr"),
             ("D0-Wg-fr", "Dg-Wg-fr"), ("D0-Wg-kd", "D0-Wg-fr"), ("Dm-Wg-kd", "Dm-Wg-fr"),
             ("D0-Wg-kd", "Dm-Wg-kd-ng"), ("D0-Wg-fr", "Dm-Wg-fr-ng"), ("Dm-Wg-fr", "Dm-Wg-fr-ng"),
             ("D0-Wc-kd", "Dm-Wc-kd"), ("D0-Wc-fr", "Dm-Wc-fr"),
             ("Dm-Wg-fr", "Dm-Wg-fr-cap"), ("Dm-Wg-fr", "Dm-Wg-fr-eot"),
             ("Dg-Wg-fr", "Dg-Wg-fr-cap"), ("Dg-Wg-fr", "Dg-Wg-fr-eot"),
             ("Dm-Wc-fr", "Dm-Wc-fr-cap"), ("Dm-Wc-fr", "Dm-Wc-fr-eot"),
             ("D0-Wg-fr", "Dm-Wg-fr-cap"), ("D0-Wg-fr", "Dm-Wg-fr-eot"),
             ("D0-Wg-fr", "Dg-Wg-fr-cap"), ("D0-Wg-fr", "Dg-Wg-fr-eot"),
             ("D0-Wc-fr", "Dm-Wc-fr-cap"), ("D0-Wc-fr", "Dm-Wc-fr-eot"),
             ("D0-Wg-fr", "D0-Wg-fr-cap"), ("D0-Wg-fr", "D0-Wg-fr-eot")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seeds", type=int, default=48)
    ap.add_argument("--seed0", type=int, default=1)
    ap.add_argument("--arms", default=None)
    ap.add_argument("--scenarios", default=None)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--out", default=str(_REPO / "results" / "known_doppler_fade.json"))
    ap.add_argument("--report", action="store_true", help="re-report an existing --out")
    args = ap.parse_args(argv)
    if args.report:
        recs = json.loads(Path(args.out).read_text())["runs"]
    else:
        arms = _arms(args.arms.split(",") if args.arms else None)
        scs = _scenarios()
        if args.scenarios:
            want = args.scenarios.split(",")
            scs = [s for s in scs if s.name in want]
        seeds = range(args.seed0, args.seed0 + args.seeds)
        jobs = []
        for label, spec in arms.items():
            dop, chan, world, timing, rset = spec[:5]
            option = spec[5] if len(spec) > 5 else "shipped"
            for sc in scs:
                s = replace(sc, doppler=dop, surface_channel=chan, fer_source=world,
                            snr_timing=timing)
                for seed in seeds:
                    jobs.append((label, s.to_dict(), seed, rset, option))
        n = min(args.jobs, 3)
        print(f"{len(jobs)} runs, {len(arms)} arms x {len(scs)} scenarios x {len(seeds)} seeds, "
              f"jobs={n}", flush=True)
        t0 = time.time()
        recs = []
        with mp.Pool(n, maxtasksperchild=200) as pool:
            for i, r in enumerate(pool.imap_unordered(_job, jobs, chunksize=4), 1):
                recs.append(r)
                if i % 500 == 0 or i == len(jobs):
                    print(f"  [{i}/{len(jobs)} {time.time() - t0:5.0f}s]", flush=True)
        from arq import protosim as ps
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps({"evidence": "sim", "git": ps._git_rev(),
                                              "runs": recs}))
        print(f"wrote {args.out}")
    report(recs)
    have = {r["arm"] for r in recs}
    for base, br in CONTRASTS:
        if base in have and br in have:
            paired(recs, base, br)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
