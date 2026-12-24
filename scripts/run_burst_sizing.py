#!/usr/bin/env python3
"""M4 — does sizing the burst to the measured coherence time earn its place?

No surveyed protocol adapts its burst to the path: VARA's data frame is a fixed 5225 ms,
ARDOP's are fixed ~2 s / ~4 s, PACTOR runs a fixed 1.25 s cycle. None of them estimates
Doppler, so none of them can. Fractor does (`modem/doppler.py`), and the peer reports it
back in every frame — so this is one of the places the project can beat the incumbents
rather than match them (docs/reference/prd_turn_protocol.md §5b).

The gate is that it must beat the best *fixed* choice, not just some fixed choice. A fixed
burst can be tuned for one channel; the claim is that no single value is good across the
range, and that is what section 2 tests.

This needs the time-correlated fading in `StatChannel`: with independent per-frame draws a
burst can never fade as a unit, so burst length would have no channel interaction at all
and the question would be unanswerable by construction.

**The payload has to be FRAMES** (engineering review 2026-09-05, R5). This harness swept
`max_burst_frames` over 4/8/16/32 against a payload that compressed to a SINGLE frame: every arm
keyed one frame per key-down, the adaptive/fixed ratio was 1.000 at every row, and the gate read
"pass" for a month while measuring nothing. The question is a pure link-layer one -- how many
frames go into one key-down -- so compression is OFF here (unlike the deleted `run_turn_sim.py`, where the
question is "as deployed" and both arms compress) and the corpus is sized to fill the axis: 8000 B
at k=972 is 66 frames, comfortably past the widest burst swept. The frame count is printed with
every run, and `scripts/_sweep.assert_varies` exits 2 rather than 0 if a future payload change
re-degenerates the sweep.

Exit codes: 0 the gate passed - 1 the gate's stated criterion failed - 2 the sweep measured
nothing (`scripts/_sweep.py`).

Usage:  python scripts/run_burst_sizing.py [--seeds N]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from arq.par_bench import prose_payload
from arq.rate_control import DEFAULT_LADDER
from arq.turn import TurnConfig, TurnRole, TurnSession
from arq.two_station_sim import CostModel, StatChannel, run_turn_session
from scripts._sweep import EXIT_GATE_FAIL, EXIT_OK, EXIT_VACUOUS, VacuousSweep, assert_varies

MSG = prose_payload(8000)
DOPPLERS = (0.1, 0.3, 0.5, 1.0, 2.0)
BURSTS = (4, 8, 16, 32)


def _setup():
    idx = next(i for i, p in enumerate(DEFAULT_LADDER)
               if p.name == "turbo-16qam-2757bps")
    cost = CostModel()
    block = cost.k / DEFAULT_LADDER[idx].info_bps
    return idx, cost, block


def frames_queued(idx: int) -> int:
    """How many frames the payload actually cuts into -- the axis's headroom, printed."""
    return len(TurnSession(TurnRole.INITIATOR, data=MSG, session_id=3, rate_idx=idx,
                           compress=False)._tx_queue)


def run(cfg, dop, seed, idx, cost, block, snr=20.0, fade=6.0):
    # compress=False on BOTH ends: the question is frames per key-down, so the payload must be
    # frames. With compression on, 8000 B of prose cuts to 20 -- and the old 3000 B template cut
    # to ONE, which is how a burst sweep over 4/8/16/32 measured nothing at all (R5).
    A = TurnSession(TurnRole.INITIATOR, data=MSG, session_id=3, rate_idx=idx, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=3, rate_idx=idx, config=cfg,
                    compress=False)
    ch = StatChannel(snr_ab=snr, snr_ba=snr, fast_fading=False, seed=seed,
                     doppler_ab=dop, doppler_ba=dop,
                     fade_depth_db=fade, frame_time_s=block)
    return run_turn_session(A, B, ch, max_steps=1500, cost=cost, rate_idx=idx).goodput_bps


def section_1(seeds, idx, cost, block) -> dict:
    print("=" * 78)
    print("1. Where is the optimum burst, and does it move with the channel?")
    print("=" * 78)
    print(f"  {'Doppler':>8} {'Tc':>7} " + "".join(f"{f'burst {b}':>11}" for b in BURSTS)
          + f"{'best':>7}{'burst/Tc':>10}")
    print("  " + "-" * 74)
    best = {}
    for dop in DOPPLERS:
        means, spreads = [], []
        for b in BURSTS:
            cfg = TurnConfig(max_burst_frames=b, max_burst_s=120.0,
                             frame_airtime_s=block, adaptive_burst=False)
            vals = [run(cfg, dop, s, idx, cost, block) for s in range(seeds)]
            means.append(np.mean(vals))
            spreads.append((min(vals), max(vals)))
        # The burst axis must actually reach the DUT on THIS row, or the argmax below is noise
        # over identical numbers (R5: the whole table read 1.000x for a month).
        assert_varies(f"max_burst_frames @ {dop} Hz", means)
        bi = int(np.argmax(means))
        best[dop] = BURSTS[bi]
        tc = 1.0 / dop
        print(f"  {dop:>7.1f}H {tc:>6.1f}s " + "".join(f"{m:>11.0f}" for m in means)
              + f"{BURSTS[bi]:>7}{BURSTS[bi] * block / tc:>10.1f}")
        # A mean without its spread is a single point wearing a sample's clothes (CLAUDE.md).
        print(f"  {'':>8} {'seed range':>7} "
              + "".join(f"{f'{lo:.0f}-{hi:.0f}':>11}" for lo, hi in spreads))
    print()
    # DERIVED from the table, not asserted over it. This line used to read "The optimum falls as
    # the path gets faster - so no single fixed value fits." unconditionally, printed whatever
    # the numbers said; on the post-R5 payload it prints the NEGATION at some seed counts, which
    # is the point of deriving it (`_BURST_COHERENCE_TIMES = 5.6` in arq/turn.py cites this
    # sweep's fit, and whether the fit reproduces is a gated protocol question, not a sentence).
    opts = sorted(set(best.values()))
    if len(opts) == 1:
        print(f"  The optimum is {opts[0]} frames at every Doppler measured "
              f"({DOPPLERS[0]}-{DOPPLERS[-1]} Hz) — one fixed value fits this range.")
    else:
        moves = "falls" if best[DOPPLERS[-1]] < best[DOPPLERS[0]] else "rises"
        print(f"  The optimum {moves} as the path gets faster: "
              + ", ".join(f"{d} Hz -> {best[d]}" for d in DOPPLERS))
    return best


def section_2(seeds, idx, cost, block) -> int:
    print()
    print("=" * 78)
    print("2. Adaptive vs the best FIXED choice — the gate")
    print("=" * 78)
    fixed = (8, 16, 32)
    print(f"  {'Doppler':>8} " + "".join(f"{f'fixed {n}':>10}" for n in fixed)
          + f"{'adaptive':>10}{'vs best/row':>13}")
    print("  " + "-" * 62)
    rows, ad_row = {}, {}
    for dop in DOPPLERS:
        vals = []
        for n in fixed:
            vals.append(np.mean([run(TurnConfig(max_burst_frames=n, max_burst_s=120.0,
                                                frame_airtime_s=block, adaptive_burst=False),
                                     dop, s, idx, cost, block) for s in range(seeds)]))
        ad = np.mean([run(TurnConfig(max_burst_frames=8, max_burst_s=120.0,
                                     frame_airtime_s=block, adaptive_burst=True),
                          dop, s, idx, cost, block) for s in range(seeds)])
        # Non-vacuity BEFORE the gate: `worst_ad` is a ratio of row values, and a ratio of
        # identical arms is 1.00, which passes `worst_ad > 0.9` while measuring nothing.
        assert_varies(f"burst arm @ {dop} Hz", vals + [ad])
        rows[dop], ad_row[dop] = vals, ad
        print(f"  {dop:>7.1f}H " + "".join(f"{v:>10.0f}" for v in vals)
              + f"{ad:>10.0f}{ad / max(vals):>12.2f}x")

    print()
    print("  If you must commit to ONE fixed value for all conditions (a real link cannot")
    print("  be pre-tuned per path), the honest comparison is the column mean:")
    means = {n: np.mean([rows[d][i] for d in DOPPLERS]) for i, n in enumerate(fixed)}
    ad_mean = np.mean([ad_row[d] for d in DOPPLERS])
    for n in fixed:
        print(f"    fixed {n:>2}: {means[n]:>6.0f} bps")
    best_fixed = max(means.values())
    print(f"    adaptive: {ad_mean:>6.0f} bps   ({ad_mean / best_fixed - 1:+.0%} vs the "
          f"best single fixed value)")
    print()
    print("  And the worst case each fixed value suffers somewhere in the range:")
    for i, n in enumerate(fixed):
        worst = min(rows[d][i] / max(rows[d]) for d in DOPPLERS)
        print(f"    fixed {n:>2}: {worst:.0%} of the best on its worst row")
    worst_ad = min(ad_row[d] / max(rows[d]) for d in DOPPLERS)
    print(f"    adaptive: {worst_ad:.0%}")
    print()
    print("  That is the real claim: not a higher peak, but no bad row — without having to")
    print("  know the path in advance, which is the one thing a fixed value cannot do.")
    return EXIT_OK if worst_ad > 0.9 else EXIT_GATE_FAIL


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=16)
    args = ap.parse_args(argv)
    idx, cost, block = _setup()
    print(f"Burst sizing, correlated 6 dB fading, +20 dB mean, frame = {block:.3f} s, "
          f"N={args.seeds} seeds, rung {DEFAULT_LADDER[idx].name}")
    print(f"Payload {len(MSG)} B, compression OFF -> {frames_queued(idx)} frames at k={cost.k} "
          f"(the burst axis tops out at {max(BURSTS)}).")
    print("Evidence class: model-sim (StatChannel + the M1 CostModel — no PHY, no passband).\n")
    try:
        section_1(args.seeds, idx, cost, block)
    except VacuousSweep as exc:
        print(f"\n  VACUOUS: {exc}")
        return EXIT_VACUOUS
    try:
        return section_2(args.seeds, idx, cost, block)
    except VacuousSweep as exc:
        print(f"\n  VACUOUS: {exc}")
        return EXIT_VACUOUS


if __name__ == "__main__":
    sys.exit(main())
