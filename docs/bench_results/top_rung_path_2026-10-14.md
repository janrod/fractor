# T-qam path, steps 1–2: the full-window slot defect, and what really loses at +20…+22 dB (2026-10-14)

Dated record; not edited after the fact. Owner direction 2026-10-14 (`DECISIONS.md`): fix what made
rung 27 lose, in order, before a fresh landing falsifier
([`prd_top_rung_2026-10-14.md`](../reference/prd_top_rung_2026-10-14.md) §7). Evidence class `sim`
(protosim) throughout; rows `results/top_rung_2026-10-14/` (git-ignored).

## Step 1 — the open trace was a defect, and it was not the median loss

The first landing price traced a 50 s stall (`good` +22 dB, 20 kB, seed 7): the responder decoded 5 and
8 of a repeated 9-frame rung-0 burst and never its handoff frame
([`top_rung_2026-10-14.md`](top_rung_2026-10-14.md)).

* **Cause.** The full-window receive sized every decode pass at the newest commanded rung's frame
  (rung 27, 0.77 s), about 5 slots in a 4.35 s window, while the burst flew the previous command (rung 0,
  0.32 s frames). That is the crossing-burst defect fixed in the streaming receiver on 2026-09-15. The
  station's `--legacy-rx` path and the wall-clock simulator, which every protosim window runs through,
  kept it.
* **Fix** (a defect fix, ungated): one rule, `AdaptiveLink.slots_for_span`, for the streaming receiver
  (unchanged behaviour), the simulator and `--legacy-rx`. Regression test
  `arq/tests/test_full_window_receive_sizes_each_pass.py`, shown to fail without the fix.
* **Effect.** Seed 7 with rung 27: 76.8 s → 26.4 s; today's ladder 20.3 s, unchanged.

**The re-price on the fixed simulator** (the T-qam PRD's §5 matrix, 42 scenarios, 16 paired seeds;
reading rule written before the run):

* today's ladder alone (`without`): no scenario's median moved by more than 2%, so the defect did
  not shape earlier protosim verdicts at the median;
* with rung 27: `good` 20 kB 0.782× at +20 dB and 0.900× at +22 dB, identical to the first price;
  1.60× from +24 dB; zero violations. Seed 7's stall was in the tail. By the reading rule step 2
  proceeds, on traces from the fixed simulator.

## Step 2 research — three mechanisms

17 of the 32 sessions at +20 / +22 dB (20 kB, with rung 27) are > 5% slower than today's ladder.
Classified from each session's timeline:

| mechanism | in the 17 | sole cause |
|---|---|---|
| A. the responder's one-frame control lost on rung 27 | 6 | 2 |
| B. rung-27 data frames lost | 10 | 3 |
| C. the block-size re-cut stall (quiet probes, no data) | 9 | 4 |

* **C, traced** (seed 13, +22 dB): one rung-0 frame of nine is lost; the responder's reply carries the
  hole and a command to rung 27, a 1458 → 5184-bit block change. A re-cut lands only on a *current*
  acknowledgement (frontier one past the highest chunk sent; the F2 stale-ack guard), the hole keeps
  every acknowledgement short of current, and no data flies while the re-cut is pending. The ends
  trade heard KEEPALIVEs for 14 s until the quiet-probe escape (3 data-free turns).
* **A and B** are the cost of flying a long-block rung at FER ≈ 0.21. C multiplies B: a lost rung-27
  frame brings a command back to rung 0 with a hole outstanding.

## Step 2, Step 0 — the re-cut stall, ladder-wide (reading rules in [`prd_block_boundary_2026-10-14.md`](../reference/prd_block_boundary_2026-10-14.md) §4)

`scripts/run_recut_stall_oracle.py`: the same 42 scenarios, 16 seeds, both arms; every initiator turn
that flies a quiet probe while a re-cut is pending is charged the time to its next key-down.

| scenario (today's ladder) | median stall share | worst session |
|---|---|---|
| fade to −18 dB, 20 kB | **36.6%** | 45.7% |
| fade to −13 dB, 20 kB | 7.0% | 14.2% |
| fade to −6 dB, 20 kB | 3.2% | 6.5% |
| `static+12` with 20% loss | 0.0% | 54.4% |
| every QAM cell, both channels | 0.0% | up to 49.2% (`good` +18, 20 kB) |

* **C is worth building** (median ≥ 10% in a scenario): it holds, in the deep fade. A traced seed
  waits through a 3888 → 972-bit re-cut and then a 972 → 96 one: 57 probe turns of about 10 s
  across the fade. It is probing time, not time lost; little could be delivered at −18 dB anyway.
* **C is not what blocks rung 27 at +20 dB**: with the stall removed (an upper bound) the fired cells
  read 0.865× (+20 dB) and 1.016× (+22 dB). The +20 dB loss is mostly the selection question.
* Zero invariant violations.

