# The frame-driven receiver, 2026-11-23 afternoon: a differential harness, steps 10 and 10b, and one-seed comparisons that mislead

Dated record; not edited after the fact. Evidence classes `stack-sim` and `sim`. Follows
[`frame_driven_steps7_9_2026-11-23.md`](frame_driven_steps7_9_2026-11-23.md) (step 9 fired falsifier 3's per-cell clause
on five cells and falsifier 5); written during the owner's three-hour absence (CPU, stack-sim and the three machines;
radios off). Branches, none merged or pushed: `rx/fd-harness` (`94885b5` harness, `8631e8e` prior art and PRD),
`rx/frame-driven-step10` (`78bae24` step 10, research commits after it), `rx/frame-driven-step10b` (`ece3b20`).

## The differential harness (instrument)

`FRACTOR_DUMP_ALL_RX` makes a station dump every streaming window's audio and its link as the window opened (the
LDPC matrices and other arrays of 64 KB or more written once per content and pickled by key: ~4 MB a window where the
whole link was 340 MB, ~0.1 s on an M2 Pro); `scripts/fd_diff.py` decodes each window offline with the ungated
whole-window receiver from that state and classes it against the live record, and lists windows resolved ≥ 0.5 s after
their burst's end. It decodes a known-good rung-8 frame 0.07 s into its window (`test_fd_diff`).

Across the 25 harness runs of the afternoon (steps 9, 10, 10b, five cells each plus repeats; every run valid), the
live schedule missed no frame the reference decoded. Where the live SNR is missing the reference's is too: the
window-edge SNR loss is in the audio the window captured, not in the schedule.

## The SNR: research, a draft PRD, an offline prototype

- **Research** ([`prior_art_phy.md`](../reference/prior_art_phy.md) §16): Mercury estimates Es/N0 blindly in-burst
  and fits its thresholds to that estimator; no system read relies on a silence gap. Opening the window at our own
  audio end is rejected: on a rig that interval is still keyed. **PRD**
  [`prd_coherent_inburst_snr_2026-11-23.md`](../reference/prd_coherent_inburst_snr_2026-11-23.md), draft, the owner's
  gate.
- **Prototype** ([record](inburst_snr_proto_2026-11-23.md), `sim`): falsifier 1 holds on all nine coherent rungs on
  both receive paths (AWGN median inburst − gap −0.05…+0.12 dB, p90 ≤ 0.37); falsifier 2 fires as written (its genie is
  the average SNR, which a single frame does not see; against the gap estimate the median holds ±0.45 dB on 26 of 27
  fading cells).
- **Replayed on real session windows** (`scripts/fd_inburst_replay.py`, six harness runs, stack-sim): 54 windows with
  a converged coherent frame, 13 without a gap report (24%), the in-burst estimate reporting on all 13 (6.4–14.8
  dB@4k); where both report (41), median difference −0.04 / 0.00 dB, p90 0.39 / 0.58 dB by batch.

## Steps 10 and 10b (defect fixes, the decode budget)

- **Step 10:** a detected frame's candidate decode tries only the coherent rungs whose frame fits its span.
- **Step 10b:** an expected-first or reply-shape decode drops the coherent rungs a detected frame start in its span
  cuts, keeping a rung whose whole frame fits before that start (the missed-detection fallback).

Late windows (≥ 0.5 s after the burst's end) under the harness, laptop, same five cells:

| build | late windows | total late | worst |
|---|---|---|---|
| step 9 | 4 | 4.2 s | 1.78 s (mpg10 s2's initiator, a rung-13 reply) |
| step 10 | 3 | 4.3 s | 2.48 s (the same window) |
| step 10b | 3 | 2.9 s | 1.33 s (the same window) |

Step 10's restriction leaves the one remaining failing pass at full price; 10b removes two reply-shape decodes from the
worst window and keeps the expected-first one by design. 10b's mpp15 s2 late window (0.90 s) is a 27-frame burst that
decoded on time and closed 0.9 s later, not a decode the schedule ran late; untraced.

## The bench-b's step-10 grid is not a comparison

The step-10 grid (arm T, 22 runs, all valid and bit-exact) read 0.985x main's geometric mean, six cells firing the
per-cell clause (mpm10 s2 0.36x) and CPU per session-second 1.26x. **It ran on battery with Low Power Mode on**
(`pmset` log: battery from 13:05:58), against main's arms of the morning, which ran from 08:36 on mains. On the two
cells where main ran on both (08:19–08:36 on battery), its goodput agreed within 2%, so the goodput comparison may stand;
the CPU comparison does not (Low Power Mode raises the CPU time of the same work). The 10b grid was stopped after its
first run and restarted as matched pairs (10b and main back to back per cell, arm N3); in progress.

## One seed per cell measures fade luck

Main repeats itself exactly on one machine (the morning's two passes agree within 0–2%), because its timing repeats
and so does the stretch of fade it meets. Any change rerolls that: main itself, same seed, moved 20–41% when a late
block shifted its timing (Mac mini void retries: mpg15 s3 936 → 666, mpg10 s7 1328 → 1591, mpg10 s9 1142 → 1379; void
runs, so not goodput evidence, only its sensitivity), and differed across machines (mpg10 s5: 637 laptop, 988 Mac mini).
Step 9 on the same cell under the harness's ~0.1 s per-window shift: mpg10 s1 1612 → 1946, wgnm2 s2 150 → 229.

A paired multi-seed comparison on one machine (laptop, mains, seeds 3–8, 10b and main back to back, all valid and
bit-exact):

| cell | 10b / main per seed | median | geometric mean |
|---|---|---|---|
| mpg10 | 1.59, 0.68, 2.75, 1.00, 1.35, 1.03 | 1.19 | 1.27 |
| mpg15 | 2.60, 1.02, 1.03, 1.02, 1.01, 1.33 | 1.03 | 1.24 |

On the two cells where one-seed comparisons fired the per-cell clause (step 9 mpg10 0.83 / 0.94; step 10 mpg10 0.82 /
0.58, mpg15 0.86), six paired seeds put 10b ahead on the median. A second set (mpm10, mpm15, mpp10) is running.

## What follows

- Falsifier 3's per-cell clause, as registered, reads one or two seeds and so fires on luck as readily as on a
  mechanism. A paired multi-seed form (the per-cell median of paired ratios over N seeds, a bar on it) would separate
  them; re-registering it is the owner's call, and has to be done before the next grid is read.
- The in-burst SNR's evidence for the gate: falsifier 1 holds, the replay recovers every missing report; falsifier 2
  needs re-registering against the gap estimate (owner).
- Steps 10 and 10b are defect fixes with a modest measured effect on lateness; their grids are pending on matched
  conditions.
