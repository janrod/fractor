# Per-rung ledger Step 0: L1–L3 hold on the sky corpus, and a ledger pooled over every rung does as well (2026-12-11, `real-HF` replay)

Dated record; not edited after the fact. Step 0 of the [per-rung ledger PRD](../reference/prd_per_rung_ledger_2026-12-11.md)
(BACKLOG 38c), whose falsifiers were committed before any replay (`f649dba2`). Research, ungated.

## Step 0a: the re-decode, with the Doppler tracker's input kept

The coherent corpus (`~/fractor-bench-data/2026-12-10_sr/root`, 101 sessions, 411 receiver captures) re-decoded on the
bench-b through the station's T/2 receiver (`t2_current`), as SR did, on `main` plus the re-decode fix below. The
driver keeps each block's converged frames' complex channel snapshots from the window that converged the most frames
(the `DopplerTracker`'s input). 411 units in 2160 s on 7 jobs, none raised. The PRD said about 2 h; SR took 40 min.

Launching it found a defect on `main`: rung 1's deletion (2026-12-11) made the re-decode tool raise on every corpus run,
building a receiver for each rung-1 block. Fixed and merged (`0794b07b`, blast radius 263 passed): a reserved index is
not a coherent block.

## Validity (PRD §5), before any arm was scored

1. Step 0a reproduces SR block by block: sky 258 decoded frames in both, local 135 in both, over 1957 blocks; no block
   differs, none is missing, every decoded block kept snapshots (42 × 6 per frame on rung 3, 34 ms apart). The PRD's
   265 counted rung 1's 7 sky frames, which both sides drop. **Holds.**
2. One 0.8 Hz window billing 25 of 27 lost moves the replay's offset 0 → −0.500 dB through its own feed. **Holds.**
3. SR's 16 passing sky windows, 14 with a reading, priced as arm A prices: mean FER 0.0714 on AWGN (SR 0.071), 0.2539
   on `good` (SR 0.254). **Holds.**

## The replay

55 sky traces with a priced block (the PRD counted 79 with a decode: 3 decode only on rung 1, now dropped; of the other
76, 12 reach their first report on their last block and 9 decode with no SNR reading), 280 priced blocks, 419 frames, 97 decoded. Local: 11 blocks, 101 frames, all decoded. Brier per frame,
bootstrap over traces (10 000, seed 0), floor convention 0.90/0.10, k = 2:

| arm | Brier |
|---|---|
| A, the surface | 0.3163 |
| B, `main` (surface + OLLA) | 0.3237 |
| C, B + the per-rung ledger off the waterfall | 0.2176 |
| D, B + one ledger pooled over every rung (a diagnostic added after the first run, no bar) | 0.2184 |

| id | reading | verdict |
|---|---|---|
| L1 | B − C +0.1061, 95% [+0.0293, +0.2167], 32.8% of B | holds |
| L2 | rungs 3 and 10, the only ones where C ≠ B: C better on both (0.3456 → 0.0806, 0.3562 → 0.2550) | holds |
| L3 | 257 frames where C ≠ B | holds |

Per rung (frames, decoded, Brier A / B / C): r0 16, 0, 0.010 / 0.010 / 0.010; r2 63, 14, 0.264 / 0.264 / 0.264; r3 104,
8, 0.338 / 0.346 / 0.081; r10 167, 56, 0.342 / 0.356 / 0.255; r11 42, 12, 0.421 / 0.418 / 0.418; r12 27, 7, 0.217 /
0.217 / 0.217.

Sensitivities, as registered (no bar): at 0.95/0.05 B − C +0.1239 [+0.0383, +0.2472]; at k = 1 +0.1091 [+0.0289,
+0.2209]; at k = 4 +0.0978 [+0.0255, +0.2065]. L1–L3 hold in each.

Reported with no bar:
- **A − B** −0.0073, 95% [−0.0191, +0.0022]: OLLA does not improve the surface's prediction on these paths. B's offset
  sat at a median −0.82 dB (−5.28 to +0.01).
- **The offset was identifiable** on 20 of 419 sky frames (4.8%). A row priced 47; the floor convention priced 372.
- **The tracker** read no Doppler on 249 of 280 priced blocks. Its 31 readings had a median of 0.000 Hz on rungs 3
  and 10 (rung 10's highest 0.423), and were 0.234–0.427 Hz on rungs 2 and 11.

## What it shows, and what it does not

- **The per-rung split adds nothing measurable here.** D − C is +0.0008, 95% [−0.0017, +0.0035] (+0.0004 to +0.0009 in
  every sensitivity). On these traces C's gain is recent delivery on the path, whichever rung carried it. The hypothesis
  named one rung's losses moving every rung's price; this corpus does not show per-rung separation paying.
- **The gain is against the floor convention.** 372 of 419 frames had no row, so A and B predicted a fixed 0.90 or 0.10
  there. Most of those blocks failed: rung 3 decoded 8 of 104 while the convention said 0.90. Any delivery evidence beats
  a fixed step. The convention is the PRD's own construction for scoring a probability. The station's selector there is
  the error-free floor rule, which prices no probability. So L1 measures the information missing where no row prices,
  not a loss the deployed selector is known to take.
- **Caveats:**
  - Only rungs 3 and 10 repeat within traces (the flights rotated rungs on a fixed schedule).
  - Most receivers are KiwiSDRs, and whether a Kiwi hears the path at all dominates the outcome.
  - This is prediction, not goodput (PRD §8).

Next, by the PRD's §7: hold leads to Step 1, a lockstep `stack-sim` build, which is code and so the owner's gate. The
reading above suggests Step 1's arm be the pooled form, delivery evidence off the waterfall, with the per-rung form
measured against it. That is a hypothesis.

Data and scripts: `~/fractor-bench-data/2026-12-11_ledger0a/` on the laptop (`ledger0a.jsonl`, `ledger0a_redecode.py`,
`ledger0_replay.py`, `replay_*.txt`), and Step 0a's run on the bench-b under the same path.
