#!/usr/bin/env python3
"""Payload-bit pricing, priced in DELIVERED terms -- backlog P2, review #6.

THE CHARGE. The rate controller ranks rungs on BLOCK bits (``OperatingPoint.info_bps`` and
``block_bits``), but a session delivers PAYLOAD bits: the block less the 72-bit v4 header and
16-bit CRC, rounded down to whole bytes. ``Frame.max_payload_bytes(96) = 1`` against 110 at
k=972, so a k=96 crawl frame carries one payload byte -- 8.3% of its block where a k=972 frame
carries 90.5%. Priced per key-down, rung 7 is 5.8x rung 4 on block bits and 63x on payload
bits. The controller may therefore reach for the k=96 rungs far more readily than delivered
goodput justifies.

THE ARMS. ``RateController(pricing=)`` (default ``"block"``, today) threaded through
``AdaptiveLink`` -> ``build_stations`` -> ``Scenario.pricing``. Nothing else changes: the FER
model, the channel draws and the PHY stub are untouched, so the two pricings are paired
draw-for-draw and only the selection can differ. Each pricing is run on the shipped surface and
on ``Scenario.fer_source="chain"`` (the station-chain rows, `honest_pricing_2026-09-27.md`),
because a verdict that holds on only one of them is a verdict about the surface.

THE SCENARIOS. The standing matrix, the two deep fades, the fade-duration sweep and the
vanished-peer pair (all `arq.protosim`), plus three INSTRUMENT arms defined here and kept out of
the standing matrix: a static -14 dB and -13.5 dB robust session -- the band where the shipped
selector hands rung 4 its only window (`test_rung_16_still_owns_a_window_after_rung_19_was_priced`,
-14.1..-13.4 dB) and where the two pricings are PREDICTED to disagree -- and a fade to -14 dB.

FALSIFIERS, written before the run (`docs/bench_results/payload_bit_pricing_2026-09-27.md`):
  F1  payload pricing must not lose a completion on any arm beyond seed noise (no discordant
      pair against it on a scenario the block arm completes), and must break no invariant;
  F2  where both k=972 and k=96 rungs close (the static -14 / -13.5 arms), payload pricing
      should choose the k=972 rung and deliver more payload bytes per keyed second;
  F3  if no arm's completion, airtime or rung set moves on either surface, the charge is inert
      in practice for the deployable and the doc says so; the shape table still moves.
Reproduction gate (CLAUDE.md, "never trust a harness that has not decoded a known-good input"):
the block/shipped arm must reproduce `prd_short_payload_frame.md` step 4 "as implemented":
`fade+6-to--6@10s` 16/16 at ~168 s air, `fade+6-to--13@10s` 14/16 with 14 during the fade,
`fade+6-to--18@10s` 0/16, `static-15-robust` 16/16, seeds 0..15.

Evidence class: `sim`. At most 3 worker processes (the box is shared); BLAS pinned in each.
    python scripts/run_payload_bit_pricing.py --seeds 16 --jobs 3 --out results/payload_pricing.json
    python scripts/run_payload_bit_pricing.py --scenario static-14-robust --sources shipped
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from multiprocessing import get_context
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from arq import protosim as ps  # noqa: E402
from arq.airtime import PRICINGS  # noqa: E402
from run_below_band_hold_instruments import summarise  # noqa: E402

SOURCES = ("shipped", "chain")


def instrument_scenarios() -> list[ps.Scenario]:
    """The band where the two pricings are predicted to disagree. NOT in the standing matrix.

    Static -14.0 and -13.5 dB@4k, `static-15-robust`'s shape (60 B, robust control, 2 h
    horizon), and the standing fade shape settling at -14 dB. On the shipped crawl surface at
    -14 dB rung 7 reads FER 0.93 and rung 4 FER 0.51: block pricing picks 16
    (1.20 against 0.84 bps), payload pricing picks 19 (0.76 against 0.10).

    The ``-600B`` pair repeats the two static arms with a 600 B message. 60 B rides ONE k=972
    frame, so a single rung-7 decode ends the session (the granularity jackpot the 60 B arms
    measure); 600 B needs six, against a give-up budget that counts silent windows. The
    horizon is 12 h because the block arm at -13.5 dB keys 600 one-byte frames on rung 5.
    """
    return [
        ps.Scenario.static("static-14-robust", -14.0, robust_control=True, payload_bytes=60,
                           max_virtual_s=7200.0, progress_window_s=1800.0),
        ps.Scenario.static("static-13.5-robust", -13.5, robust_control=True, payload_bytes=60,
                           max_virtual_s=7200.0, progress_window_s=1800.0),
        ps.Scenario.fade("fade+6-to--14@10s", 6.0, -14.0, t_start_s=10.0, duration_s=600.0,
                         ramp_s=2.0, payload_bytes=3000, max_virtual_s=2400.0),
        ps.Scenario.static("static-14-robust-600B", -14.0, robust_control=True,
                           payload_bytes=600, max_virtual_s=43200.0, progress_window_s=1800.0),
        ps.Scenario.static("static-13.5-robust-600B", -13.5, robust_control=True,
                           payload_bytes=600, max_virtual_s=43200.0, progress_window_s=1800.0),
    ]


def all_scenarios() -> list[ps.Scenario]:
    return (list(ps.default_scenarios()) + list(ps.deep_fade_scenarios())
            + list(ps.fade_duration_scenarios()) + list(ps.peer_vanishes_scenarios())
            + instrument_scenarios())


def run_cell(args) -> dict:
    """One (scenario, fer_source, pricing, seed) in a worker: run, summarise, label."""
    sc_name, source, pricing, seed = args
    from dataclasses import replace
    from arq import wallclock_sim as wcs
    base = next(s for s in all_scenarios() if s.name == sc_name)
    sc = replace(base, fer_source=source, pricing=pricing)
    box = {}
    orig = wcs.WallClockSim.run

    def run(self, *a, **k):
        box["sim"] = self
        return orig(self, *a, **k)
    wcs.WallClockSim.run = run
    try:
        rec = ps.run_one(sc, seed)
    finally:
        wcs.WallClockSim.run = orig
    out = summarise(rec, box["sim"].timeline, sc)
    out["scenario"] = sc_name
    out["fer_source"] = source
    out["pricing"] = pricing
    out["goodput_bps"] = rec["goodput_bps"]
    out["delivered_bytes"] = rec["delivered_bytes"]
    out["goodput_bits_ran"] = rec["pricing"]["goodput_bits"]
    # Rung the initiator keyed most of its DATA-carrying key-downs on, for the F2 column.
    hist = rec["rung_history"]["initiator"]
    out["initiator_keydowns_by_rung"] = {}
    for _t, r, _n in hist:
        out["initiator_keydowns_by_rung"][str(r)] = out["initiator_keydowns_by_rung"].get(str(r), 0) + 1
    return out


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return None if not xs else statistics.mean(xs)


def _fmt(x, nd=0):
    return "-" if x is None else f"{x:.{nd}f}"


def table(rows: list[dict]) -> str:
    """Per (scenario, source): the block and payload arms side by side, then the paired delta."""
    lines = [f"{'scenario':<30}{'src':<8}{'pricing':<8}{'complete':>9}{'during':>7}{'bytes':>7}"
             f"{'air s':>8}{'kd':>7}{'gp bps':>9}  rungs keyed (initiator)  invariants"]
    keys = []
    for r in rows:
        k = (r["scenario"], r["fer_source"])
        if k not in keys:
            keys.append(k)
    for sc, src in keys:
        arms = {}
        for pr in PRICINGS:
            rs = [r for r in rows if r["scenario"] == sc and r["fer_source"] == src
                  and r["pricing"] == pr]
            if not rs:
                continue
            arms[pr] = rs
            bad = [f"{k}@{r['seed']}" for r in rs for k in r["invariants_failed"]]
            rungs = sorted({int(k) for r in rs for k in r["initiator_keydowns_by_rung"]})
            lines.append(
                f"{sc:<30}{src:<8}{pr:<8}{sum(r['complete'] for r in rs):>5}/{len(rs):<3}"
                f"{sum(r['during'] for r in rs):>7}{_mean([r['delivered_bytes'] for r in rs]):>7.0f}"
                f"{_mean([r['air_s'] for r in rs]):>8.0f}{_mean([r['keydowns'] for r in rs]):>7.1f}"
                f"{_mean([r['goodput_bps'] for r in rs]):>9.2f}  {str(rungs):<24} "
                f"{'clean' if not bad else ','.join(bad[:4])}")
        if len(arms) == 2:
            b = {r["seed"]: r for r in arms["block"]}
            p = {r["seed"]: r for r in arms["payload"]}
            seeds = sorted(set(b) & set(p))
            win = sum(p[s]["complete"] and not b[s]["complete"] for s in seeds)
            lose = sum(b[s]["complete"] and not p[s]["complete"] for s in seeds)
            d_air = [p[s]["air_s"] - b[s]["air_s"] for s in seeds]
            d_kd = [p[s]["keydowns"] - b[s]["keydowns"] for s in seeds]
            same = sum(p[s]["air_s"] == b[s]["air_s"] and p[s]["keydowns"] == b[s]["keydowns"]
                       and p[s]["complete"] == b[s]["complete"]
                       and p[s]["rungs_used"] == b[s]["rungs_used"] for s in seeds)
            lines.append(
                f"{'':<30}{'':<8}{'paired':<8} completion discordant payload-wins:losses "
                f"{win}:{lose}; airtime mean {statistics.mean(d_air):+.0f} s median "
                f"{statistics.median(d_air):+.0f} s; key-downs mean {statistics.mean(d_kd):+.1f}; "
                f"identical outcome {same}/{len(seeds)} seeds")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--seed0", type=int, default=0)
    ap.add_argument("--scenario", action="append", default=None,
                    help="scenario name (repeatable); default: the whole set")
    ap.add_argument("--sources", default=",".join(SOURCES))
    ap.add_argument("--pricings", default=",".join(PRICINGS))
    ap.add_argument("--jobs", type=int, default=3, help="worker processes (<= 3, shared box)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    names = [s.name for s in all_scenarios()]
    want = args.scenario or names
    missing = set(want) - set(names)
    if missing:
        ap.error(f"unknown scenario(s): {sorted(missing)}")
    sources = [s.strip() for s in args.sources.split(",")]
    pricings = [p.strip() for p in args.pricings.split(",")]
    cells = [(sc, src, pr, seed) for sc in want for src in sources for pr in pricings
             for seed in range(args.seed0, args.seed0 + args.seeds)]
    with get_context("spawn").Pool(max(1, min(3, args.jobs))) as pool:
        rows = pool.map(run_cell, cells, chunksize=1)
    print(f"{args.seeds} seeds from {args.seed0}; evidence class sim; 'bytes' = delivered payload "
          f"bytes (mean); 'gp bps' = protosim's delivered goodput (payload bytes over virtual "
          f"time, whichever pricing selected); 'during' = completions before the fade lift")
    print(table(rows))
    if args.out:
        Path(args.out).write_text(json.dumps({"evidence": "sim", "seeds": args.seeds,
                                              "seed0": args.seed0, "sources": sources,
                                              "pricings": pricings, "scenarios": want,
                                              "runs": rows}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
