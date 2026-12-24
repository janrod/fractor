# PRD — a data-aided in-burst SNR for the coherent rungs (BACKLOG 2q follow-up, frame-driven receiver)

**Status: Approved 2026-11-23 (owner GO: "I want to take the SNR fix on"; falsifier 2 re-registered against the gap estimate before any build, [DECISIONS](../DECISIONS.md)); building on branch `rx/frame-driven-step11`, on step 10b.** Prototyped offline (`sim`): falsifier 1 holds, falsifier 2 fires as written, its average-SNR reference the owner's call ([record](../bench_results/inburst_snr_proto_2026-11-23.md)). Research in
[`prior_art_phy.md`](prior_art_phy.md) §16; the evidence that raised it in
[`frame_driven_steps7_9_2026-11-23.md`](../bench_results/frame_driven_steps7_9_2026-11-23.md).

## 1. The problem, measured

The coherent family reports SNR only from a noise gap before the preamble, and withholds it (NaN) when the gap holds
fewer than 151 ms of noise (`modem/otalink.py` `_snr_estimates`, `modem/snr.py` `min_report_gap_samples`; the rule's
own defect record: a window opened 7–27 ms before a burst read ~+8 dB high on air, 2026-09-15). The frame-driven
receiver (step 9) resolves a frame at its end and replies at once, so the peer's 0.3 s lead silence now often begins
before the other station's window opens, about 0.3 s after its own audio ends (playback drain 0.22 s, PTT release
0.08 s). On the 2026-11-23 grid (`stack-sim`, 66 valid runs):

- a coherent window's SNR is missing on 29 of 29 windows whose preamble starts 0–0.15 s after the window opens and on
  56 of 83 at 0.15–0.3 s (main: 4 of 20 at 0.15–0.3 s); on 45% of step 9's single-frame windows (main 21%) and 7 of 91
  bursts (main 1 of 146);
- a session that cannot read SNR cannot upshift: mpp15 s2 stayed on rung 2 where main moved to rung 12, 0.80x main.

**Why not open the window earlier.** Stack-sim would let the station capture the peer's lead silence (its medium feeds
the receive stream throughout), but on a rig that interval is still keyed: the peer starts as soon as our audio stops
reaching the radio, while our PTT is released only after the playback drains. A fix that needs those samples would
pass stack-sim and fail on air. **Why not slow the reply:** it gives back the turnaround the receiver exists to win.

## 2. The baseline copied, and the improvement

**Baseline (every system read measures inside the burst):** Mercury estimates Es/N0 blindly from each packet's own
symbols, one value a packet, and fits its rung thresholds to that estimator's readings (§16). Fractor's own robust
rungs already measure inside the burst, data-aided, gated on the CRC (`fsk_inburst_snr4k`), and
`AdaptiveLink._window_snr` already prefers an in-burst value over the gap estimate whenever a family supplies one.

**The change:** the coherent family supplies `snr4k_inburst_db` too. On a CRC-valid frame, the decoded bits are
re-encoded to the transmitted symbols x; with the receiver's own final channel fit ĥ (the one its equalizer used),
the noise is the residual r = y − ĥ⊛x over the frame's symbols and the signal the fitted ĥ⊛x, both in the waveform's
−3 dB band as the gap method measures them, corrected for the fit's degrees of freedom, converted to dB@4k by the gap
method's own rule. A window with no CRC-valid coherent frame keeps the gap estimate and its NaN rule unchanged.

**The improvement on the baseline:** data-aided, not blind, so unbiased at low SNR where Mercury's moment estimator is
not; channel SNR, not post-equalizer SINR, because the residual is taken against the channel the receiver fitted
(ISI the fit models is signal, not noise); CRC-gated, so a wrong decode cannot report.

## 3. The cost side

- **No wire change.** The report carries the same quantized SNR; only where it is measured moves.
- **Calibration is the risk.** Every rung's floor and price is a measured crossing in dB@4k against the gap
  estimate's scale (RESULTS, the ladder's chain rows). A new estimator must read the same scale, or the selector moves.
  Falsifiers 1–2 hold it to that.
- **Fading.** A channel that moves within a frame leaves model error in the residual; if the fit is static over the
  frame the estimate reads low on `moderate`/`poor`. The fit to use is the receiver's per-segment one; falsifier 2
  measures it.
- **CPU.** One convolution and a residual over a frame already decoded: small against the decode; measured, falsifier 5.
- **Forecloses nothing:** the gap estimate stays the fallback and the demodulator's noise variance is untouched
  (decoding bit-identical).

## 4. Falsifiers, written before any build

Run on `sim` / `passband-sim` channels with a genie SNR, then on the differential harness's dumped windows
(`scripts/fd_diff.py`, `stack-sim`), then the grid.

1. **Agreement on AWGN:** coherent rungs 0–3, 10–13, 15 at their flown range, 0–25 dB@4k, windows with a full gap: the
   in-burst estimate's median minus the gap estimate's within ±0.3 dB per rung and SNR point, p90 |difference| ≤ 1.0 dB.
   Wrong if any rung misses either.
2. ~~**Fading bias no worse than the gap's:** Watterson `good`, `moderate`, `poor` at three SNRs per rung, against the
   genie channel SNR: the in-burst median bias within ±0.5 dB, and no larger in magnitude than the gap estimate's on
   the same frames. Wrong if either fails on any cell.~~ **Re-registered 2026-11-23 (owner), before any build:** its
   genie is the average SNR, which a single faded frame does not see (the gap estimate itself misses it by > 0.5 dB on
   15 of 27 cells, [record](../bench_results/inburst_snr_proto_2026-11-23.md)). On Watterson `good`, `moderate`,
   `poor`, the in-burst median minus the gap estimate's median, same frames, within ±0.5 dB on every cell, p90
   |difference| ≤ 2.5 dB. Wrong if any cell misses either.
3. **The reports return:** on the harness's dumped step-9 windows, the share of windows with a CRC-valid coherent frame
   and no reported SNR falls from step 9's 45% to at most 5%. Wrong otherwise.
4. **The session:** the bench-b grid re-run (both seeds, main twice): falsifier 3 of the frame-driven PRD as written,
   and mpp15 s2 no longer below 0.95x main's lower run. Wrong if mpp15 s2 still fires or any cell that held now fires.
5. **CPU:** coherent receive CPU per frame up by at most 2% on the grid's cells (`time.process_time`, BLAS pinned).

### 4.1 Step 11 measured; the estimator's fit refined, written before its sweep (2026-11-23 evening)

Step 11 (`3512682`, the built receiver, T/2 path, seeds 1–8): falsifier 1 holds on every rung; **falsifier 2 fires** as
re-registered on 3 of 27 fading cells (rung 15 `moderate` −0.91 dB, rung 15 `poor` −1.82 dB and p90 3.69 dB, rung 0
`poor` p90 2.69 dB). The physics, not the numbers, names the cause: each block fit holds the channel constant over
±`dd_window` symbols (128 rows, 64 ms at 2000 Bd); on `poor` (1 Hz) the taps rotate ~0.4 rad across that, and the
fit's model error (~−20 dB relative to the signal) counts as noise, so the estimate cannot read much above ~20 dB where
rung 15 flies. **The refinement:** the estimate's fit becomes a first-order basis expansion, each tap a value plus a
slope in time across its block (the standard model for a channel that varies within a block), twice the parameters,
the model error pushed to second order; the dof correction counts 2L. The decoder's own fit is unchanged.

**Falsifiers for the refinement, written before its sweep:** falsifiers 1 and 2 as registered above, on the built
receiver's T/2 path and the symbol-spaced path, on **seeds 9–16** (none of which any sweep has read), the same nine rungs,
channels and SNRs. Wrong if either fails on any cell. Falsifier 5 is read on the session grid, as registered. If the
refinement fires, the in-burst value is used only where the gap rule withholds a report (the fallback), and that
returns to the owner.

### 4.2 The fallback (owner 2026-11-23), its falsifier written before its sweep

The refit's S2 fired (rungs 0–2 `moderate`, +0.56…+0.63 dB against the gap estimate), and per-frame truth showed the
gap estimate is the better measurement wherever its gap exists (gap − truth −0.03…+0.08 dB, p90 ≤ 0.26; in-burst
−0.17…+0.41, p90 ≤ 0.92; seeds 9–16, T/2). **Design:** `AdaptiveLink._window_snr` keeps the robust in-burst value first,
then the gap estimate, then, only when no gap estimate exists, the first CRC-valid coherent frame's in-burst value.
**S6, the fallback's falsifier (sim, seeds 17–24, none read by any sweep):** every coherent rung, AWGN and CCIR
`good`/`moderate`/`poor`, 0–25 dB@4k, frames captured with 10 ms of audio before the preamble (below the 151 ms rule, so
the gap estimate is withheld): the in-burst value minus the frame's true SNR (the noiseless rerun) has a median within
±0.5 dB and a p90 |difference| ≤ 1.0 dB on every cell, and the gap estimate is withheld on every such frame. Wrong if
any cell misses.

### 4.3 S6 measured; the fit's next order, written before its sweep (2026-11-23 night)

S6 (seeds 17–24, `d96a1d5`): the gap estimate was withheld on every frame and the medians held (−0.46…+0.27 dB), but
**S6 fires on its tails**: p90 1.09–1.31 dB on rung 0 `moderate`/`poor` and rung 3 `poor` (T/2; symbol-spaced 1.09
and 1.14 on two of them). The physics names the next step of the same model: on `poor` (1 Hz, 2 ms) a tap's rotation
across a ±64-symbol window is curved, not straight, so a value-plus-slope fit leaves second-order model error on some
frames. **The step:** each tap a value, a slope and a curvature across its window (3L parameters), the hat-matrix
unbiasing unchanged. **Falsifiers, written before the sweep, on seeds 25–32 (none read):** S1 as registered (frames with
their full gap: in-burst − gap median ±0.3 dB, p90 ≤ 1.0 dB on AWGN) and S6 as registered (frames with a 10 ms gap:
in-burst − truth median ±0.5 dB, p90 ≤ 1.0 dB on every cell), both receive paths. Wrong if either fails anywhere. If it
fires, the fallback stays the first-order fit with S6 recorded as fired, for the owner (option B).
**Measured (seeds 25–32): S1 holds, S6 fires on rung 0 `moderate`/`poor` (p90 1.04–1.24 dB); the fallback stays first order, the choice the owner's ([record](../bench_results/inburst_snr_fallback_2026-11-23.md)).**

## 5. Gate

Owner go/no-go, to [`DECISIONS.md`](../DECISIONS.md). On GO: build on `rx/fd-harness`'s successor branch, falsifiers
1–2 first (they need no session), then 3–5.
