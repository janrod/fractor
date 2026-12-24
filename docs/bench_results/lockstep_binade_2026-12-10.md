# Lockstep's clock read the host's uptime (2026-12-10 night, `stack-sim`)

Evidence class: `stack-sim` (lockstep), the Mac mini and the bench-b. A harness defect, found tracing the OLLA pin
re-run ([PRD](../reference/prd_olla_pin_2026-12-10.md)); fixed on `fix/lockstep-binade`.

## What fired

The OLLA re-run's OP1 compares main + the fix (M′) with the afternoon's `main` runs on the same machine. At WGN 15
dB@3k seed 1 it read 0.828×. `main` itself re-run on the same tree that night gave 2659.8 bps where the afternoon
gave 3211.6, with the same venv (numpy 2.5.3, scipy 1.18.1), the same station config, no peer memory and the same cost
table. Four runs that night agreed with each other, and machine load (bench-b, loads 6–9) moved nothing.

## The trace

The first record that differs between the two runs is station B's first key-down: it plays the same 95,520 samples
from 6.04 s and ends at 8.25 s in the afternoon, 8.26 s at night, one 10 ms medium block later. Everything after it
moves.

Lockstep's clock (`stacksim/vclock.py`) reads `monotonic = base_mono + elapsed`, where `base_mono` was the host's real
`time.monotonic()`, its uptime. A station waits out a play as `netsd.wait` does: the end minus now, ceil'd to samples.
Both stamps are rounded to the float grid of `base_mono`, whose spacing doubles at each power of two. True waits are
whole samples, so `ceil` sits on an exact integer, and the rounding noise decides between n and n + 1. When n + 1
crosses a block's edge, the wait takes one more block. The mini's monotonic clock read 511,181 s at the afternoon run
and 532,143 s at night: it crossed 2¹⁹ = 524,288 s (6.07 days) at about 19:03.

## The test

One machine (bench-b, tree `fb-olla`), WGN 15 dB@3k seed 1, 60 kB, the clock base set by a diagnostic switch:

| base | binade | goodput (bps) | span (s) |
|---|---|---|---|
| the host's own, 132,313 s | [2¹⁷, 2¹⁸) | 3211.6 | 189.21 |
| 200,000 | [2¹⁷, 2¹⁸) | 3211.6 | 189.21 |
| 400,000 | [2¹⁸, 2¹⁹) | 3211.6 | 189.21 |
| 600,000 | [2¹⁹, 2²⁰) | 2659.8 | 220.28 |

The base's own bits do not matter, because `base + e` rounds `e` onto a grid set only by the base's exponent. That
is why runs repeat exactly within a binade. Different binades can differ: at seed 5, [2¹⁷, 2¹⁸) read 3209.2 and
[2¹⁸, 2¹⁹) read 3211.6.

## The fix

At install, `VirtualClock.pin_origin` sets the station process's monotonic time to `MONO_ORIGIN_S = 3·2¹⁷` s on
every host. The offset applies before and after the capture opens, so the clock stays continuous. 36 h of bring-up
either side keep it in [2¹⁸, 2¹⁹). Tests: `test_a_stations_waits_do_not_depend_on_the_hosts_uptime` (unpinned, the
same plays wait differently at three uptimes; pinned, one sequence) and `test_the_pinned_clock_is_continuous_at_the_switch`.

Verified on the fixed tree (`d5a398c0`), WGN 15 dB@3k, 60 kB:

| | mini (uptime past 2¹⁹ s) | bench-b (below 2¹⁸ s) |
|---|---|---|
| seed 1 | 3211.6 bps, 189.21 s | 3211.6, 189.21 |
| seed 5 | 3211.6, 189.15 | 3211.6, 189.15 |

The fixed harness reproduces the afternoon runs on the mini and agrees across the two machines (Python 3.12 and 3.13).
The 2026-12-08 cross-machine split at the same cell (2657 against 3212, `g1_d2_2026-12-08.md`) has this shape; whether
it was this cause is not re-checked.

## What it means for evidence already taken

- A lockstep A/B run on one machine in one campaign compares like with like, unless the host's uptime crossed a power
  of two between the arms. The mini crossed 2¹⁹ s on 2026-12-10 at about 19:03. Every pair in the dated records
  before that ran inside one binade per machine, as far as their campaigns' times show.
- The OLLA re-run's first attempt (step2c, 95 of 212 runs) ran on the far side of that crossing. It was stopped and
  re-launched on the fixed clock (step2d), which puts its arms on the same grid as the afternoon baseline the PRD
  registered.
- The rung-1 runs (bench-b, unpinned, [2¹⁷, 2¹⁸), the R1 PRD) pair both arms inside one binade, so they stay valid.
