# The step-up report's §4 campaign on stack-sim (2026-11-21)

Dated record; not edited after the fact. Evidence class `stack-sim`: one local lane on the laptop, AWGN and Watterson
fading in the medium, 10 kB a cell (20 kB on C-ref), two seeds a cell, 40 cells a run. The falsifiers are the
[PRD](../reference/prd_report_step_up_2026-11-14.md)'s §4, written before the build (`35060db`, 2026-11-15). Arms:
U is main, R is main with `FRACTOR_STEP_UP_REPORT=1`. Cells use the PRD's dB@3k (the medium takes dB@4k, −1.25 dB).
F1's S, the station before the Doppler fix, no longer exists, so F1 is not scored; U is today's shipped station.
Drivers and scorers: `~/fractor-bench-data/2026-11-21_bench/stepup/` (`campaign.zsh`, `campaign_b1d1a39.zsh`,
`score_b1d1a39.py`). Frames are counted on the runner's convention (`scripts/stacksim/run.py`): DATA frames the
transmitter keyed against DATA frames the receiver decoded, on the Doppler-gated rungs 0, 1, 11 and 15.

Two runs. The first ran on main `aa9e882` from 16:42 (its later cells on `b49ae6f`, a docs commit). Its one large
loss, R on MPM 15 seed 1 at 0.20× of U, traced to a defect on main, fixed in `b1d1a39` (a detected ACK carried the
receiver's fresh Doppler while the sender rebuilt it with the last full frame's, so the rung maps split across the
0.5 Hz cut). The fix changes both arms, so the whole campaign re-ran on `cab880c` from 21:24; that run is the result.
Two first-run cells were voided for hygiene before scoring (laptop load and a working-tree change); their files are in
`results/stacksim/stepup_2026-11-21/void_2026-11-21/`.

## Result: F2 and F4 hold, F3 fires

| cell (dB@3k) | seed | U bps | R bps | R/U | R gated frames lost | U gated frames lost | R / U rung changes |
|---|---|---|---|---|---|---|---|
| WGN 20 | 1 | 3137.9 | 3121.1 | 0.99 | 0/12 | 0/12 | 1/2, 1/2 |
| WGN 20 | 2 | 3111.9 | 3130.9 | 1.01 | 0/12 | 0/12 | 1/2, 1/2 |
| WGN 10 | 1 | 1720.1 | 1708.6 | 0.99 | 0/9 | 0/9 | 1/3, 1/3 |
| WGN 10 | 2 | 1717.9 | 1718.1 | 1.00 | 0/9 | 0/9 | 1/3, 1/3 |
| MPG 15 | 1 | 1391.3 | 1390.2 | 1.00 | — | — | 0/3, 0/3 |
| MPG 15 | 2 | 2165.6 | 2153.4 | 0.99 | **4/18** | 4/18 | **2/3**, 2/3 |
| MPG 10 | 1 | 1989.3 | 1982.7 | 1.00 | 0/7 | 0/7 | 1/3, 1/3 |
| MPG 10 | 2 | 1565.1 | 1483.5 | 0.95 | **1/6** | 1/10 | **2/3**, 1/3 |
| MPG 5 | 1 | 898.6 | 396.4 | 0.44 | **6/14** | 4/14 | **3/7**, 1/4 |
| MPG 5 | 2 | 420.3 | 604.7 | 1.44 | **3/11** | 1/7 | **5/6**, 6/9 |
| MPM 15 | 1 | 2165.5 | 1724.5 | 0.80 | 0/9 | — | 1/3, 1/2 |
| MPM 15 | 2 | 2167.0 | 2158.3 | 1.00 | — | — | **1/2**, 1/2 |
| MPM 10 | 1 | 1291.8 | 1147.7 | 0.89 | — | — | 1/4, 1/4 |
| MPM 10 | 2 | 966.5 | 1707.4 | 1.77 | 0/9 | 0/6 | 1/3, 3/4 |
| MPP 15 | 1 | 2645.6 | 2644.0 | 1.00 | — | — | 0/2, 0/2 |
| MPP 15 | 2 | 2399.9 | 1899.8 | 0.79 | — | — | 0/3, 1/2 |
| MPP 10 | 1 | 337.8 | 290.2 | 0.86 | — | — | 4/7, 4/8 |
| MPP 10 | 2 | 1612.2 | 1601.2 | 0.99 | — | — | 0/3, 0/3 |
| C-ref | 1 | 367.1 | 341.1 | 0.93 | 0/17 | 0/22 | 3/12, 2/10 |
| C-ref | 2 | 369.3 | 377.5 | 1.02 | 0/22 | 0/22 | 2/10, 2/10 |

Goodput is to delivery. Bold marks a value past an F3 bar (F3 is scored on MPG and MPM only).

- **F2** (R ≥ 0.95× U on WGN 20 and MPG 15): holds, 0.99–1.01×.
- **F3** (on MPG and MPM, gated-rung loss ≤ 10% and rung changes on ≤ 1/3 of data bursts): fires on 5 of 10 cells,
  MPG 15 s2, MPG 10 s2, both MPG 5 cells and MPM 15 s2. On 4 of those 5, U is past an F3 bar too (MPG 15 s2: 4/18
  lost, 2/3 changes; MPG 5 s1: 4/14 lost; MPG 5 s2: 1/7 lost, 6/9 changes; MPM 15 s2: 1/2 changes). Only MPG 10 s2
  fires on R alone (2/3 changes, 1/6 lost, against U's 1/3 and 1/10).
- **F4** (every cell bit-exact): holds, 40 of 40.
- §3.1's C-ref clause (the first coherent burst not lost): holds. Rung 10's first burst decoded 5 of 5 in all four
  C-ref cells, U's as well as R's.

The first run scored the same way: F2 and F4 held, F3 fired on MPG 15 s2, both MPG 5 cells and MPM 15 s2.

## Across the campaign

| run | geometric-mean R/U | median | range | cells below 0.95× |
|---|---|---|---|---|
| first (`aa9e882`, before the fix) | 0.906 | 1.000 | 0.20–1.14 | 6 of 20 |
| re-run (`cab880c`, with the fix) | 0.963 | 0.995 | 0.44–1.77 | 7 of 20 |

On the same cell and arm, the second run's goodput differed from the first's by 0.60–1.39× for U and 0.68–4.10× for R
(geometric means 0.997 and 1.061). The fix lies between the two runs, so this is not pure noise, but it is the size of
the per-cell spread at one or two bursts a transfer.

Where R loses, it loses by picking lower, not by losing frames. On MPM 15 s1, R stepped 13 → 11 → 11 where U stepped
13 → 12 (no frame lost on either). On MPP 15 s2, R kept rung 2 for three bursts where U climbed to rung 12 after one.
On MPG 5 s1, R took seven bursts (rungs 13, 11 ×4, 9, 10) where U took four. A 10 kB transfer is two to seven
bursts, so one held step sets a cell's ratio.

## What it shows

The step-up report delivered every cell bit-exact. It costs nothing on WGN 20 or MPG 15. It fires F3 as written, so by
its PRD the report is wrong. Shipped main is past an F3 bar on 4 of the 5 cells where R fires, so F3 measures the
gated rungs on MPG at least as much as the report. No aggregate shows a gain over main: the geometric mean is 0.906×
before the fix and 0.963× after it, and C-ref's first coherent burst is already safe on main. Default-on, deletion or
a re-registered falsifier is the owner's call.
