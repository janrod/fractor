# Rung 0's 4 dB fading excess: receiver or structure? (2026-10-22)

**Evidence class:** `passband-sim`. Follow-up to
[`g1_ceiling_decomposition_2026-10-22.md`](g1_ceiling_decomposition_2026-10-22.md), which found rung 0
(16-QAM r3/4, `good`) losing **+4.3 dB** on fading beyond its AWGN implementation loss (+4.0 against
its own constellation's ceiling). That is the one coherent rung where the pre-registered rule names a
fading lever. Its gap to 30% of Shannon is 2.2 dB. This record asks where the 4 dB sit.

## Arms

**A, the genie ladder on `good`.** `scripts/run_shipped_genie_ladder.py` (the 2026-10-04 harness,
[record](genie_ladder_shipped_rx_2026-10-04.md)) with `good` (0.5 ms / 0.1 Hz) added to its channels.
Every arm decodes the same received audio, cumulatively handed the true timing, then the true
channel. The 2026-10-04 run read 1.9 dB of receiver work on rung 0, but on `moderate`, at 0.55
delivery and 32 frames on a 2 dB grid. This run is on rung 0's own regime at the G1 criterion
(FER ≤ 0.10, sustained crossing), on a finer grid with more frames.

**B, same rate, lower code rate.** `scripts/run_g1_chain_diversity.py` (station chain, T/2 receiver,
in-process injection, never on the wire) with 64-QAM r1/2 on rung 0's frame added. That is 3 coded
bits per symbol, the same as 16-QAM r3/4, at the shipped 1944-bit code and at the 4× code. Both
16-QAM r3/4 arms re-run beside it on the same seeds, on `good` and AWGN.

## Falsifiers, written before either sweep ran

**A.** Let `R` = the shipped receiver's crossing minus the full-genie (`genie_channel`) crossing on `good`.
* `R ≥ 3.0 dB`: most of the excess is the receiver (timing on 16-QAM, channel estimation). The
  lever is receiver work.
* `R ≤ 1.5 dB`: at least 2.5 of the 4.3 dB survive every genie. The excess is structural (code,
  equalizer structure), and arm B tests one structural explanation.
* Between: split, reported as measured.
* The harness's own self-test must pass first, and every arm must decode every frame at its +24 dB
  AWGN sanity point. Otherwise nothing is read.

**B.** The hypothesis is that a rate-3/4 code cannot bridge the coded bits lost in a spectral notch.
* It predicts 64-QAM r1/2 (shipped code length) crosses FER 0.10 on `good` **at least 1.0 dB below**
  16-QAM r3/4 on the same harness and seeds, **and** that this fading gain exceeds the AWGN difference
  between the two by at least 1.0 dB (so it is a fading effect, not a better code on AWGN).
* If either fails, the code-rate explanation is falsified as a lever at this rate.
* The 4× pair is reported without a verdict. Rung 0's 4× code gained nothing on `good` on 2026-10-10
  ([record](g1_chain_diversity_2026-10-10.md)).

The two harnesses differ (arm A the bare symbol-spaced `RungLink`, the receiver G1's chain surface
scores; arm B the station's T/2 receiver). Each arm's dB are read only within its own harness.

## Results

### A — the genie ladder on `good` (400 paired frames per point, 1 dB grid, +8…+26 dB@4k)

`run_shipped_genie_ladder.py --rungs 0 --channels good,awgn --arms shipped_rx,genie_timing,genie_channel,symbol_rate
--frames 400 --snrs 8,…,26 --leg ladder --jobs 4` (the `--channels`/`--arms` options added for this run;
the default run is unchanged). Self-test passed first (frame starts to the sample, front end to 1e-15,
mirror 6/6), and every arm decoded 400/400 at the +24 dB AWGN sanity point. The shipped arm crosses at
+18.00 dB on `good`, against G1's chain-surface +17.9: the harness reproduces a known number.

| arm (cumulative) | FER ≤ 0.10 on `good` | stage | AWGN |
|---|---|---|---|
| `shipped_rx` (bare `RungLink(0)`) | +18.00 | — | ≤ +8.0 |
| + genie timing (and noise variance) | +17.16 | 0.84 dB | +8.02 |
| + genie channel | **+16.33** | 0.83 dB | ≤ +8.0 |
| symbol-rate, no passband (reference) | +18.03 | — | ≤ +8.0 |

`R` = **1.67 dB**: between the two pre-set bands, so split. Timing and estimation each cost ~0.8 dB.

* **No receiver reaches 30% on rung 0 on `good`.** The bar is +15.67 dB. The full genie crosses at
  +16.33, 0.66 dB short. Receiver work alone cannot close G1 on this rung.
* **What survives every genie is 2.4–2.7 dB beyond the AWGN loss** (Gauss / CM ceiling: genie floor
  +16.33 against +8.4 / +10.2, L_a 5.2 / 3.7). That structural part is what arm B tests.
* **The timing stage is a high-SNR tail, not a waterfall shift.** McNemar on the same audio is
  favours the genie at +15, +17, +18 and +19 dB (p = 0.0001–0.035); at +12 the shipped arm
  wins 12–2 (p = 0.013), so below the knee the stage is noise. The shipped arm keeps FER 0.017–0.035 at
  +22…+25 dB where the full genie reads ≤ 0.007. The synchroniser reports a late anchor (median one
  symbol) on 37–45% of frames at every SNR on `good`: it anchors on the second path. *Hypothesis:* the
  per-frame alignment absorbs most of that, and the tail is what it leaves.
* The symbol-rate arm, which never sees the passband chain, crosses where the shipped receiver does
  (+18.03). Its own channel estimate loses what the passband path loses, so on rung 0 the passband
  chain adds nothing measurable of its own.

### B — same rate, lower code rate (station chain, T/2 receiver, 400 blocks per cell, 1 dB grid)

`ONLY=r0_ship,r0_q7776,q64r12_ship,q64r12_q7776 CHANS=good,awgn GRID=8:27:1 BLOCKS=400 python
scripts/run_g1_chain_diversity.py out.jsonl` (the `q64r12_*` arms, `GRID` and `RESUME` added for this
run; the run was stopped at 60 cells and resumed with more workers, 152/152 cells, no duplicates).
Every arm decoded 4/4 at +30 dB AWGN first. Crossings by `scripts/read_rung0_excess.py`.

| arm | info bps | `good` FER ≤ 0.10 | AWGN |
|---|---|---|---|
| 16-QAM r3/4, shipped code (rung 0) | 4629 | +16.85 | ≤ +8.0 |
| **64-QAM r1/2, shipped code** | 4378 | **+19.19** | +8.15 |
| 16-QAM r3/4, 4× code | — | +16.59 | ≤ +8.0 |
| 64-QAM r1/2, 4× code | — | +16.78 | +9.33 |

The 64-QAM r1/2 frame carries 5% less (same per-frame preamble, fewer bits), about 0.2 dB in its favour.

**The code-rate hypothesis is falsified.** It predicted 64-QAM r1/2 at least 1.0 dB *below* 16-QAM r3/4 on
`good`. It crosses **2.34 dB above** it, and keeps an error tail to +25 dB (FER 0.017) where 16-QAM r3/4
reads 0.002. The AWGN difference is ≤ −0.15 dB (16-QAM's crossing is censored at the grid's bottom), so
the fading-specific term is ≥ −2.19 dB: the wrong sign by any reading. At 4× the pair is level on `good`
(−0.19 dB) with 64-QAM ≥ 1.33 dB worse on AWGN; no verdict was set for it and none is drawn.

On this harness the T/2 receiver crosses at +16.85 against the bare receiver's +18.00 in arm A. The two
harnesses use different seeds, so that is not a measurement of T/2. It agrees in sign with the paired
2026-10-15 rows (−0.70 dB on rung 0 `good`, [record](top_rows_t2_2026-10-15.md)), whose pricing PRD is
already an open owner item (`DECISIONS.md` 2026-10-15).

## What it means

1. **Of rung 0's 4.3 dB fading excess, ~1.7 dB is receiver and ~2.5 dB survives every genie.** The
   receiver part is timing (0.84 dB, a high-SNR tail from anchoring on the second path) and channel
   estimation (0.83 dB).
2. **No receiver gets rung 0 to 30% on `good`.** The full genie misses the bar by 0.66 dB on the bare
   receiver G1 scores. Receiver work is worth ≤ 1.7 dB against a 2.2 dB gap.
3. **Lowering the code rate at the same spectral efficiency is a dead end** at the shipped length (2.3 dB
   worse). The structural 2.5 dB is not the code rate. *Untested candidates*, not proposals: interleaving
   across a burst's frames (the only time diversity a 0.1 Hz fade allows inside the 15 s cap), and the
   16-QAM equalizer itself at T/2 on `good` beyond what the paired rows already show.
4. **For G1 on rung 0 the cheapest dB are scoring, not building.** Scored on the receiver the station
   flies, rung 0's gap shrinks by ~0.7 dB (the open T/2 pricing PRD). That is the owner's call and is
   not made here.

