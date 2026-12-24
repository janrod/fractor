# PRD — the coherent receiver on long delays (BACKLOG R-eq, top goal 3)

**Status: shipped 2026-10-10** — the widened DD fit is the default on rungs 2–8, 22, 23 (rung 5 with a ±20 window and rung 2 with more passes, 2026-10-11) in both
receivers (owner gate, [`DECISIONS.md`](../DECISIONS.md); [record](../bench_results/req_long_delay_2026-10-10.md)). Open: the 16-QAM rungs'
long-delay floor and 6 ms; an on-air test on a strong dispersive path. Owner goal 2026-10-10 ([`DECISIONS.md`](../DECISIONS.md)). Problem record:
[`coherent_dispersion_sweep_2026-10-09.md`](../bench_results/coherent_dispersion_sweep_2026-10-09.md),
[`cdisp_protosim_2026-10-10.md`](../bench_results/cdisp_protosim_2026-10-10.md) §1.

## 1. The problem, measured

Two equal paths 2.8–6 ms apart floor every coherent rung above 8 at FER 0.17–0.81 even at
+30 dB@4k (`passband-sim`, station chain); rung 22 holds. On air on 2026-10-10 the daytime 40 m path
decoded rung 22 4/576 and rungs 4 and 8 never (`real-HF`). Already excluded: the pilot geometry
(PACTOR-4-like training left rung 4 at 0.12–0.21), the look-back (`tap_lead_max` 8/12), and
acquisition (genie timing is worse).

## 2. Hypothesis: the span the training can afford

The equalizer spans `n_taps = 6` symbols, 3.0 ms at 2000 Bd. A 4.2 ms echo is 8.4 symbols out and
a 6 ms one 12. Least squares on a pilot run needs 2L − 1 symbols, and the runs are 20 (dense) and
12 (lean), so training cannot fit more than 6 taps; that is why `--taps 12` cannot help
(`ladder_floors_2026-10-09.md`). The turbo loop's decision-directed (DD) re-estimate, however,
fits over 2 × 64 + 1 data symbols, enough for any span here.

## 3. Baseline and improvement

* **Baseline copied:** turbo equalization with soft-decision channel re-estimation, the receiver
  structure behind MIL-STD-188-110 data-directed tracking and PACTOR-4's 16-tap (≈ 9 ms) span.
  Fractor already re-estimates from soft decisions, at the trained span.
* **Improvement:** train at the span the pilots afford (6), then widen the DD re-estimate and
  every later equalizer pass to `dd_n_taps` (12 or 16). Receiver only: no pilot, frame or wire
  change. Prototype: `QAMTurboConfig.dd_n_taps` (default `None` = today).
* **Cost:** equalizer CPU grows with the span (the MMSE window is fixed at ±12 symbols); a wider
  DD fit on a short channel adds estimation noise, which could cost on `moderate`.

## 4. Falsifiers, written 2026-10-10 before the sweep ran

Sweep: `scripts/run_coherent_dispersion_sweep.py` (station chain), rungs 0, 2–8 and 22,
two equal paths 2.8 / 4.2 / 6 ms apart at +10 / +20 / +30 dB@4k, and `ccir_moderate` at
0 / 5 / 10 / 20 dB as the control; DD span 6 (shipped) / 12 / 16; 64 blocks per cell, paired seeds.
Script and cells: `results/req_dd_2026-10-10/`.

* **F1 (the lever):** at +30 dB on 4.2 ms, rungs 4 and 8 must reach FER ≤ 0.10 with a widened
  span, from 0.17 / 0.11 shipped. Otherwise span is not the wall and the residual floor is the
  first pass: the DD loop never starts on a frame whose first pass fails.
* **F2 (no regression):** on `ccir_moderate`, no rung's FER may rise by more than 0.03 at any SNR
  where the shipped receiver is ≤ 0.10, and the moderate crossing may not move by ≥ 0.3 dB.
* **F3 (cost):** receive CPU per block (`time.process_time`, BLAS pinned) at most 1.5× shipped.

## 5. Evidence log

* 2026-10-10: paired spot check, rung 4, 4.2 ms, +30 dB, 32 blocks: 24/32 shipped, 28/32 with DD
  span 12 (too few blocks to read).
* 2026-10-10: the sweep of §4, DD span 6 / 12 / 16 (`passband-sim`, 64 blocks, paired; cells
  `results/req_dd_2026-10-10/{disp,mod}_dd*.jsonl`). The span cuts every floor on 2.8 and 4.2 ms by
  a third to two thirds (+30 dB, 4.2 ms, span 12: rung 0 0.81 → 0.59, 6 0.50 → 0.31, 7 0.22 → 0.06,
  8 0.11 → 0.02) and barely moves 6 ms. **F1 fired for rung 4** (0.17 → 0.12) and passed for rung 8;
  F2 held at its edge (worst moderate move +0.03, two blocks of 64); F3 held (CPU 0.6–1.3×).
* 2026-10-10: the residual is **timing, not span**. Rung 4 at +30 dB on 4.2 ms with span 12: fine
  timing locked the later path (exactly 201 samples = 4.2 ms late) on 26 of 64 frames, and all 8
  failures were late locks (38/38 early locks decoded). A late lock puts the first path 8.4 symbols
  ahead of the anchor, past the adaptive lead's limit of 4 (it chose 0 on 25 of the 26). Equalizer
  window ±32, 16 turbo passes, DD block 32 or 4 and a preamble-trained wide first pass
  (`dd_wide_first`) each left 50–57 of 64.
* 2026-10-10: **first-arrival re-anchoring** (`OTALinkConfig.first_arrival_lookback`: the earliest
  shift within K symbols whose known-symbol score is ≥ 0.5 of the locked peak) with span 12: rung 4
  **61/64 (FER 0.05)**, against 53 shipped, 56 span-only and 49 re-anchor-only (re-anchoring alone
  pushes the later path out of a 6-tap span). Rung 0 (16-QAM r3/4) did not move (26/64): a second
  limit.
* 2026-10-10: `real-HF`, the 18 daytime flights of `sky_tests_2026-10-10_daytime.md` re-decoded with
  span 12 alone: no rung-4 or rung-8 frame gained, one rung-22 frame lost (B3 ecoh), consistent with
  the timing finding.
* 2026-10-10: the paired sweep of re-anchor (K = 12 / 16) + span 12 / 16 (`{disp,mod}_fa*`): FER ≤ 0.05
  from +20 dB on 2.8 and 4.2 ms for rungs 3, 4, 7, 8, 22 at CPU 0.4–0.9×, but **6 ms regressed**
  (rung 22 0.00 → 0.14–0.31, rung 8 0.14 → 0.45, rung 7 0.22 → 0.53, CPU to 3.4×). Paired per block
  (rung 8, 6 ms, +30 dB): on 22 frames fine timing had chosen the later path because it was the
  stronger one in that frame, the re-anchor moved them to the weaker first path, and 19 of the 22
  then failed. **First-arrival re-anchoring is falsified**: anchor on the strongest path, and let
  the DD fit reach precursors instead (`dd_pre_taps`).
* 2026-10-10: DD span 12 + 10 precursor lags, no re-anchor, spot checks (64 blocks): rung 4 4.2 ms
  +30 dB 0.06, rung 7 4.2 ms +30 0.02, rung 22 6 ms +10 0.00 (no regression); 6 ms on rungs 4/7/8
  neutral (0.14–0.28 against 0.14–0.31 shipped). 16 + 12 was worse on rung 4 (0.17): more taps, more
  estimation noise.
* 2026-10-10, a correction to the on-air reading: the 2026-10-10 daytime flights' rung-16 controls
  read −6…−15 dB@4k, below rung 8's (+1.0) and rung 4's (+4.9) one-criterion floors, so their
  0/384 and 0/192 cannot separate delay spread from SNR. Re-decoding them with any receiver arm
  gains nothing (span 12 alone, and re-anchor + 12: 0 frames on rungs 4/8, the same rung-22 frame
  lost). The on-air dispersion evidence is 2026-10-09 (power held 4 dB over the floor, rung 4 0/576,
  1.4–2.1 ms rms measured). An on-air test of the fix needs a strong, dispersive path.
* 2026-10-10: the paired sweep of 12 + 10 (`{disp,mod}_pre10_dd12`): large gains on 2.8 / 4.2 ms (rung 6
  +20 dB 0.53 → 0.02, rung 5 0.55 → 0.11) but **F2 fired** on `moderate`: a fixed 22-lag fit adds
  estimation noise at low SNR (rung 8 at 0 dB 0.20 → 0.33, rung 4 at +5 0.11 → 0.19, ~0.5–1 dB).
* 2026-10-10: **the candidate — 12 + 10 with DD taps below 0.3 of the largest zeroed**
  (`dd_tap_threshold`, an existing knob, default 0), paired sweep `{disp,mod}_pre10_dd12_t30`:
  * F1 passes: on 4.2 ms at +30 dB rung 4 0.17 → 0.00, 6 0.50 → 0.03, 3 0.39 → 0.09, 7 0.22 → 0.02,
    8 0.11 → 0.00; on 2.8 ms likewise; rung 4 is ≤ 0.03 from +10 dB on both.
  * 6 ms improves too (rung 8 0.14 → 0.08, 4 0.23 → 0.12, 7 0.22 → 0.17); no dispersive cell worse
    beyond two blocks.
  * F3 passes: total CPU 0.94× shipped, worst cell 1.30×.
  * F2 at its edge: one `moderate` cell, rung 5 at +10 dB 0.094 → 0.125 (two blocks of 64).
  * Not fixed: rungs 0 and 2 (16-QAM) stay at 0.4–0.8 on long delays, and the threshold takes
    back rung 0's partial gain from the unthresholded fit. A second limit, open (it bears on goal 2).
* 2026-10-10: F2 settled at 256 paired blocks on `moderate` (`f2_*.jsonl`): **F2 fires for the 16-QAM
  rungs** — crossings rung 2 +11.60 → +12.10 dB (+0.50), rung 5 +11.67 → +12.14 (+0.47), rung 0 worse
  at every point (0.41 → 0.46 at +12); rung 6 holds (+8.38 → +8.54, +0.16). A per-frame span gate
  (keep the wide fit only when a surviving tap lies outside the trained window) recovered about half
  (rung 2 +0.32, rung 5 +0.36) and was deleted: still over the line, and it cost rung 5 most of its
  long-delay gain (4.2 ms +20 dB 0.19 → 0.30).
* Consequence: the candidate is **per rung** — the widened DD on rungs 3, 4, 6, 7, 8, 22, the shipped
  receiver on 0, 2, 5 (whose long-delay floor the fix does not remove anyway). F2 for the six target
  rungs at 256 blocks (`f2b_*.jsonl`): crossings −0.26…+0.26 dB, CPU 1.14×. F2 holds; summary in the
  [record](../bench_results/req_long_delay_2026-10-10.md).
* 2026-10-10: **owner gate — default on, rungs 3, 4, 6, 7, 8, 22** (`DD_LONG_DELAY`). Wiring it found
  that the station's default T/2 receiver (`modem/turbo_qam_fs.py`) read only the threshold, not the
  span: every measurement above was the symbol-spaced receiver. Ported, then measured on T/2
  (`t2_{disp,mod}_{off,on}.jsonl`, paired): 2.8 / 4.2 ms at +20 dB rung 3 0.47 → 0.03, 4 0.34 → 0.02,
  6 0.62 → 0.00, 7 0.27 → 0.00, 8 0.14 → 0.00 (4.2 ms); 6 ms better but open (rung 4 0.23 → 0.14);
  `moderate` crossings at 256 blocks within +0.19 dB (3 +9.00 → +8.92, 4 +4.97 → +5.00, 6 +8.76 →
  +8.91, 7 +4.91 → +4.84, 8 +1.20 → +1.25, 22 −2.08 → −1.89); CPU 1.05×.
* 2026-10-11: **the 16-QAM residual, split by a genie** (symbol-rate baseband, no acquisition, `sim`;
  static equal two-path, 24 blocks; script `scratchpad`-only, numbers in
  `results/qam16_genie_2026-10-11/run.log`). With the true channel handed in (`genie_hser`):
  rung 2 (r1/2, lean, half-window 20) decodes everything at 6 and 8 symbols (the long-delay fit
  fails only at 8: estimation); rung 0 (r3/4) fails even with the genie (0.12–0.46 at 6 symbols,
  1.00 at 8): its code cannot bridge an equal two-path channel's notches, a structural limit; rung 5
  (r1/2 like rung 2, dense pilots, **half-window 10**) failed with the genie too (0.21–0.75), and
  with half-window 20 both the genie and the long-delay fit decode every block at 6 and 8 symbols.
  **The narrow equalizer window, not the estimate, is rung 5's wall.**
* Falsifiers for "rung 5 gets half-window 20 + the long-delay fit", written 2026-10-11 before its
  chain sweep (T/2, `r5_*` in `results/req_dd_2026-10-10/`): F1 rung 5 FER ≤ 0.10 at +30 dB on
  4.2 ms; F2 its `moderate` crossing moves < 0.3 dB (256 blocks); F3 receive CPU ≤ 1.5×.
* 2026-10-11, rung 5 through the chain (T/2, `r5_*`): half-window 20 **plus** the long-delay fit
  takes 2.8 / 4.2 ms at +20 and +30 dB from FER 0.45–0.61 to **0.00**, and 6 ms to 0.31–0.33 (from
  0.48–0.63); half-window 20 alone changes nothing. F1 passes; **F2 passes**, the `moderate`
  crossing +12.09 → +12.22 dB (+0.13, 256 blocks; the fit alone at half-window 10 had cost +0.47);
  F3 at its edge: 0.25–0.60× CPU on the delay channels, 0.91–1.51× on `moderate`, the 1.51× cell
  at +8 dB where rung 5 runs FER 0.40 and is not the working rung (≤ 1.16× wherever it is).
* 2026-10-11, rung 2's residual at baseband (8-symbol echo, 24 blocks; genie 0.00): the long-delay
  fit 0.62–0.75; 12 turbo passes 0.12–0.17; a 128-symbol DD window 0.17–0.38; both together
  0.00–0.04, 16 passes + 128 0.00. Estimation that converges with more iterations.
* Falsifiers for "rung 2 gets the long-delay fit, 12 turbo passes and a 128-symbol DD window",
  written before its chain sweep (T/2, `r2_*`): F1 rung 2 FER ≤ 0.10 at +30 dB on 4.2 ms; F2 its
  `moderate` crossing moves < 0.3 dB (256 blocks); F3 CPU ≤ 1.5× wherever rung 2 is the working
  rung (FER ≤ 0.2).
* 2026-10-11, rung 2 through the chain (T/2, `r2_*`): long-delay fit + 12 turbo passes + DD window
  128 takes 2.8 / 4.2 ms at +20 and +30 dB from 0.62–0.73 to **0.00**, 6 ms 0.69 → 0.41 at +30 dB;
  the `moderate` crossing does not move (+12.02 → +12.02, 256 blocks); CPU 0.18–0.22× on the delay
  channels, 0.95–1.08× where rung 2 is the working rung (1.35× at +8 dB, FER 0.34). F1, F2, F3 pass.
* 2026-10-11, the same 12 passes + 128-symbol DD window on the other fixed rungs (T/2, `t12_*`): the
  6 ms residual barely moves (rung 3 0.17 → 0.12 at +30 dB; rungs 4/6/7/8/23 within a few blocks),
  but the **`moderate` crossings drop**: rung 4 −0.33, 6 −0.27, 7 −0.34, 8 −0.17, 22 −0.35, 3 −0.10,
  23 −0.04 dB (256 blocks), at 0.83–1.14× CPU where each rung works. The cost is worst-case decode:
  a failing frame always runs every pass (12 instead of 8, ≈ 1.5×), against a reply-window decode
  already at ≈ 1.05 s for a 0.5 s slot (`RESULTS.md` "The real-time envelope"). A default change
  with a latency trade: proposed to the owner, not taken overnight (BACKLOG N4).
* 2026-10-11, **the 12-round option measured for reply latency and not adopted** (owner: "follow your
  recommendation"; rule written before the run: adopt on a rung only if the 95th-percentile per-frame
  decode CPU at its `moderate` crossing rises ≤ 10% and the maximum ≤ 25%). T/2 chain, 64 frames per
  rung, 12 rounds + 128-symbol DD window against 8 + 64: p95 1.12–1.44× (rung 7's 0.47× is noise)
  and max 1.08–1.46× on rungs 3/4/6/7/8/22/23; the median frame is 0.74–1.07×. Every rung fails at
  least one bound. A time-budgeted variant (extra rounds only when the reply slot allows) is the
  shape that could pass. (Rung 2 keeps its 12 rounds: there they are what makes the long-delay fit
  work at all, and its worst cell was 1.35×.)
* Falsifier for "the 6 ms residual is the DD span", written 2026-10-12 before its sweep: at 2000 Bd a
  6 ms echo is 12 symbols, and the shipped fit spans lags −10…11, so it sits just outside on either
  side. Widening to −12…13 (`dd_pre_taps` 12, `dd_n_taps` 14, threshold 0.3) must take rungs 4 and 8
  to FER ≤ 0.10 at +30 dB on the 6 ms two-path (T/2, 64 blocks) without worsening the 4.2 ms
  control; if it does not, the span is not the 6 ms wall.
* 2026-10-12, the 6 ms sweep (T/2, 64 blocks, `results/req_6ms_2026-10-12/`). Widening to −12…13
  passes the falsifier above: rung 4 0.14 → **0.00** at +20 and +30 dB, rung 8 at +30 0.08 → 0.08
  (already ≤ 0.10). Rungs 3 and 7 roughly halve (3: 0.30 → 0.13, 0.17 → 0.08; 7: 0.19 → 0.08,
  0.17 → 0.13). Rung 6 barely moves (0.48 → 0.41). The 4.2 ms control is unchanged, and CPU drops
  0.5–0.9× (fewer failing frames). Next arms, written before running: (a) −14…15 on rungs 3/6/7/8;
  (b) rung 6 with half-window 20 on top of −12…13 (rung 5's wall was its window).
* 2026-10-12, arms (a) and (b), and rungs 7/8/25: the −14…15 span adds little (rung 3 0.11 / 0.06,
  6/7/8 unchanged). **Half-window 20 on top of −12…13 takes rungs 6, 7, 8 and 25 to FER
  0.000–0.016 at 6 ms** (+20 and +30 dB). The window was their wall, as it was rung 5's. 4.2 ms
  controls are unchanged.
* Falsifiers for "rungs 6/8/22/25 get half-window 20 + the −12…13 fit, and rungs 3/23/24 the
  −12…13 fit", written 2026-10-12 before the `moderate` sweep (T/2, 256 blocks, ±2 dB around each
  floor in 0.5 dB steps):
  * F1: each rung's `moderate` FER ≤ 0.10 crossing moves < 0.3 dB;
  * F2: receive CPU ≤ 1.5× where the rung is the working rung (FER ≤ 0.2).

  Either miss and that rung keeps today's config. A default change is the owner's call.
* 2026-10-12, the `moderate` sweep (T/2, 256 blocks, `results/req_6ms_2026-10-12/mod/`). Crossings move
  +0.06 / −0.07 / +0.02 / +0.11 / +0.04 / +0.03 dB on rungs 3 / 6 / 8 / 22 / 23 / 24, so F1 passes
  everywhere. CPU is 1.05 / 1.43 / **1.62** / **1.70** / 1.06 / 1.03×, so F2 fails on rungs 8 and 22.
  Half-window 20 doubles their equalizer, so by the rule they keep today's config.
* Next arm, rule written 2026-10-12 before it runs: half-window 14 or 16 (+ −12…13) for rungs 8 / 22
  / 25. A window passes when 6 ms FER ≤ 0.10 at +20 and +30 dB, the `moderate` crossing moves < 0.3 dB
  and CPU stays ≤ 1.5× where the rung works; the smallest passing window is chosen. Also 6 ms for rungs
  23 / 24 with the −12…13 span alone.
* 2026-10-12, the half-window arm. Half-window 14 is the smallest passing window on rungs 8 / 22 / 25:
  6 ms FER 0.00–0.02, `moderate` +0.12 / +0.11 / +0.01 dB, CPU 1.29 / 1.30 / 1.21×. The span alone takes
  rungs 23 / 24 at 6 ms from 0.22–0.48 to 0.00–0.02. Rung 6 at half-window 14 also passes (6 ms
  0.00, `moderate` −0.07 dB, 1.17× against 1.43× at 20). The proposal (a receiver default, owner) is in
  [`req_6ms_2026-10-12.md`](../bench_results/req_6ms_2026-10-12.md).
* Regression leg for the proposal, criteria written 2026-10-13 before it runs. On the shifted-Doppler
  channels (`meas_ecoh` 2.8 ms +4.6 Hz, `meas_kobe` 4.2 ms +1.9 Hz; T/2, 64 blocks) no rung's FER may
  be worse by > 0.03 at +20 or +30 dB. On `good`, the own regime of rungs 3 and 23, their crossing
  must move < 0.3 dB (256 blocks).
* 2026-10-13, the regression leg: shifted-Doppler 27/28 cells within 0.03. Rung 23 `meas_kobe` +20
  fired at 64 blocks (+0.031) and at 256 blocks its worst change is +0.012. `good` crossings of rungs 3 /
  23 do not move. Record: [`req_6ms_regression_2026-10-13.md`](../bench_results/req_6ms_regression_2026-10-13.md).
* Rung 3's 6 ms residual, written 2026-10-13 before the run: rung 2's recipe (12 turbo passes + a
  128-symbol DD window) on top of the −12…13 span must take rung 3 to FER ≤ 0.10 at +20 and +30 dB
  on 6 ms (64 blocks), or rung 3 keeps the span alone.
* 2026-10-13, rung 3 with 12 passes + window 128 + the span (`r3_t12w128.jsonl`): 6 ms 0.03 / 0.02 at +20 /
  +30 dB, 4.2 ms 0.02 / 0.00, so it passes the 6 ms bar. But that configuration already failed the
  pre-written reply-latency rule on rung 3 (2026-10-11 entry above: p95 per-frame decode up more than
  10%), so rung 3 keeps the span alone. Its 6 ms residual is iteration count, the trade the
  time-budgeted variant would answer.
* 2026-10-15: the fit costs rung 3 0.76 dB on calm paths; a fallback form is researched in [`prd_req_fallback_2026-10-15.md`](prd_req_fallback_2026-10-15.md).
