# B3 falsifier 4 on the stack-sim grid: fires for both arms; each cuts the CPU and adds one overlap the slow final decode makes (2026-11-24)

Dated record; not edited after the fact. Evidence class `stack-sim`. PRD
[`prd_speculative_decode_bound_2026-11-23.md`](../reference/prd_speculative_decode_bound_2026-11-23.md) §5 falsifier 4;
plan phase B3 ([plan](../reference/frame_driven_completion_plan_2026-11-23.md)). Build `rx/frame-driven-step12` @
`be7deda` with `FRACTOR_SHAPE_DECODE=own` (options B with C, tag `O_`) or `dack` (option A, tag `D_`) on both stations;
paired with main (`instr/rx-cpu` 72fde89, `N_`) and the base candidate (`b8771b4`, `C_`) already run on the same
machine (main repeats itself on one machine). Driver `b3_grid.zsh`, its header written before any run; scorer
`b3_score.py` (the session's scratchpad; the driver also in `~/fractor-bench-data/` on the bench-b).

**Machine, by the owner's call during the run (2026-11-24 ~09:55):** the verdict is read on the bench-b (seeds 1–3,
the slower machine; "if it passes on bench-b there is no reason to run here"). The laptop's seeds 4–6 are
supplementary: its lane was stopped with `dack` seed 6 eight cells short, and its arms ran under the owner's own load
(a VM, VS Code, Transmission) while its main and base runs were made overnight on a quiet machine, so its paired ratios
mix a load difference into the arm difference. Falsifier 4 as registered reads F3 at 6 seeds a cell; on the bench-b
alone it reads at 3, and this record says so wherever it matters.

## The grid (bench-b, seeds 1–3)

| bench-b, seeds 1–3, paired against main on the same machine | base `C` | `own` (B with C) | `dack` (A) |
|---|---|---|---|
| F3: geometric mean of paired goodput (bar ≥ 0.97) | 1.028 | 0.994 | 0.998 |
| F3: cells with a median below 0.95 | wgnm2 0.899, wgn0 0.928 | none | mpm10 0.862 |
| F3: every run bit-exact | yes | yes | yes |
| F5: receive CPU per second of audio against main, geometric mean | 0.851 | 0.795 | 0.713 |
| F5: cells with a median above main's | 5 (mpg10, mpg15, mpg5, mpm10, wgn0) | 3 (mpg10 1.10, mpg5 1.08, wgn0 1.10) | 1 (wgn0 1.11) |
| worst silent window past its ceiling, on mpg10 / wgnm2 / mpg15 / mpg5 / wgn0 (s) | 22.0 / 10.9 / 21.9 / 29.4 / 6.6 | 8.5 / 10.3 / 6.4 / 18.4 / 10.9 | 5.5 / 15.2 / 4.3 / 15.9 / 0.6 |
| the same for main (s) | 15.3 / 13.7 / 11.4 / 36.1 / 9.2 | | |
| F4: runs with an overlap > 1 s | 0 of 33 | 1 of 33 (mpp10 s1, 1.54 s) | 1 of 33 (mpp10 s1, 1.38 s) |
| void runs (late blocks), re-run | 0 | 0 | 1 (mpm10 s3, 14 late blocks) |

**Falsifier 4 fires for both arms**, on F5 (`own` three cells, `dack` one) and on the 10 s overrun clause (`own`
wgnm2, mpg5, wgn0; `dack` wgnm2, mpg5); `dack` also fires F3 on one cell (mpm10). The overrun bar is stricter than
main, which fails it on four of the five cells. Against the base candidate both arms are better on CPU and overrun;
`dack` is the better of the two on both, `own` the better on F3.

The laptop's supplementary seeds 4–6 (stopped short; under the owner's load): `own` F3 0.966 (mpg10, wgnm2, mpp10
below 0.95), F5 0.679 (no cell above main), overlaps 3 of 32; `dack` (24 runs) F3 0.962, F5 0.565, overlaps 3 of 24;
base 1 of 33, main 0 of 33, made overnight on a quiet machine.

## The overlap: a rare slow final decode meets a window that closes on time

On the bench-b both arms overlap once, on the same seed (mpp10 s1: `own` 1.54 s, `dack` 1.38 s), where main and the
base candidate never overlap (0 of 33 each). Traced on the stations' shared monotonic clock (the medium's clock agrees,
a constant 12.07 s offset):

| B's window that heard A's 14 s rung-12 burst | resolve → close | its final decode |
|---|---|---|
| base `C` | 8.8 s | rung 12, 9 slots, 8.0 s CPU |
| `own` | 9.75 s | rung 12, 9 slots, 9.0 s CPU |

| A's window after that burst (ceiling 3.08 s, reply predicted at 0.5 s) | ran | heard B's reply |
|---|---|---|
| main `N` | 12.8 s (11.7 s CPU, speculative) | no; no collision on this trajectory |
| base `C` | 10.5 s (8.8 s of span decodes) | yes, at 8.4 s, by its own overrun |
| `own` | 5.95 s (ceiling + rule 5's look) | no; resent at 6.2 s, into B's reply at 9.5 s |
| `dack` | 5.9 s | as `own` |

B3 does what it was built to do: A's silent window stops at its ceiling instead of 7–10 s past it. The overrun it
removes was covering for the peer's slow final decode. The laptop's `own` mpg10 s5 overlap is the same class (a burst
lost to a fade, the window 12 s past its ceiling on detected-frame decodes, a recovery keyed into the resend).

How rare the slow final decode is, bench-b, windows whose final decode costs more than 3 s of CPU (the stage costs
the station logs in `turn_timing.pass_costs`): main 15 of 415 (worst 27.2 s, mpg5), base 5 of 377, `own` 3 of 378
(worst 9.0 s, mpp10); all multi-slot coherent passes on fading cells (rung 12 × 9 slots, rung 11 × 6). wgnm2's long
resolve-to-close times (to 44.7 s, every arm) are airtime on long robust frames, not CPU (none above 3 s).

**An instrument blind spot, found on the way.** For exactly these windows the station leaves `turn_timing.burst_end`
unstamped, so `burst_end_to_resolve_s` is `None` and the decode-lag statistic (F1's, on the bench and in stack-sim)
skips them: 50 of 415 main windows, 62 of 378 `own`. The 11-22 bench sessions s262–s267 are not affected (every window
stamped, resolve-to-close at most 0.53 s on the static path), so F1's bench reading stands; on fading channels the
lag statistic must read `resolve_to_close_s` (or the stage costs) as well.

## What it means

The defect under the overlap is the final decode's cost on fading channels against the initiator's ceiling, a cost
main carries too (more often). On a Pi at ~4× this decode becomes ~36 s. The repo holds a built bound for it, switched
off: SP-3's per-window turbo budget (`--turbo-budget`, the final decode's median CPU 11.0 → 2.8 s, stack-sim
2026-11-13; its calibrated form §7.1, `4e6dd31`, the owner's call since 2026-11-14), on main's old receiver, never on
the frame-driven one; the incumbents write
a decode budget into their timers (Mercury's 1.0 s into its CALL interval; `prior_art_arq.md`, 2q research).

The choice of arm, and whether the merge carries B3 at all, is the owner's (BACKLOG 2q, plan phase B3). Neither
arm passes falsifier 4 as written; the overlap each adds is the slow final decode exposed, not a reply B3 fails to
hear.
