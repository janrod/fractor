#!/usr/bin/env python3
"""D1 — does charging the PHY's keying bracket in ``CostModel`` pick BETTER rungs?

`docs/reference/prd_pedestal_2026-09-21.md` §D1, owner gate 2026-09-22 ("measure first,
then default on"). The accounting question is already settled: ``RungLink`` brackets every
coherent key-down with ``LEAD_SILENCE_S + TAIL_SILENCE_S`` plus the pulse-shaping runout and
``CostModel`` charges none of it, so every goodput figure derived from the model is
optimistic by :data:`arq.airtime.CostModel.UNCHARGED_KEYDOWN_S` per key-down. **This is an
accounting correction, not a speedup — it makes nothing faster.**

What is NOT settled, and is the whole of this harness, is whether the honest model *selects*
better. ``RateController(criterion="goodput")`` ranks on ``CostModel.goodput_bps``, so adding
a fixed per-key-down charge re-prices every rung and can move a crossover. Three arms, paired
on identical seeds:

* **unbracketed** — ``CostModel()`` as shipped; the selector that flies today.
* **bracketed**   — ``CostModel(keydown_silence_s=CostModel.UNCHARGED_KEYDOWN_S)``, the
  bracket read off the PHY rather than written down.
* **truth**       — what a real :class:`~arq.turn.TurnSession` pair actually spends, priced
  from emitted audio (``arq.pedestal_audit``: every key-down's seconds come from
  ``RungLink``, asserted against ``transmit_burst(...).size / fs``), turnarounds charged,
  control anchored at rung 3 the way ``AdaptiveLink.transmit`` anchors it.

The truth arm scores *both* arms' picks, and an oracle over the whole coherent family, so the
verdict is "did the bracketed model choose a rung the channel actually rewards", never "is the
arithmetic right".

Operating points are attached to every number this prints, because the answer moves with
burst size: the bracket is a FIXED cost per key-down, so its relative bite is largest where
the cycle is shortest (CLAUDE.md, "No ratio without its operating point").

Evidence class ``sim``: no channel and no decoder are in the loop. Frames are dropped by an
independent Bernoulli mask at the FER surface's own value for (rung, SNR, channel), so this
prices the protocol's seconds per delivered byte, not a waveform's error behaviour — the same
threat list as `prd_pedestal_2026-09-21.md` §6.

Run::

    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
      .venv/bin/python scripts/run_d1_bracket_repricing.py
"""

from __future__ import annotations

import os

# Before numpy, always (CLAUDE.md "Pin BLAS threads in every parallel sweep"). This harness is
# single-process, but a worker pool inside numpy fights the box just as hard as one outside.
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import statistics  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arq.airtime import CostModel  # noqa: E402
from arq.pedestal_audit import (  # noqa: E402
    PricingOptions, _incompressible, audit_session, rung_geometry,
)
from arq.phy import MAX_FRAME_AIRTIME_S, MAX_ROBUST_FRAME_AIRTIME_S, rung_airtime_s, selectable_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER, RateController, expected_fer  # noqa: E402
from arq.turn import TurnConfig  # noqa: E402
from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402

#: The rate the ladder's coherent rungs transmit at. Never written by hand: the bracket's own
#: RRC runout is `2*span*sps/fs`, which IS a function of the symbol rate — the constant
#: `UNCHARGED_KEYDOWN_S` was 0.40833 (sps 20, the retired 2400 Bd) until 2026-09-22 and the
#: shipped bracket is 0.41000 s. A literal here would reintroduce exactly that drift.
SYMBOL_RATE = SHIPPED_SYMBOL_RATE

#: The controller is handed a Doppler, not a channel name; these are the two the 2026-09-07
#: goodput-selection campaign uses (`scripts/run_goodput_selection_campaign.py`
#: PROFILE_DOPPLER), so the arms are compared on the corpus §D1 names.
CHANNELS: tuple[tuple[str, float], ...] = (("good", 0.1), ("moderate", 0.5))

#: The band §D1's secondary question is asked over.
SNRS: tuple[float, ...] = tuple(float(s) for s in range(2, 27, 2))

#: Frames per key-down the controller assumes when pricing. 16 is the shipped default
#: (`RateController.burst_frames`, matching `TurnConfig.max_burst_frames`); the rest are swept
#: because a fixed per-key-down charge bites hardest on a short cycle and a single burst size
#: would be a hypothesis, not a result.
BURSTS: tuple[int, ...] = (1, 2, 4, 8, 16, 32)

#: Payload sizes. 539 B is `RESULTS.md`'s realistic ham message (94.1% pedestal); 3600 B is the
#: PRD's session corpus. The pedestal's share moves by ~5x between them.
PAYLOADS: tuple[int, ...] = (539, 3600)

SEEDS = 32
ANCHOR_RUNG = 3          # M7: an all-anchor-class key-down flies at the anchor
COHERENT_RUNGS = tuple(i for i, p in enumerate(DEFAULT_LADDER) if p.mode == "turbo")

BRACKET_S = CostModel.UNCHARGED_KEYDOWN_S
TRUTH_OPTS = PricingOptions(anchor_rung=ANCHOR_RUNG)   # silence + turnaround both charged


# --------------------------------------------------------------------------- #
# Sanity point — reported before any other number (CLAUDE.md measurement discipline)
# --------------------------------------------------------------------------- #

def sanity_point() -> list[str]:
    """Prove the instrument against emitter truth before it is allowed to answer anything.

    Three checks, each a hard assert rather than a printed hope:

    1. The bracket this harness charges is the one the modulator emits — ``RungLink``'s own
       lead/tail/runout, not ``CostModel``'s constant, compared against that constant.
    2. The truth arm's per-key-down seconds equal ``RungLink.transmit_burst(...).size / fs``
       exactly, at two rungs and two burst sizes. The truth arm is worth nothing if it
       prices a burst the PHY does not emit.
    3. A known-good input decodes: a FER-0 session delivers bit-exact with a clean close, and
       its delivered bps is finite and positive. "Never trust a measurement harness that has
       not decoded a known-good input" (CLAUDE.md) — here the loop is the protocol, so the
       known-good input is a lossless session.
    """
    from arq.phy import RungLink

    lines = []
    link = RungLink(0)
    emitted_bracket = (link.LEAD_SILENCE_S + link.TAIL_SILENCE_S + link.shaping_tail_s)
    assert abs(emitted_bracket - BRACKET_S) < 1e-12, (emitted_bracket, BRACKET_S)
    lines.append(f"  bracket, derived from the emitter: {BRACKET_S:.5f} s/key-down "
                 f"(lead {link.LEAD_SILENCE_S} + tail {link.TAIL_SILENCE_S} + RRC runout "
                 f"{link.shaping_tail_s:.5f} at {SYMBOL_RATE:.0f} Bd) — CostModel charges "
                 f"{CostModel().keydown_silence_s:.5f} of it today, shortfall "
                 f"{CostModel().uncharged_keydown_s:.5f} s/key-down")

    for rate_idx in (0, 8):
        geo = rung_geometry(rate_idx)
        rl = RungLink(rate_idx)
        for n in (1, 4):
            emitted = rl.transmit_burst([[0] * rl.k] * n).size / rl.fs
            priced = geo.burst_audio_s(n)
            assert abs(emitted - priced) < 1e-9, (rate_idx, n, emitted, priced)
        lines.append(f"  rung {rate_idx} keyed audio == priced audio at n=1 and n=4 "
                     f"(exact to 1e-9 s)")

    a = audit_session(_incompressible(3600), rate_idx=0, fer=0.0, seed=3)
    led = a.ledger(TRUTH_OPTS)
    assert a.bit_exact and a.clean_close and led.delivered_bps > 0
    lines.append(f"  known-good input: rung 0, 3600 B, FER 0, seed 3 -> bit-exact, clean "
                 f"close, {led.delivered_bps:.1f} delivered bps over {led.total_s:.3f} s "
                 f"({led.keydowns} key-downs, silence {led.share('silence'):.1%})")

    # `rung_airtime_s` prices at `keydown_silence_s=0.0` on purpose (it is a per-FRAME
    # quantity; the bracket is per-KEY-DOWN — see its docstring), so the caps cannot move by
    # construction. The substantive question is the counterfactual: would they move if it
    # DID charge the bracket? Answered against the cap, not asserted by arithmetic.
    u = selectable_rungs()
    lines.append(f"  selectable_rungs: {u}")
    worst_i = worst_f = None
    for i in u:
        cap = (MAX_ROBUST_FRAME_AIRTIME_S if DEFAULT_LADDER[i].mode == "robust"
               else MAX_FRAME_AIRTIME_S)
        # +bracket is the counterfactual charge; a robust rung already emits its own silence
        # inside `rung_airtime_s`, so nothing is added there.
        charged = rung_airtime_s(i) + (0.0 if DEFAULT_LADDER[i].mode == "robust" else BRACKET_S)
        assert charged <= cap, (i, charged, cap)
        if worst_f is None or charged / cap > worst_f:
            worst_i, worst_f, worst_s, worst_c = i, charged / cap, charged, cap
    lines.append(f"  no rung crosses its airtime cap even if the bracket WERE charged per "
                 f"frame; tightest is rung {worst_i} at {worst_s:.3f} s against "
                 f"{worst_c:.0f} s ({worst_f:.1%})")
    return lines


# --------------------------------------------------------------------------- #
# The two model arms
# --------------------------------------------------------------------------- #

def controller(bracketed: bool, burst_frames: int) -> RateController:
    cost = CostModel(keydown_silence_s=BRACKET_S if bracketed else 0.0)
    return RateController(criterion="goodput", cost=cost, burst_frames=burst_frames)


def pick(bracketed: bool, burst_frames: int, snr4k_db: float, doppler_hz: float) -> int:
    """Ladder index this arm selects, stateless (no OLLA, no hysteresis).

    ``fast_fading=False`` is the campaign's own convention
    (`run_goodput_selection_campaign.py` re-scoring), so the arms are compared on exactly the
    eligibility the published 2026-09-07 comparison used.
    """
    p = controller(bracketed, burst_frames).select_stateless(
        float(snr4k_db), fast_fading=False, doppler_hz=float(doppler_hz))
    return DEFAULT_LADDER.index(p)


def fer_of(rate_idx: int, snr4k_db: float, channel: str, ctl: RateController) -> float:
    """The FER the SELECTOR believes, so the truth arm and the arms share one surface.

    Falls back to the controller's own no-curve rule (error-free above floor + margin, dead
    below) rather than inventing a number, which is what ``RateController.goodput_bps`` does.
    """
    p = DEFAULT_LADDER[rate_idx]
    f = expected_fer(p, float(snr4k_db), channel)
    if f is None:
        f = 0.0 if snr4k_db >= p.snr_floor_db + ctl.margin_db else 1.0
    return float(f)


# --------------------------------------------------------------------------- #
# The truth arm
# --------------------------------------------------------------------------- #

_truth_cache: dict[tuple, tuple[float, ...]] = {}


def truth_bps(rate_idx: int, fer: float, payload_bytes: int, burst_frames: int,
              seeds: int = SEEDS) -> tuple[float, ...]:
    """Delivered bps per seed of a real session at this rung, priced from emitted audio.

    One :class:`~arq.turn.TurnSession` pair per seed, frames dropped by an independent
    Bernoulli mask at ``fer``, every key-down the protocol built then priced through
    :func:`arq.pedestal_audit.price_keydowns` with the keying bracket and the turnaround both
    charged and control anchored at rung 3. Retransmissions cost their airtime and deliver
    nothing, so a rung that fails is paid for.

    ``adaptive_burst`` is off and ``max_burst_frames`` pinned to ``burst_frames`` so the truth
    arm keys the burst the two model arms priced — otherwise the comparison would be between
    three different burst structures rather than between two models.

    A rung whose surface FER is 1.0 never completes; it is scored 0.0 delivered bps without
    burning ``max_steps``, which is the same verdict a completed run would reach.
    """
    key = (rate_idx, round(float(fer), 6), int(payload_bytes), int(burst_frames), int(seeds))
    if key in _truth_cache:
        return _truth_cache[key]
    if fer >= 0.999:
        out = tuple(0.0 for _ in range(seeds))
        _truth_cache[key] = out
        return out
    geo = rung_geometry(rate_idx)
    cfg = TurnConfig(frame_airtime_s=geo.frame_period_s + geo.preamble_s,
                     max_burst_frames=int(burst_frames),
                     adaptive_burst=False,
                     adaptive_burst_cap=max(64, int(burst_frames)))
    payload = _incompressible(payload_bytes)
    vals = []
    for seed in range(seeds):
        a = audit_session(payload, rate_idx=rate_idx, fer=float(fer), seed=seed, config=cfg)
        vals.append(a.ledger(TRUTH_OPTS).delivered_bps)
    out = tuple(vals)
    _truth_cache[key] = out
    return out


# --------------------------------------------------------------------------- #
# Sweep
# --------------------------------------------------------------------------- #

def run(bursts, snrs, payloads, seeds, oracle: bool) -> dict:
    ctl = RateController()
    rows = []
    t0 = time.time()
    for burst_frames in bursts:
        for channel, doppler in CHANNELS:
            for snr in snrs:
                ru = pick(False, burst_frames, snr, doppler)
                rb = pick(True, burst_frames, snr, doppler)
                cand = sorted({ru, rb} | (set(COHERENT_RUNGS) if oracle else set()))
                per_payload = {}
                for pay in payloads:
                    scored = {}
                    for r in cand:
                        f = fer_of(r, snr, channel, ctl)
                        scored[r] = {"fer": f,
                                     "bps": truth_bps(r, f, pay, burst_frames, seeds)}
                    best = max(scored, key=lambda r: statistics.fmean(scored[r]["bps"]))
                    per_payload[pay] = {
                        "scored": {str(r): {"fer": v["fer"],
                                            "mean_bps": statistics.fmean(v["bps"]),
                                            "bps": list(v["bps"])}
                                   for r, v in scored.items()},
                        "oracle_rung": best,
                    }
                rows.append({"burst": burst_frames, "channel": channel, "doppler": doppler,
                             "snr4k_db": snr, "rung_unbracketed": ru, "rung_bracketed": rb,
                             "payloads": per_payload})
        print(f"  … burst {burst_frames} done ({time.time() - t0:.0f} s elapsed)",
              file=sys.stderr, flush=True)
    return {"bracket_s": BRACKET_S, "symbol_rate": SYMBOL_RATE, "seeds": seeds,
            "anchor_rung": ANCHOR_RUNG, "rows": rows,
            "wall_s": round(time.time() - t0, 1)}


def _paired(a: list[float], b: list[float]) -> tuple[float, float, int, int]:
    """mean(b-a), its standard error, wins for b, wins for a — identical seeds, so paired."""
    d = [y - x for x, y in zip(a, b)]
    m = statistics.fmean(d)
    se = (statistics.stdev(d) / len(d) ** 0.5) if len(d) > 1 and any(d) else 0.0
    return m, se, sum(1 for x in d if x > 0), sum(1 for x in d if x < 0)


def report(res: dict, payloads) -> None:
    rows = res["rows"]
    print("\n=== Selection: which rung each arm picks ===")
    print("U = unbracketed (shipped), B = bracketed. '*' marks a point where they differ.\n")
    for burst in sorted({r["burst"] for r in rows}):
        for channel, _ in CHANNELS:
            sel = [r for r in rows if r["burst"] == burst and r["channel"] == channel]
            sel.sort(key=lambda r: r["snr4k_db"])
            cells = [f"{r['rung_unbracketed']}/{r['rung_bracketed']}"
                     + ("*" if r["rung_unbracketed"] != r["rung_bracketed"] else "")
                     for r in sel]
            print(f"  burst {burst:2d}  {channel:9s} " + " ".join(f"{c:>5s}" for c in cells))
    print("  SNR@4k    " + " ".join(f"{int(s):+5d}" for s in sorted({r["snr4k_db"]
                                                                     for r in rows})))

    diffs = [r for r in rows if r["rung_unbracketed"] != r["rung_bracketed"]]
    print(f"\n  points where the arms differ: {len(diffs)} of {len(rows)}")
    worst = max((abs(r["rung_unbracketed"] - r["rung_bracketed"]) for r in rows), default=0)
    print(f"  largest selection difference anywhere: {worst} ladder rung(s)")

    print("\n=== Truth arm: delivered bps of each arm's pick, priced from emitted audio ===")
    print(f"  {res['seeds']} paired seeds/point, identical across arms; control anchored at "
          f"rung {res['anchor_rung']}; turnaround and keying bracket both charged.")
    for pay in payloads:
        print(f"\n  --- payload {pay} B ---")
        print(f"  {'burst':>5} {'chan':<9} {'SNR':>4} {'U':>2} {'B':>2} "
              f"{'truth(U)':>9} {'truth(B)':>9} {'B-U':>8} {'se':>6} "
              f"{'win B/U':>8} {'oracle':>6} {'oracle bps':>10}")
        for r in rows:
            p = r["payloads"][pay] if pay in r["payloads"] else r["payloads"][str(pay)]
            su = p["scored"][str(r["rung_unbracketed"])]
            sb = p["scored"][str(r["rung_bracketed"])]
            orc = p["oracle_rung"]
            so = p["scored"][str(orc)]
            m, se, wb, wu = _paired(su["bps"], sb["bps"])
            flag = "" if r["rung_unbracketed"] == r["rung_bracketed"] else "  *"
            print(f"  {r['burst']:5d} {r['channel']:<9} {int(r['snr4k_db']):+4d} "
                  f"{r['rung_unbracketed']:2d} {r['rung_bracketed']:2d} "
                  f"{su['mean_bps']:9.1f} {sb['mean_bps']:9.1f} {m:+8.1f} {se:6.1f} "
                  f"{wb:3d}/{wu:<4d} {orc:6d} {so['mean_bps']:10.1f}{flag}")

    print("\n=== Verdict ===")
    any_worse = False
    for pay in payloads:
        worse, better, same = [], [], 0
        for r in rows:
            p = r["payloads"][pay] if pay in r["payloads"] else r["payloads"][str(pay)]
            su = p["scored"][str(r["rung_unbracketed"])]
            sb = p["scored"][str(r["rung_bracketed"])]
            if r["rung_unbracketed"] == r["rung_bracketed"]:
                same += 1
                continue
            m, se, _, _ = _paired(su["bps"], sb["bps"])
            (better if m > 0 else worse).append((r, m, se))
        print(f"  payload {pay} B: {same} points identical, {len(better)} where the "
              f"bracketed pick delivers MORE, {len(worse)} where it delivers LESS")
        for r, m, se in worse:
            print(f"    WORSE  burst {r['burst']}, {r['channel']}, "
                  f"{int(r['snr4k_db']):+d} dB@4k: rung {r['rung_unbracketed']} -> "
                  f"{r['rung_bracketed']}, {m:+.1f} bps (se {se:.1f})")
            any_worse = True
        for r, m, se in better:
            print(f"    BETTER burst {r['burst']}, {r['channel']}, "
                  f"{int(r['snr4k_db']):+d} dB@4k: rung {r['rung_unbracketed']} -> "
                  f"{r['rung_bracketed']}, {m:+.1f} bps (se {se:.1f})")
    print(f"\n  bracketed model selects at least as good everywhere: {not any_worse}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=SEEDS,
                    help="paired sessions per point (identical seeds across arms)")
    ap.add_argument("--bursts", type=int, nargs="+", default=list(BURSTS))
    ap.add_argument("--payloads", type=int, nargs="+", default=list(PAYLOADS))
    ap.add_argument("--no-oracle", action="store_true",
                    help="score only the rungs the two arms pick, not the whole family")
    ap.add_argument("--json", type=Path, default=None, help="write the raw result here")
    args = ap.parse_args()

    print(f"D1 bracket re-pricing — {SYMBOL_RATE:.0f} Bd, evidence class `sim`")
    print("\n=== Sanity point (before any other number) ===")
    for line in sanity_point():
        print(line)

    res = run(tuple(args.bursts), SNRS, tuple(args.payloads), args.seeds,
              oracle=not args.no_oracle)
    report(res, tuple(args.payloads))
    print(f"\n  sweep wall time {res['wall_s']} s "
          f"({len(res['rows'])} points x {args.seeds} paired seeds)")
    if args.json:
        args.json.write_text(json.dumps(res, indent=1))
        print(f"  raw -> {args.json}")


if __name__ == "__main__":
    main()
