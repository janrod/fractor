# PRD — the frame-driven receiver's final decode, bounded by the reply slot (BACKLOG 2q)

**Status: GO 2026-11-24 (owner, after phase E; build behind a switch, off, after the s285 trace). Drafted 2026-11-24 (owner: "plan order + PRD now", written beside phases E–G; a merge
blocker only if the Pi shows the final decode breaks real time).**

## 1. The problem, measured

On the bench-b grid (`stack-sim`, seeds 1–3, [record](../bench_results/shape_decode_grid_2026-11-24.md)) a
responder that heard a 14 s rung-12 burst on `mpp10` resolved its window on time, then ran the burst's final decode:
rung 12, 9 slots, **9.0 s of CPU** (the base candidate 8.0 s) before it could close the window and key its reply. The
initiator's window (ceiling 3.08 s, reply predicted at 0.5 s) closed at 5.9 s and resent into the reply at 9.5 s: the
one F4 overlap each B3 arm adds. Main and the base candidate escape it only because their own silent window overruns
its ceiling by 7–10 s on speculative decodes, which B3 removed.

How often, bench-b, windows whose final decode costs more than 3 s of CPU (`turn_timing.pass_costs`): main 15 of
415 (worst 27.2 s, mpg5), the base 5 of 377, B3 `own` 3 of 378 (worst 9.0 s, mpp10); every one a multi-slot coherent
pass on a fading cell (rung 12 × 9 slots, rung 11 × 6). On the 11-22 bench's static path the final decode never passed
0.53 s. On a Pi at ~4× the 9 s becomes ~36 s.

The cost is SP-3's (§1 of [`prd_window_turbo_budget_2026-10-19.md`](prd_window_turbo_budget_2026-10-19.md)): a slot
that fails costs 15–40× one that converges, because gate 11's lead list runs on it. `_LeadProof` already orders the
list per burst; nothing bounds a burst whose slots genuinely fail.

**An instrument gap on the way.** These windows leave `turn_timing.burst_end` unstamped, so the decode-lag statistic
(`burst_end_to_resolve_s`) skips them: 62 of 378 windows on the B3 arm. The lag read for any falsifier below is
`resolve_to_close_s` with the stage costs, not `burst_end_to_resolve_s` alone.

## 2. Research — what the incumbents do and what the repo knows

- **PACTOR** decodes inside a fixed cycle (a 0.17 s idle of 1.25 s): the reply time is a design constant.
- **VARA** answers every ~6 s after a 5.225 s frame; its timers assume a decode that fits the turnaround.
- **Mercury** writes a decode budget into its timers (`D_OFDM_MS 1000`, `D_MFSK_MS 4500`), bounds each frame's LDPC
  iterations, and holds a CALL while a decoder still has sync (`call_must_wait`) (`prior_art_arq.md`, the 2q table).
- **ARDOP and VARA measure the turnaround and tell the peer**; Fractor does too (A5, declared turnaround), which is
  honest only if the decode behind it is bounded.
- **This repo:** SP-3 built a per-window turbo budget on main's old receiver (`sp3/turbo-budget`, `c9455fa`; §7.1's
  calibrated start-up `t_symiter`, `4e6dd31`), never merged, never on the frame-driven receiver. On stack-sim it cut the
  final decode's median CPU 11.0 → 2.8 s and fired its F5 on the speculative decodes (a cost B3 has since bounded the
  incumbents' way). Measured and not adopted there, and not re-tried here: abandoning a lead by its first-iteration
  syndrome, fewer inner LDPC iterations, two leads instead of five (`decode_cost_2026-10-19.md`,
  `lead_fallback_cost_2026-10-19.md`).

**The baseline copied:** a decode bounded in time, so the reply keys on schedule (PACTOR, Mercury).

## 3. Solution

Port SP-3's per-window turbo budget to the frame-driven receiver's final decode, unchanged in shape:

- The window's final decode (`StreamingReceiver._fd_resolve` → `AdaptiveLink.receive` on the resolved span) gets `B`
  turbo iterations across all its slots and leads, `B` from the declared reply slot and the station's start-up
  `t_symiter` (§7.1's calibration, on the machine it runs on, so a Pi gets a smaller `B`, not a late reply).
- Slots decode in order with `_LeadProof`'s ordering; when `B` is spent, the slots not yet decoded are **Chase-held**:
  soft values kept, unacknowledged in the SACK, combined with the retransmission, as a failed frame is today.
- Speculative decodes are not charged (B3 `dack` bounds them); the detected-frame decodes of §1's window are.

**The improvement over the baseline:** the incumbents bound one frame's decode; this bounds the window's and keeps
gate 11's full lead list, and a cut frame is held for the combine, not lost.

**Cost side.** No wire change (a held frame is a failed frame). New failure modes: a calibration on a loaded machine
sets `B` low and holds frames that would have decoded; on a path where the list's later leads converge, a tight `B`
holds them a turn. It forecloses nothing: `B = ∞` is today's decoder.

## 4. Falsifiers, written before any build

Arms on the bench-b, seeds 1–3, the phase C grid (11 cells, 10 kB, cap 1800 s), paired with main on the same machine:
the candidate with `dack` (the B3 grid's `D_` runs, already made) and the candidate with `dack` plus the budget.

1. **The bound:** no window's final decode costs more than `B`'s CPU plus 0.2 s (`turn_timing.pass_costs`). Wrong if
   any does.
2. **The overlap:** no run with an overlap > 1 s (F4 as registered). Wrong if any.
3. **The goodput:** F3 as registered (geomean ≥ 0.97, every cell's median ≥ 0.95, every run bit-exact). Wrong if it
   fails where the `D_` arm passes it (mpm10's 0.862 is the `D_` arm's own and is read beside it).
4. **The held frames:** every Chase-held frame is delivered by the session (bit-exact), and the held count is reported
   per cell. Wrong if a session fails to deliver where the `D_` arm delivers.
5. **The Pi:** on the CM5, the dumped slow windows of §1 replayed through the receiver with the CM5's own `t_symiter`
   keep the final decode inside its slot. Wrong if any does not.

## 5. Gate

Owner go/no-go to [`DECISIONS.md`](../DECISIONS.md), after phase E's bench (which reads F1's decode lag on real radios
with `resolve_to_close_s`). Build behind a switch, off, on the candidate branch.
