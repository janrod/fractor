# B1, a second try: the Doppler reading, then a run that can resolve the gain

Status: the first PRD's §7.3 (PA width) holds on both rigs 2026-12-12 (`RF-bench`): FTX-1F B1 2620/2630 Hz against rung 12's 2620–2630 ([record](../bench_results/watchdog_lock_width_bench_2026-12-12.md)), IC-7300 2530/2540 against 2530–2540 ([record](../bench_results/ic7300_width_a13_b1_2026-12-12.md)); §7.4's bench flight and the landing are the owner's. Before: Step C done 2026-12-12 (`stack-sim`, [record](../bench_results/b1_stepC_2026-12-12.md)): T1′ holds (MPP 15 1.144× [90% 1.104–1.187], MPP 20 1.136× [1.087–1.188]), T2 holds (lowest MPP 10 0.992×), T3 holds (690 of 690 after one start fault re-run under the 00:38 rule), B1-1's second clause holds (0 of 444 B1 bursts before a reading); next the first PRD's §7.3–7.5, the owner's. Before: Step A done 2026-12-11 ([record](../bench_results/b1_stepA_doppler_spacing_2026-12-11.md)): the under-read is the snapshot spacing (the station's `dt` is the mean cluster gap, B1's true spacing across back-to-back frames 5.8% shorter); corrected, B1 reads 0.965 Hz (90% 0.933–1.032) on the chain, A1 holds at its anchor cell, selection ruled out; the same defect reads `main`'s rung 0 about 8% low. Step B is B-wait by §6 item 3's rule. Before: GO, now beside the alpha (owner 2026-12-11, through questions): Steps A–B on an idle CPU, Step C queued on the Mac mini; T1′ at 1.10× with the interval clause unless the owner changes it before Step C. Before: proposed 2026-12-11. The falsifiers in §5 are registered before any
build or run. Before: B1 did not land as built (owner 2026-12-11; [the first PRD](prd_fast_fading_top_rung_2026-12-09.md)).

## 1. What is measured

B1 is rung 12's 16-QAM r1/2 frame carrying PACTOR-4's pilot geometry (32 pilots per 207 data symbols): 3218 bps where
rung 12 carries 2678, for at most 0.49 dB more SNR (`passband-sim`). In slot 9, flown where the Doppler is unknown or
above 0.15 Hz (arm G), the OLLA-fixed run at seeds 1–8 read as follows (`stack-sim` lockstep,
[record](../bench_results/olla_pin_rerun_2026-12-10.md)):

* MPP 15 1.138× (T1's bar 1.15, so T1 fired), MPP 20 1.181×, MPG 15 1.111×, WGN 15 1.140×.
* The lowest cell was MPP 10 at 0.974× (T2 holds), and every run was valid and bit-exact (T3 holds).
* MPP 15 per seed spans 0.854–1.486×. Seeds 6 and 8 each lost one whole 13.8 s burst early, about 31 s each, and
  those two losses are the gap to the bar.

So the first try did not show B1 failing. It showed eight seeds cannot place the MPP 15 gain within ±0.14 (a rough
spread of 0.2 per seed): a 1.138× reading and a 1.15× bar are not distinguishable at that count. Two receiver-side
facts also stand, untraced:

* **B1's first Doppler reading arrives after three bursts.** It has 11 channel snapshots a frame (0.116 s apart)
  against the tracker's 300-snapshot minimum, where rung 12 has 42 and reads after one burst. B1 missed 5 of 67
  bursts before its first reading (7.5%) and 1 of 83 after (1.2%), Fisher p = 0.09.
* **On the chain B1 reads about 10% low.** Through `ccir_poor` at +15 dB@4k its final reading has a median of
  0.896 Hz against rung 12's 1.000 Hz (`passband-sim`, 8 seeds). With ideal taps the tracker reads both without
  bias, so the cause sits between the pilots and the tracker.

## 2. Research

* **The baseline copied is PACTOR-4's pilot density**, unchanged from the first PRD. What the incumbents do for a
  Doppler estimate on sparse pilots is not in `prior_art_phy.md`. PACTOR-4 and VARA publish no Doppler-driven rate
  rule, so there is no incumbent answer to copy for §3 step B. The step's improvement is measured against our own
  tracker.
* **This repo's tracker** (`DopplerTracker`, the T/2 feed since 2026-11-15) fits a Gaussian Doppler spectrum to the
  per-snapshot channel estimates once 300 have arrived. Its minimum was set on rung 12's snapshot rate, not B1's.

## 3. The solution, in three steps

**Step A, trace the under-read (research, ungated).** On the chain, at known Doppler (0.15, 0.5, 1.0 Hz) and SNR
(+10, +15, +20 dB@4k, `ccir_poor` and `ccir_moderate`), record B1's per-snapshot channel estimates beside the
channel's true taps. The answer is either:
* in the estimates, from fewer pilots per snapshot and so a noisier tap whose fit reads narrow; or
* in the spacing, from the fit's window against a 0.116 s snapshot interval.

The output is a bias curve per SNR and Doppler, and the fix it points to.

**Step B, the first reading.** Two candidates; Step A's curve picks between them:
* **B-wait:** B1 does not fly until the receiver has a reading (rung 12 until then). This costs B1's gain on a
  session's first three bursts and removes its early-burst exposure. It changes the selection rule only.
* **B-time:** the tracker's minimum becomes a span of time rather than a count, with the variance of the reading at
  B1's snapshot rate measured first. It changes the tracker for every rung, so rung 12's reading must stay
  decision-identical.

**Step C, a run that can resolve the gain.** Before any session, estimate each fading cell's seed spread from the
first try's per-seed ratios. Choose the seed count so that the 90% bootstrap interval of the seed-summed ratio at
MPP 15 and MPP 20 has a half-width of 0.05 or less. A hypothesis puts this at about 32 seeds; the number is computed
and written into §5 before the run. Then run `main` against B1 with Steps A–B on the fading cells and T2's guard
cells, one machine and one campaign (`lockstep-pairs-same-machine`).

**Then, unchanged from the first PRD §7.3–7.5:** −26 dB width through the PA on both rigs, the bench in both
directions, and the landing items.

## 4. Costs

* Steps A and C are CPU only. Step C at 32 seeds is about four times the first try's 70 minutes on the Mac mini (an
  estimate).
* B-wait changes when B1 flies, nothing on the wire. B-time touches every rung's Doppler reading.
* A landing is still a wire revision of the ladder (slot 9) and deletes rung 9. The alpha does not wait (owner
  2026-12-10).

## 5. Falsifiers, registered before any run

* **A1 (the trace is valid):** rung 12 through the same harness reads within 0.03 Hz of the truth at 0.15–1.0 Hz,
  as the record found. If it does not, the harness is wrong and nothing it says about B1 counts.
* **B1-1 (the fix works):** on the chain, B1's reading at 1.0 Hz `ccir_poor` +15 dB@4k has a median within 5% of the
  truth, and its first reading arrives within one burst (B-time) or B1 keys no burst before one (B-wait).
* **B1-2 (no harm to rung 12):** under B-time, `main`'s lockstep phase C grid is decision-identical, every cell.
* **T1′ (the gain, Step C):** at MPP 15 and MPP 20 the seed-summed ratio is at least 1.10×, and the 90% interval's
  lower bound is above 1.00×. Either clause missing fires it. 1.10 replaces 1.15 because it sits at the first try's
  MPG and MPP readings; the bar is the owner's to set before the run.
* **Step C as run (registered 2026-12-11 before it starts):** 32 seeds. From the first try's per-seed pairs
  (bootstrap of the 8, `~/fractor-bench-data/2026-12-11_spc/seedcount.py`), the 90% half-width at 32 seeds is 0.045
  at MPP 15 and 0.031 at MPP 20 (0.052 and 0.035 at 24). Lockstep `stack-sim` on the Mac mini, one tree for both arms
  (`b1-stepc` `8d91209b9`: the first try's tree `578a1e3c6`, plus the spacing fix and B-wait). Arm M: switches off. Arm
  B: `FRACTOR_FFT_ARM=b1`, `FRACTOR_FFT_SLOT=9`, `FRACTOR_FFT_GATED=1`, `FRACTOR_FFT_BWAIT=1`. Cells: Step 2b's, the
  fading cells at seeds 1–32 and WGN at seeds 1 and 5–8 (690 runs). B1-1's second clause is read there: no B1 burst
  keyed before the commanding receiver has a Doppler reading.
* **T2 (no cell loses):** no cell's seed-summed ratio below 0.95×.
* **T3 (validity):** every run valid, delivered and bit-exact.

## 6. Owner decisions asked for

1. **GO on Steps A and B's trace** (CPU only, no default or wire change). Recommended: after the alpha's tag, unless
   a CPU slot is idle before it.
2. **T1′'s bar:** 1.10× with the interval clause (recommended), or keep 1.15×.
3. **B-wait or B-time:** decided on Step A's curve. B-wait is recommended if the under-read has a separate fix,
   because it touches nothing but B1.

## 7. The spacing fix on `main` (added 2026-12-11, registered before any run)

Step A found the Doppler feed's spacing defect on `main` too
([record](../bench_results/b1_stepA_doppler_spacing_2026-12-11.md)). It is a defect fix, ungated, on
`fix/doppler-snapshot-spacing`: the feed hands the tracker the frame's length over its clusters. On ideal taps at
each rung's true cluster times (`sim`, ~13 s bursts, 40 seeds), rung 0 moves 0.925 → 1.006 of the truth at 0.5 Hz
and 0.897 → 0.974 at 1.0 Hz, rung 15 0.964 → 1.005, rungs 2–13 within 1.5%. Step A's record inferred rung 0's bias
from the spacing ratio alone and placed it at the 0.15 Hz gate; at 0.15 Hz every rung reads 6–18% low with or
without the fix, which is the tracker's calibration at low Doppler, not the spacing, and keeps the gated rungs
locked (a separate item).

Its decision effect is measured before any merge: lockstep `stack-sim` on the Mac mini, `main` against the fix, one
campaign and one station `.env`, Step 2b's grid (WGN 5–30 at seeds 1 and 5–8, MPG and MPP 5–20 and MPP 3 kB at
seeds 1–8, 105 runs an arm).

* **SP1 (no harm):** no cell's seed-summed goodput ratio (fix over `main`) below 0.97×, and the geomean over cells
  at least 0.99×.
* **SP2 (validity):** every run valid, delivered and bit-exact.
* **SP3 (where it moves, read, not a bar):** the runs whose decisions differ, and whether each traces to a Doppler
  reading crossing the 0.15 Hz gate.

*Run 2026-12-11 ([record](../bench_results/doppler_spacing_lockstep_2026-12-11.md), `stack-sim`):* SP1 and SP2 hold
(every cell 1.000×, 210 of 210 valid and bit-exact). SP3: 109 of 110 pairs decide identically, the other differs by
0.02 s of timing. The readings move by about 0.5% and cross no gate, so the fix is decision-neutral on `main`. The merge
is the owner's.
