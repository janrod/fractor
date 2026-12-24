#!/usr/bin/env python3
"""Owner gate 9 (2026-09-28): size each robust rung's acquisition preamble by rule.

**The rule, as gated:** a rung's preamble is the SHORTEST length with P(acquire) >= 0.98 at
the rung's own declared floor, measured with T7's acquire-vs-decode split on the shipped
receiver. This harness measures it for every robust rung 4-9 over L48/L96/L192/L384, at the
floor and at floor - 1 dB, and prints the choice the rule makes.

**What "acquire" means here, and why two definitions are reported.** T7
(`scripts/run_acquire_vs_decode.py`) calls a reception acquired when the acquirer's metric
clears a threshold calibrated per link against a noise-only control at a 5% false-acquire rate
-- because `SplitBaudRxInfo.metric` is an argmax and always returns *something*. That is the
gate's definition and the one the rule is applied to (``p_acq``). But a metric over threshold
is not proof the timing is right, so this also reports P9's definition beside it
(``p_acq_timing``: timing within a quarter preamble symbol of the truth). The two are
calibrated differently and can disagree; where they disagree on a decision it is printed.

**Channel.** Exactly the crawl FER surface's own: `ccir_moderate` (the channel every ladder
floor is declared on), one independent realisation per frame, an 8 Hz dial offset, 1.0 s of
noise before and 0.5 s after the frame, noise referenced to the pre-fade transmit power.
Own acquisition, never genie timing. Same receiver the station runs: the link is built by
`scripts.active_sounding_plan.link_for("<rung>-L<n>")` -- i.e. `RungLink(rung,
preamble_len=n)`, the very object a sounding session keys -- and decoded by its split-baud
`receive`, called directly so an API error surfaces as an error and never as a frame error.

**Falsifiers, written before the sweep ran** (`docs/bench_results/per_rung_preamble_2026-09-28.md`):

* F1 -- if rung 4 at L48 does NOT reach P(acquire) >= 0.98 at -11.0 dB over >= 128 seeds, the
  rule does not pick L48 for rung 4 and the flip is NOT made, whatever the on-air tie said.
* F2 -- if any rung's P(acquire) at L192 is below 0.98 at its own floor, the shipped constant
  is not even sized for the rung it is carried on, and the rule's answer for that rung is "longer".
* F3 -- if L48 on rungs 7/8/9 changes P(decode | acquire) (paired, >= 128 seeds, p < 0.05),
  a shorter preamble is not free on the payload side either and the staged A/B needs that stated.
* F4 -- the harness is trusted only if every arm decodes a known-good input (+10 dB@4k on the
  same moderate channel) at FER 0 with timing acquired on every trial.

Usage::

    python scripts/run_per_rung_preamble.py --leg sanity --seeds 8 --jobs 3
    python scripts/run_per_rung_preamble.py --leg sweep --seeds 128 --jobs 3
    python scripts/run_per_rung_preamble.py --leg report
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import multiprocessing as mp  # noqa: E402
import sys  # noqa: E402
from functools import partial  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from channel_sim.profiles import compose, dial_offset_hz, make_profile  # noqa: E402

PROFILE = "ccir_moderate"
CFO_HZ = 8.0
LEAD_NOISE_S = 1.0
TAIL_NOISE_S = 0.5
FALSE_ACQUIRE_RATE = 0.05
RULE_P_ACQ = 0.98
RUNGS = (4, 5, 6, 7, 8, 9)
PREAMBLES = (48, 96, 192, 384)
#: Offsets from each rung's declared floor. Rung 6 also at -2 dB, because P9 found its L192
#: preamble is the ceiling below -21 dB and the gate asks for rung 6 at L384 there.
OFFSETS_DB = (0.0, -1.0)
EXTRA_OFFSETS_DB = {6: (-2.0,)}
SANITY_SNR_DB = 10.0
OUT_DIR = _REPO / "results" / "per_rung_preamble"


def spec(rung: int, pre: int) -> str:
    return f"{rung}-L{pre}"


_LINKS: dict = {}


def _link(key: str):
    L = _LINKS.get(key)
    if L is None:
        from active_sounding_plan import link_for
        L = _LINKS[key] = link_for(int(key) if key.isdigit() else key)
    return L


def floor_db(rung: int) -> float:
    """The SNR the gate-9 rule sizes a rung's preamble at: its design point
    (`modem.split_baud.ROBUST_CRAWL_RUNGS[rung]["design_snr_db"]`), which is what the rung declared
    as its floor when the committed sweep ran. Since programme B (2026-10-11) the ladder's floor is
    the measured FER <= 0.10 crossing, 0.2-1.3 dB deeper on these rungs; re-running the rule there
    is BACKLOG L-cons's open preamble item."""
    from modem.split_baud import ROBUST_CRAWL_RUNGS
    return float(ROBUST_CRAWL_RUNGS[rung]["design_snr_db"])


# The committed sweep's rung-6 arms are the PRE-P9 geometry (m=2 at 25 baud, R3) measured at its
# own -20.0 floor. Rung 6 was re-pointed 2026-10-02 at P9's m=8 R2 payload behind the SAME L384
# preamble, with a -22.5 floor the sweep never measured, so the committed decision is read at the
# floor it was swept against. At the measured floor (-22.7, programme B) L384 acquires 0.932 over
# 384 seeds (`preamble_rule_rerun_2026-10-11.md`), under RULE_P_ACQ; the rule's answer was L768 at
# ~25% of rung 6's rate. Owner gate 2026-10-12 amended the rule instead: a preamble ALSO passes when
# its rung's measured floor -- which counts acquisition misses -- already meets FER <= 0.10, which
# rung 6's does (FER 0.102 at -22.7 on L384). So rung 6 keeps L384 under the amended rule.
SWEPT_FLOOR_DB: dict[int, float] = {6: -20.0, 5: -17.0}
# Rung 5 likewise: the committed sweep is its pre-2026-10-11 BFSK geometry at its -17.0 design
# point; the re-pointed rung keeps L192, which acquires 1.00 / 0.98 at -17.5 / -18.0 dB@4k on the
# new payload (128 seeds, `rung17_repoint_2026-10-11.md`).


def ladder_floor_db(rung: int) -> float:
    """The rung's floor as the ladder declares it today: its measured FER <= 0.10 crossing on its
    own regime (programme B, 2026-10-11; `arq.rate_control.measured_floor`)."""
    from arq.rate_control import DEFAULT_LADDER
    return float(DEFAULT_LADDER[rung].snr_floor_db)


def swept_floor_db(rung: int) -> float:
    """The floor a committed sweep row was measured against (see ``SWEPT_FLOOR_DB``)."""
    return SWEPT_FLOOR_DB.get(rung, floor_db(rung))


def _channel(snr: float, seed: int, fs: float):
    """`scripts/run_crawl_fer_surface.py::_channel` for the moderate profile, verbatim."""
    base = make_profile(PROFILE, fs, snr4k_db=snr, seed=seed, single_shot=True)
    return compose(base, partial(dial_offset_hz, fs=fs, offset_hz=CFO_HZ))


def _trial(job: tuple) -> tuple:
    """One paired trial: the seed fixes the message and the fade across every preamble arm."""
    kind, key, snr, seed = job
    link = _link(key)
    ota = link.ota
    fs = float(link.fs)
    if kind == "noise":
        # Noise-only control for the per-arm threshold (T7). The metric is a matched/total
        # fraction, so the level is immaterial; the LENGTH matches a real reception's.
        n = int((LEAD_NOISE_S + TAIL_NOISE_S) * fs) + ota.transmit(
            np.zeros(link.k, dtype=int)).size
        y = np.random.default_rng((91, seed, int.from_bytes(key.encode(), 'little') & 0xFFFFFFFF)).normal(0.0, 1.0, n)
        _bits, info = ota.receive(y.astype(np.float64))
        return kind, key, float(snr), int(seed), float(info.metric), 0, 0, 0
    msg = np.random.default_rng(7000 + seed).integers(0, 2, link.k)
    x = np.concatenate([np.zeros(int(LEAD_NOISE_S * fs)), ota.transmit(msg),
                        np.zeros(int(TAIL_NOISE_S * fs))])
    y = _channel(snr, 100 + seed, fs)(x)
    bits, info = ota.receive(y)
    truth = int(round((LEAD_NOISE_S + ota.cfg.lead_silence_s) * fs))
    terr = int(info.timing) - truth
    acq_t = int(abs(terr) <= ota._pre_fsk.sps // 4)
    ok = int(bits is not None and np.asarray(bits).size == msg.size
             and bool(np.array_equal(np.asarray(bits), msg)))
    return kind, key, float(snr), int(seed), float(info.metric), acq_t, ok, terr


#: The edge-lock leg (found 2026-09-28 while fixing the analysis test for rung 4 at L48): a
#: strong burst behind a long quiet lead. AWGN only -- the defect is about how much of the
#: window is signal, not about the fade -- at the SNRs a strong peer, a bench or a close
#: receiver presents, with the leads a listen window or a sounding capture carries.
EDGE_LEADS_S = (1.0, 3.0, 10.0)
EDGE_SNRS_DB = (-5.0, 5.0, 15.0, 30.0)


def _edge_trial(job: tuple) -> tuple:
    key, guard, lead, snr, seed = job
    from channel_sim.awgn import add_snr4k_noise, tx_power
    link = _link(key)
    link.ota.acq.min_energy_spread = float(guard)       # receiver-only, per call
    fs = float(link.fs)
    rng = np.random.default_rng((seed, int(lead * 10), int(snr) + 100))
    msg = rng.integers(0, 2, link.k)
    clean = link.ota.transmit(msg)
    x = np.concatenate([np.zeros(int(lead * fs)), clean, np.zeros(int(lead * fs))])
    y, _ = add_snr4k_noise(x, tx_power(clean), snr, fs, rng)
    bits, info = link.ota.receive(y)
    ok = int(np.asarray(bits).size == msg.size and np.array_equal(np.asarray(bits), msg))
    truth = int(round((lead + link.ota.cfg.lead_silence_s) * fs))
    return key, float(guard), float(lead), float(snr), int(seed), ok, int(info.timing) - truth


def leg_edge(keys: list[str], seeds: int, n_jobs: int) -> dict:
    from modem.split_baud import _ACQ_MIN_ENERGY_SPREAD
    jobs = [(k, g, lead, snr, s) for k in keys for g in (0.0, _ACQ_MIN_ENERGY_SPREAD)
            for lead in EDGE_LEADS_S for snr in EDGE_SNRS_DB for s in range(seeds)]
    print(f"{len(jobs)} receptions on {n_jobs} workers", flush=True)
    if n_jobs <= 1:
        res = [_edge_trial(j) for j in jobs]
    else:
        pool = mp.Pool(n_jobs, maxtasksperchild=200)
        try:
            res = pool.map(_edge_trial, jobs, chunksize=4)
        finally:
            pool.terminate()
            pool.join()
    rows = []
    for k in keys:
        for g in (0.0, _ACQ_MIN_ENERGY_SPREAD):
            for lead in EDGE_LEADS_S:
                cells = []
                for snr in EDGE_SNRS_DB:
                    tr = [x for x in res if x[0] == k and x[1] == g and x[2] == lead and x[3] == snr]
                    ok = sum(x[5] for x in tr)
                    cells.append({"snr4k_db": snr, "decoded": ok, "n": len(tr)})
                rows.append({"key": k, "guard": g, "lead_s": lead, "cells": cells})
                print(f"  {k:>8} guard {g:.2f} lead {lead:4.1f}s  " + "  ".join(
                    f"{c['snr4k_db']:+.0f}dB {c['decoded']}/{c['n']}" for c in cells), flush=True)
    return {"leg": "edge", "channel": "awgn", "seeds": seeds, "rows": rows}


def run(jobs: list, n_jobs: int) -> list:
    if n_jobs <= 1:
        return [_trial(j) for j in jobs]
    pool = mp.Pool(n_jobs, maxtasksperchild=200)
    try:
        return pool.map(_trial, jobs, chunksize=4)
    finally:
        pool.terminate()
        pool.join()


def _mcnemar(a_err: list[int], b_err: list[int]) -> dict:
    """Exact two-sided McNemar on paired errors (b = a wins when a decodes and b does not)."""
    b = sum(1 for x, y in zip(a_err, b_err) if x == 0 and y == 1)
    c = sum(1 for x, y in zip(a_err, b_err) if x == 1 and y == 0)
    n = b + c
    if n == 0:
        return {"a_only": b, "b_only": c, "p": 1.0}
    k = min(b, c)
    p = min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)
    return {"a_only": b, "b_only": c, "p": p}


def leg_sanity(seeds: int, n_jobs: int) -> dict:
    jobs = [("sig", spec(r, L), SANITY_SNR_DB, s) for r in RUNGS for L in PREAMBLES
            for s in range(seeds)]
    res = run(jobs, n_jobs)
    out = {}
    for r in RUNGS:
        for L in PREAMBLES:
            k = spec(r, L)
            rows = [x for x in res if x[1] == k]
            out[k] = {"fer": 1 - sum(x[6] for x in rows) / len(rows),
                      "p_acq_timing": sum(x[5] for x in rows) / len(rows)}
            print(f"  {k:>8}  FER {out[k]['fer']:.3f}  P(acq,timing) "
                  f"{out[k]['p_acq_timing']:.2f}", flush=True)
    return {"leg": "sanity", "snr4k_db": SANITY_SNR_DB, "seeds": seeds, "rows": out}


def leg_sweep(seeds: int, control: int, n_jobs: int, rungs=RUNGS, pres=PREAMBLES,
              seed0: int = 0, offsets: tuple | None = None) -> dict:
    """The paired grid. ``seed0`` shifts every seed (signal and noise control) so a confirm leg
    draws fresh fades and a fresh threshold; ``offsets`` replaces the per-rung SNR offsets."""
    jobs = []
    points: dict[str, list[float]] = {}
    for r in rungs:
        fl = floor_db(r)
        offs = offsets if offsets is not None else OFFSETS_DB + EXTRA_OFFSETS_DB.get(r, ())
        snrs = [fl + o for o in offs]
        for L in pres:
            k = spec(r, L)
            points[k] = snrs
            jobs += [("noise", k, 0.0, s) for s in range(seed0, seed0 + control)]
            jobs += [("sig", k, snr, s) for snr in snrs for s in range(seed0, seed0 + seeds)]
    print(f"{len(jobs)} receptions on {n_jobs} workers", flush=True)
    res = run(jobs, n_jobs)

    arms = {}
    for k, snrs in points.items():
        ctrl = [x[4] for x in res if x[0] == "noise" and x[1] == k and np.isfinite(x[4])]
        thr = float(np.quantile(ctrl, 1.0 - FALSE_ACQUIRE_RATE))
        link = _link(k)
        rows = {}
        for snr in snrs:
            tr = sorted((x for x in res if x[0] == "sig" and x[1] == k and x[2] == snr),
                        key=lambda x: x[3])
            acq = [int(np.isfinite(x[4]) and x[4] >= thr) for x in tr]
            acq_t = [x[5] for x in tr]
            ok = [x[6] for x in tr]
            n = len(tr)
            na = sum(acq)
            rows[f"{snr:g}"] = {
                "n": n, "p_acq": na / n, "p_acq_timing": sum(acq_t) / n,
                "p_decode": sum(ok) / n, "fer": 1 - sum(ok) / n,
                "p_decode_given_acq": (sum(o for o, a in zip(ok, acq) if a) / na) if na else None,
                "p_decode_given_acq_timing": (
                    sum(o for o, a in zip(ok, acq_t) if a) / sum(acq_t)) if sum(acq_t) else None,
                "decoded_not_acq": sum(1 for o, a in zip(ok, acq) if o and not a),
                "metric_median": float(np.median([x[4] for x in tr])),
                "err_by_seed": [1 - o for o in ok],
                "acq_by_seed": acq,
            }
        arms[k] = {"rung": int(k.split("-")[0]), "preamble_len": int(k.split("L")[1]),
                   "key_down_s": round(float(link.frame_airtime_s), 3),
                   "threshold": thr, "control_n": len(ctrl),
                   "control_median": float(np.median(ctrl)), "rows": rows}
    return {"leg": "sweep", "index_version": 5, "seed0": seed0, "profile": PROFILE, "cfo_hz": CFO_HZ, "seeds": seeds,
            "control": control, "rule_p_acq": RULE_P_ACQ,
            "false_acquire_rate": FALSE_ACQUIRE_RATE, "arms": arms}


def load_merged(paths: list[Path] | None = None) -> dict:
    """Every result file under `OUT_DIR`, POOLED per (arm, SNR).

    The main sweep (seeds 0..127) and each confirm leg (fresh seeds from 1000, a fresh noise
    control and so a fresh threshold) are independent samples of the same quantity, so counts
    add. Each row records the seed sets it pools (``seed_sets``) so a paired comparison is only
    made between arms that saw exactly the same fades.
    """
    if paths is None:
        paths = sorted(OUT_DIR.glob("sweep*.json")) + sorted(OUT_DIR.glob("confirm*.json"))
    arms: dict = {}
    for pth in paths:
        rec = json.loads(Path(pth).read_text())
        seed0 = int(rec.get("seed0", 0))
        if rec.get("index_version") != 5:
            # recorded before the v5 renumbering (W-v5 B2, 2026-10-21): arm keys and rungs are v4
            from active_sounding_plan import v4_spec_to_v5
            rec["arms"] = {str(v4_spec_to_v5(k)): {**a, "rung": v4_spec_to_v5(a["rung"])}
                           for k, a in rec["arms"].items()}
        for k, a in rec["arms"].items():
            dst = arms.setdefault(k, {kk: vv for kk, vv in a.items() if kk != "rows"} | {"rows": {}})
            for snr, row in a["rows"].items():
                n = row["n"]
                acq_t_n = round(row["p_acq_timing"] * n)
                dec_t = (round(row["p_decode_given_acq_timing"] * acq_t_n)
                         if row.get("p_decode_given_acq_timing") is not None else 0)
                cur = dst["rows"].get(snr)
                if cur is None:
                    cur = dst["rows"][snr] = {"n": 0, "_acq_t": 0, "_dec_t": 0,
                                              "err_by_seed": [], "acq_by_seed": [],
                                              "seed_sets": [], "decoded_not_acq": 0}
                cur["n"] += n
                cur["_acq_t"] += acq_t_n
                cur["_dec_t"] += dec_t
                cur["err_by_seed"] += list(row["err_by_seed"])
                cur["acq_by_seed"] += list(row["acq_by_seed"])
                cur["seed_sets"].append([seed0, n])
                cur["decoded_not_acq"] += row.get("decoded_not_acq", 0)
    for a in arms.values():
        for row in a["rows"].values():
            n = row["n"]
            ok = [1 - e for e in row["err_by_seed"]]
            acq = row["acq_by_seed"]
            na = sum(acq)
            row.update({
                "p_acq": na / n, "p_acq_timing": row["_acq_t"] / n,
                "p_decode": sum(ok) / n, "fer": 1 - sum(ok) / n,
                "p_decode_given_acq": (sum(o for o, q in zip(ok, acq) if q) / na) if na else None,
                "p_decode_given_acq_timing": (row["_dec_t"] / row["_acq_t"])
                if row["_acq_t"] else None})
    return {"arms": arms}


def decide(sweep: dict) -> dict:
    """Apply the gated rule per rung, plus the paired payload check vs L192 (F3)."""
    out = {}
    arms = sweep["arms"]
    for r in sorted({a["rung"] for a in arms.values()}):
        cands = sorted((a for a in arms.values() if a["rung"] == r),
                       key=lambda a: a["preamble_len"])
        # The rule reads the floor the sweep was measured at: the committed sweep's design point,
        # or -- for a sweep run with ``--offsets`` at the ladder's measured floor (programme B,
        # 2026-10-11) -- that floor. Before this, a sweep without the design point crashed here.
        def measured(f: float) -> bool:
            return all(f"{f:g}" in a["rows"] for a in cands)
        fl = swept_floor_db(r)
        if not measured(fl):
            fl = ladder_floor_db(r)
            if not measured(fl):
                raise ValueError(f"rung {r}: the sweep measured neither its design floor "
                                 f"{swept_floor_db(r):g} nor its ladder floor {fl:g}")
        key0 = f"{fl:g}"
        pick = next((a["preamble_len"] for a in cands
                     if a["rows"][key0]["p_acq"] >= RULE_P_ACQ), None)
        pick_t = next((a["preamble_len"] for a in cands
                       if a["rows"][key0]["p_acq_timing"] >= RULE_P_ACQ), None)
        ref = arms.get(spec(r, 192))
        pairs = {}
        for a in cands:
            if ref is None or a is ref:
                continue
            # Paired only where both arms carry the same seed sets (a confirm leg that measured
            # one arm and not the other leaves them unpaired, never misaligned).
            pairs[a["preamble_len"]] = {
                s: _mcnemar(ref["rows"][s]["err_by_seed"], a["rows"][s]["err_by_seed"])
                for s in a["rows"] if s in ref["rows"]
                and ref["rows"][s].get("seed_sets") == a["rows"][s].get("seed_sets")}
        out[r] = {"floor_db": fl, "rule_pick": pick, "rule_pick_timing": pick_t,
                  "disagree": pick != pick_t, "paired_vs_L192": pairs}
    return out


def print_report(sweep: dict) -> None:
    dec = decide(sweep)
    print(f"\n{'arm':>8} {'key-down':>9} {'SNR':>6} {'n':>5} {'P(acq)':>7} {'P(acqT)':>8} "
          f"{'P(dec|acq)':>11} {'FER':>6}  vs L192 (L192-only:arm-only, p)")
    for k, a in sorted(sweep["arms"].items(), key=lambda kv: (kv[1]["rung"],
                                                               kv[1]["preamble_len"])):
        for s, row in a["rows"].items():
            pda = row["p_decode_given_acq"]
            pr = dec[a["rung"]]["paired_vs_L192"].get(a["preamble_len"], {}).get(s)
            prs = f"{pr['a_only']}:{pr['b_only']} p={pr['p']:.3g}" if pr else ""
            print(f"{k:>8} {a['key_down_s']:>8.2f}s {float(s):>6.1f} {row['n']:>5} {row['p_acq']:>7.3f} "
                  f"{row['p_acq_timing']:>8.3f} {('%.3f' % pda) if pda is not None else '--':>11} "
                  f"{row['fer']:>6.3f}  {prs}")
    print("\nrule (shortest L with P(acquire) >= 0.98 at the rung's own floor):")
    for r, d in dec.items():
        flag = "   <-- threshold and timing definitions DISAGREE" if d["disagree"] else ""
        print(f"  rung {r}  floor {d['floor_db']:+.1f}  -> L{d['rule_pick']}  "
              f"(timing definition: L{d['rule_pick_timing']}){flag}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--leg", choices=("sanity", "sweep", "edge", "report"), required=True)
    p.add_argument("--keys", nargs="*", default=["4", "4-L192", "7", "7-L48", "8-L48",
                                                  "9-L48", "6", "6-L384"],
                   help="with --leg edge: link_for specs to measure")
    p.add_argument("--seeds", type=int, default=128)
    p.add_argument("--control", type=int, default=128)
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--rungs", type=int, nargs="*", default=list(RUNGS))
    p.add_argument("--preambles", type=int, nargs="*", default=list(PREAMBLES))
    p.add_argument("--seed0", type=int, default=0,
                   help="first seed (a confirm leg uses fresh seeds and a fresh noise control)")
    p.add_argument("--offsets", type=float, nargs="*", default=None,
                   help="dB offsets from each rung's floor (default: 0 and -1, rung 6 also -2)")
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    if args.leg == "sanity":
        rec = leg_sanity(args.seeds, args.jobs)
        path = Path(args.out or OUT_DIR / "sanity.json")
        path.write_text(json.dumps(rec, indent=1) + "\n")
        bad = [k for k, v in rec["rows"].items() if v["fer"] > 0 or v["p_acq_timing"] < 1]
        print(f"wrote {path}; {'ALL CLEAN' if not bad else 'NOT CLEAN: ' + ', '.join(bad)}")
        return 1 if bad else 0
    if args.leg == "edge":
        rec = leg_edge([k for k in args.keys], args.seeds, args.jobs)
        path = Path(args.out or OUT_DIR / "edge.json")
        path.write_text(json.dumps(rec, indent=1) + "\n")
        print(f"wrote {path}")
        return 0
    if args.leg == "sweep":
        rec = leg_sweep(args.seeds, args.control, args.jobs, tuple(args.rungs),
                        tuple(args.preambles), args.seed0,
                        tuple(args.offsets) if args.offsets is not None else None)
        path = Path(args.out or OUT_DIR / "sweep.json")
        path.write_text(json.dumps(rec, indent=1) + "\n")
        print_report(rec)
        print(f"\nwrote {path}")
        return 0
    print_report(load_merged([Path(args.out)] if args.out else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
