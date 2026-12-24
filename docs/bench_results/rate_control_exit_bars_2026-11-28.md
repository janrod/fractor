# Rate control's exit bars for the alpha: 2j and 2k against `main` (2026-11-28)

Dated record; not edited after the fact. Evidence class `sim` (protosim) and `stack-sim`. Owner 2026-11-28 (agreed):
2j and 2k close for the alpha by written bars that `main` is measured against; steps 2 and 3 of rate control revision 3
(the incumbent copies) follow the alpha as improvements. A bar `main` misses keeps its item an alpha defect, fixed in
phase 2 (no known defect ships).

**Written before any run of `main` against them.** Known when writing: step 2's record measured an earlier `main` on
the −13 dB fade cell (in-fade bytes 108–972 B a seed, [record](v9_r3_step2_2026-11-26.md)), and TP1's record its
static cells ([record](train_price_2026-11-13.md)). The bars come from each defect's own statement, not from those
numbers; the one reference run made while writing them (the {3, 14} ladder, fade cell, seed 0: 756 B) checked that the
instrument runs.

**The tree measured:** `main` with one decider merged (`merge/1d-1128`, `d0451586`, frame v9), the `main` the alpha
builds on. **The reference:** the same cell and seed with the ladder restricted to two rungs, the anchor (rung 3) and one
other (`Scenario.rungs`), for every other rung; the best such ladder per cell is what a selector that always picks the
right rung would approach. Taking the best of 15 noisy means biases the reference up, which makes the bars stricter.

## 2j, the deep-fade rung lock

The defect: a −13 dB fade sits on rung 7 (FER 0.69) while rung 14 carries it at 0.01.

- **J1:** on protosim `fade+6-to--13@10s`, 16 seeds, `main`'s summed in-fade bytes (received from 30 s to the 610 s
  lift) ≥ 0.9× the best reference ladder's, and at most 2 of 16 seeds below 0.5× that ladder's same seed.
- **J2:** every `main` session on the cell completes bit-exact with no invariant broken.
- **J3:** `fade+6-to--18@10s`, 16 seeds: every session completes bit-exact with no invariant broken (no ladder carries
  −18 dB, so no ratio).
- **J4:** stack-sim lockstep, the fade campaign's fade13 cell (`moderate`, 20 kB, `0:6,60:6,62:-13,662:-13,664:6`),
  seeds 1 and 2: both delivered bit-exact.

## 2k, the train price

The defect: robust trains are priced as one frame, so at −6 dB on `moderate` a session flew 29 one-block rung-9 turns.

- **K1:** on protosim's static `moderate` cells at −3, −4, −5, −6, −7 and −8 dB@4k (3000 B, 16 seeds), `main`'s mean
  goodput on each cell ≥ 0.9× the best reference ladder's.
- **K2:** every `main` session on those cells completes bit-exact with no invariant broken.

## Results

### The grid (10:08, the Mac mini, `d0451586`, 1808 protosim sessions, `sim`)

**The K reference is void.** Every two-rung ladder on every static cell failed to complete, 0 of 16 sessions on each
of 15 arms, while `main` completed all of its. A {3, r} ladder cannot open a session at −3…−8 dB: establishment climbs
the robust CONNECT tiers, which the ladder removes. The fade cell's reference opens at +6 dB first and completes 16 of
16, so J1's reference stands. K1–K2 as written have no verdict.

**K re-registered (10:09), before `main` runs on the new cells.** The same six levels, each opened at +6 dB: the
channel held at +6 dB to 10 s, ramped to the level by 12 s and held there (3000 B, 16 seeds). The metric for every arm
is the bytes delivered after 30 s over the time from 30 s to completion. K1: `main` ≥ 0.9× the best {3, r} ladder on
each cell; K2: `main` completes bit-exact with no invariant broken; each ladder must complete at least 12 of 16 for its
mean to count. `main`'s static numbers from the void grid (230, 150, 94, 93, 83, 86 bps at −3…−8 dB) are known while
writing; its numbers on the new cells are not.

**Amended (10:10), before the run:** 30000 B, not 3000 B. A check on seed 0 at −6 dB found 3000 B compresses to 950
wire bytes, of which the +6 dB opening carries 946 by 30 s (`main`; 432 on the {3, 14} and {3, 8} ladders), leaving the
metric nothing to measure. The check saw `main` finish its last 4 bytes, nothing else of the new cells.

### J1–J3 (10:08, the grid above, `sim`)

| bar | `main` | verdict |
|---|---|---|
| J1, in-fade bytes ≥ 0.9× the best ladder, ≤ 2 of 16 seeds below 0.5× | 8795 B against {3, 14}'s 12096 B, **0.727×**; 5 of 16 seeds below 0.5× (108, 113, 143, 251, 138 B against 756 B a seed) | **fails** |
| J2, the −13 dB cell complete and bit-exact | 16 of 16 | holds |
| J3, the −18 dB cell complete and bit-exact | 16 of 16 | holds |

The next ladders behind {3, 14} carried 3348 B ({3, 7}) and 1720 B ({3, 4}). `main` beat the {3, 14} ladder on 7 of 16
seeds (up to 972 B), where it found rung 7 delivering, and lost the 5 by the margins above. Seeds 0–7 read as step 2's
"base + fix" row did on the tree before one decider: this cell's decisions did not change with the merge.

### K1–K2, re-registered (10:11, the Mac mini, `d0451586`, 1536 sessions, `sim`)

Wire bytes after 30 s over the time from 30 s to completion; a ladder's mean counts if 12 of 16 sessions complete.

| cell | `main` | best ladder | ratio | verdict |
|---|---|---|---|---|
| opened −3 dB | 30.3 bps | {3, 7} 28.0 | 1.082 | holds |
| opened −4 dB | 30.6 bps | {3, 8} 52.4 | **0.584** | **fails** |
| opened −5 dB | 30.5 bps | {3, 7} 32.4 | 0.942 | holds |
| opened −6 dB | 31.1 bps | {3, 7} 32.3 | 0.960 | holds |
| opened −7 dB | 31.9 bps | {3, 7} 32.3 | 0.988 | holds |
| opened −8 dB | 32.1 bps | {3, 7} 32.0 | 1.003 | holds |

K2 holds: 96 of 96 `main` sessions complete bit-exact. **K1 fails on −4 dB.** `main` reads ~31 bps at every level
from −3 to −8 dB, its 4068 wire bytes after 30 s taking 1015–1122 s on every cell. Traced on −3 dB seed 0
(`rung_history`): after the drop, the initiator flies 41 one-block rung-9 turns from 80 s to 1046 s. On the static −3 dB
cell it flies rung 8 in trains of 9 and 10 blocks and completes in 591 s. That is 2k's defect as BACKLOG states it (one
block a turn, the train never priced), on every opened cell. Only −4 dB misses the bar, because only there does a
ladder's train ({3, 8}) run in the time the bar measures; the flat ~31 bps is the defect on every cell.

**Verdict.** Neither item closes for the alpha: 2j fails J1 and 2k fails K1. Both stay alpha defects for phase 2, with
these bars as the measure of a fix. J4 (stack-sim) runs on the merged `main`.
