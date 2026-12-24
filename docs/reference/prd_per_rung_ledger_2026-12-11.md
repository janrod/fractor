# Per-rung delivery evidence where OLLA cannot learn (BACKLOG 38c): Step 0, a replay of the sky corpus

Status: parked 2026-12-11. Step 1 done ([record](../bench_results/ledger_step1_2026-12-11.md), `stack-sim`): S1 and
S2 hold, S3 fires (fading 1.000×, bar 1.02×); every move was on the reply path, the data path never moved. Step 0 done
2026-12-11 ([record](../bench_results/ledger_step0_2026-12-11.md)): L1–L3 hold, and a ledger pooled over every rung
predicts as well. Step 1 GO 2026-12-11 (owner, DECISIONS), §9; its falsifiers registered before any run.
Step 0's original status: draft 2026-12-11 05:00 JST, falsifiers written before any replay.

## 1. The hypothesis

`main` prices a rung on its measured FER surface at the reported SNR plus one OLLA offset shared by every rung
(`RateController.observe`, `arq/rate_control.py`). The offset learns only where it is identifiable, on a rung's
waterfall. Off it (a flat row, or no row: the Doppler unknown or above 0.5 Hz) the loop has no SNR information, and
one rung's losses move every rung's price ([the OLLA pin](prd_olla_pin_2026-12-10.md)). On sky paths the rows are
also wrong: frames failed at 0.288 where the AWGN rows predicted 0.071 (`real-HF` replay,
[SR](../bench_results/fast_fading_sr_sky_2026-12-10.md)).

Hypothesis: where the offset is not identifiable, per-rung decayed delivery predicts the next frame better than the
surface plus OLLA. If it does not on real paths, there is nothing to build.

## 2. Baseline copied, and the improvement

Copied: Mercury's per-rung ledger ([prior art](prior_art_rate_control_2026-11-25.md) A.4): frames asked and heard
per rung, decayed 0.8 a round. Kept: `main`'s surface and OLLA wherever the offset is identifiable. Mercury's whole
selector copied lost 0.484× `main` ([rate control PRD](prd_rate_control_2026-11-25.md) §7), because it discards the
surface; this step adds the ledger only where the surface plus OLLA cannot learn.

## 3. The data (counted 2026-12-11 on the SR re-decode, `~/fractor-bench-data/2026-12-10_sr/sr.jsonl`)

The coherent corpus under `results/active_sounding/`, 2026-09-21 to 2026-11-07, re-decoded through the station's T/2
receiver. A trace is one session at one receiver, its blocks ordered by key-on time.

| | traces | blocks | frames | decoded |
|---|---|---|---|---|
| sky, all | 400 | 2118 | 4514 | 265 |
| sky, traces with a decode, blocks after the first decoded block (rung 1 out) | 79 | 284 | 439 | 97 |
| of those, the rung flown earlier in the trace (the ledger has evidence) | — | 235 | 277 | 63 |
| local (AirSpy) after the first decode | 4 | 11 | 101 | 101 |

The 284 priced sky blocks fall on rungs 10 (167), 3 (74), 2 (16), 11 (10), 12 (9) and 0 (8), across 30 sessions and
14 receivers. Rung 1's blocks are dropped (deleted from the ladder 2026-12-11). The local blocks all decode, so they
cannot test harm on a static path; that is Step 1's (`stack-sim`).

## 4. The replay

Inputs per block, each taken only from earlier blocks of the trace, as a station would have them:
- **The report**: the SNR reading (`snr4k_db`) of the latest earlier block with a decoded frame. The station
  reports only from a decoded burst.
- **The Doppler**: the station's tracker (`estimate_doppler_power_hz`, as the station calls it) fed every earlier
  decoded block's channel snapshots. `sr.jsonl` keeps only total power per snapshot, so Step 0a re-runs the re-decode
  on the bench-b keeping the tracker's reading per block (an instrument, about 2 h on SR's timing).

Three arms, each a predicted delivery probability `p̂` for each frame of the block as flown, set before the block:
- **A (the surface)**: `1 − FER` of the flown rung's row at the report, from a `RateController` built as the station
  builds it, offset held at zero.
- **B (`main`)**: A at the report plus the offset, after `observe_window` fed every earlier block (delivered, lost,
  the flown rung, its report and Doppler). The code is `main` as of `b452a916`, with the OLLA pin fix.
- **C (B plus the ledger)**: where the offset is not identifiable for the flown rung at the report
  (`offset_identifiable` false) and the rung has evidence, `p̂ = (heard + k·p̂_B) / (asked + k)`. Here `asked` and
  `heard` are the rung's frame counts, decayed 0.8 for every block of the trace, and `k = 2` (the prior counts as two
  frames). Elsewhere `p̂_C = p̂_B`.

Where no row prices the flown rung, A and B use the floor rule's convention, fixed before the run and the same for
both arms: `p̂ = 0.90` (1 − `olla_target_fer`) at a corrected report at or above the rung's `snr_floor_db`, 0.10
below it. As a sensitivity, A and B are also scored at 0.95/0.05, and C at k = 1 and k = 4; these are reported but
carry no bar.

Score: the Brier score of `p̂` against each frame's outcome, over the priced sky frames. Intervals use a bootstrap
over traces (traces resampled whole, 10 000 resamples, seed 0).

## 5. Validity, before any arm is scored

1. **Step 0a reproduces SR on the same machine.** The decoded frame count per block equals `sr.jsonl`'s (265 sky
   frames), or every differing block is listed and traced before scoring.
2. **The replay's OLLA is the class's.** A synthetic trace, one 0.8 Hz window billing 25 of 27 lost, moves B's offset
   at most 0.5 dB (the OLLA pin's unit test), through the replay's own feed.
3. **The replay prices as SR did.** On SR's 14 passing sky windows with a reading, A's mean predicted FER on the AWGN
   and `good` rows reproduces SR's 0.071 and 0.254 within 0.005.

## 6. Falsifiers (written before the replay)

| id | the measurement | fires when |
|---|---|---|
| L1 | Brier(B) − Brier(C), all priced sky frames | the 95% interval's lower bound is at or below 0, or the point estimate is under 5% of Brier(B) |
| L2 | per rung, every rung with ≥ 30 priced sky frames | C's Brier exceeds B's by more than 0.01 on any one |
| L3 | the frames where C ≠ B (off the waterfall, with ledger evidence) | fewer than 100: no verdict (L1 and L2 are not read) |

Reported with no bar: Brier(A) − Brier(B), which asks whether OLLA itself helps on sky paths; the fraction of priced
sky frames where the offset is identifiable; and the tracker's Doppler readings per rung.

## 7. What each outcome leads to

- **L1–L3 hold**: per-rung evidence predicts better than `main` on real paths, for the rungs flown. Step 1 is a
  lockstep `stack-sim` build against `main`, with its falsifiers written before it (session goodput, the static-path
  no-harm check this corpus cannot give).
- **L1 or L2 fires**: 38c closes as a dead end on this corpus, recorded in LESSONS with the reading.
- **L3 (no verdict)**: the corpus is too thin. The next step would be a randomized-rung sky flight scored by
  off-policy evaluation (a new PRD, needing the owner on site and a yes for the band), not a build.

## 8. What Step 0 cannot show

- **It measures prediction, not goodput.** A better-calibrated price is necessary for better picks, not sufficient.
  Turn costs, lost commands and probe airtime need two ends (Step 1).
- **Counterfactuals are out of reach.** Each block shows only the rung flown, and the flights rotated rungs on a fixed
  schedule, so the ledger's evidence on a rung is 15–60 s old.
- **The corpus is lopsided.** Rung 10 is 59% of the priced blocks; frames decode at 22%; most receivers are KiwiSDRs
  with their own AGC in the SNR path.

## 9. Step 1: the per-rung ledger in the receiver's command (owner GO 2026-12-11, from options)

**Why per rung, though Step 0 found a pooled ledger predicts as well.** Where no row prices a coherent rung the selector
ranks eligible rungs by raw rate (`RateController._rank`). One pooled delivery number multiplies every rung's rate
alike, so it cannot change which coherent rung is picked; only a per-rung price can.

**Baseline copied:** Mercury's carousel ranks rungs on per-rung measured delivery
([prior art](prior_art_rate_control_2026-11-25.md) A.4). **Improvement:** it acts only where the surface plus OLLA cannot
learn, it can only demote, and the surface stays its prior.

**The change** (behind `FRACTOR_RUNG_DELIVERY=1`, default off; no wire or ladder change):
1. **The ledger.** The receiver of each direction keeps, per rung, frames asked and heard. It is fed on the dead-rung
   ledger's events (`_feed_ledger`): a resolved DATA burst on rung r (asked its announced `burst_len`, heard the frames
   decoded), and an in-session window that decoded nothing while the peer was due on the command (one lost frame on the
   commanded rung). An ambiguous dark window, where the peer may have owed only a detected ACK, is not billed. Each
   round decays every rung 0.8, then adds its own counts (Step 0's form).
2. **The use.** In `_commanded_for`, after the dead-rung step, a gate applies. The commanded rung r must have evidence,
   and its offset must not be identifiable at the report (no row at the command's Doppler, or a flat one). Under the
   gate, each candidate rung c is scored `info_bps × d_c`. Candidates are rungs on the session ladder, not dead, at or
   below r's rate, eligible at the report. `d_c = (heard + k·d0) / (asked + k)` with k = 2, where `d0` is the row's
   `1 − FER` at the report where a row prices c, and 1 otherwise (eligible on the floor rule). A rung without evidence
   scores `info_bps × d0`. The command takes the best. If that is not r, the command is "moved", and the dead-rung
   path's existing handling of a moved command applies (the tier reads the moved rung's floor). It never commands
   above the map's rung.
3. **An instrument** (ungated): the station's `rx` record carries `dlv_moves`, the number of commands the ledger has
   moved this session.

**Cost:**
- A demoted rung stays demoted until its evidence decays: about 0.2 of its weight after 7 rounds of other rungs.
  The return to it is implicit, a probe by decay, so the command can oscillate.
- A moved command shares the dead-rung path's exposure, a stale report beside a moved rung. That path has been
  merged and flown since 2026-11-29.

**Falsifiers (written before any run).**
- **Setup:** lockstep `stack-sim` on the Mac mini, one campaign, both arms from one tree: `main` `53e0a9ac` plus this
  build.
- **Arms:** M, the switch off; L, the switch on.
- **Grid:** Step 2b's cells, payloads, caps and seeds, as the OLLA pin's re-run ran them. That is WGN 30/20/15/10/5 at
  seeds 1 and 5–8; MPG `good` and MPP `poor` 20/15/10/5 at seeds 1–8; MPP 20/15 at 3 kB at seeds 1–8. 105 runs per arm.

| id | the measurement | fires when |
|---|---|---|
| S1 | L against M, each cell summed over its seeds | any cell below 0.97×, or the geometric mean over the 15 cells below 0.99× |
| S2 | every run of both arms | any run invalid, not bit-exact, or capped |
| S3 | L against M, the 10 fading cells (MPG and MPP 5–20, MPP 20/15 at 3 kB) | geometric mean below 1.02× |
| S4 | `dlv_moves` summed over L's fading runs | zero: no verdict on S3 (the change never ran) |

If S1 or S2 fires, the change does not merge as built and the firing cell is traced first. If S3 fires with S1 and S2
holding, the ledger does not earn its place on this grid and 38c parks with both records. A merge is the owner's.

Unit tests (`sim`, in the same commit as the code):
- the ledger's arithmetic against its closed form;
- with the switch off the command is the map's;
- an identifiable commanded rung is never moved;
- an unidentifiable rung delivering 1 of 10 is moved to a slower eligible rung;
- a rung above the map's rung is never commanded.
