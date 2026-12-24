# Adaptive per-frame channel-estimate alignment — the fixed lead's gain without its loss?

**Evidence class:** `passband-sim` throughout. Nothing here has been on the air.
**Date:** 2026-09-27. **Harness:** `scripts/run_adaptive_alignment.py`.
**Data:** `results/adaptive_alignment.json` (ladder), `_repro.json`, `_cpu.json`, `_tol.json`
(gitignored, as this repo does for results). Grader: `scripts/analyze_adaptive_alignment.py`.
**Switch:** `QAMTurboConfig.tap_lead_max` / `tap_lead_fallback`, `RungLink(tap_lead_max=,
tap_lead_fallback=)`, `AdaptiveLink(...)`, station `--tap-lead-max P --tap-lead-fallback`.
**DEFAULT OFF.** No default, no ladder entry and no wire byte moves in this branch.

> **Superseded on the default, 2026-09-27 (owner gate):** the `fallback` variant is now the
> ladder's default on every coherent rung (`arq/rate_control.py`, `tap_lead_max=4,
> tap_lead_fallback=True`); `RungLink(rung, tap_lead_max=0)` rebuilds the receiver this document
> calls `shipped`. Every number below stands as measured. The coarse-acquisition energy-gate
> fix that was to land alongside it did not (its falsifiers fired, 3 short-frame blocks of
> ~23 000; `acq_gate_validation_2026-09-27.md`), so the shipped receiver is exactly this
> document's `fallback` arm.

## The question, and what is already known

The coherent ladder's fading error floor is a two-symbol timing defect: every CCIR profile
in `channel_sim` is two equal-power taps, the PN-correlation argmax anchors the frame on the
second path about half the time, and the causal channel estimate (`0 … n_taps−1`) cannot
hold energy before the anchor. Handed the true frame start, rung 8's `ccir_moderate`
residual goes 0.238 → 0.056, rung 4 0.219 → 0.000, rung 0 0.425 → 0.000
(`shipped_rung_genie_ladder_2026-09-22.md`). A fixed `tap_lead = 2` recovers rung 8 on
`moderate` (0.219 → 0.047) and is **worse than none on `poor`** (0.516 vs 0.281), because
`poor`'s echo is 4 symbols and at 6 taps a lead of 2 leaves it outside the span whichever
path the anchor sits on (`tap_lead_column_2026-09-23.md`). A fixed default was refused;
the PRD's option C — choose `P` per frame — was named and not built
(`prd_tap_alignment_2026-09-22.md` §5). This is option C, built default-off and measured.

## Research — the baseline copied, and the improvement

**Baseline.** A probe-trained HF serial-tone receiver (MIL-STD-188-110, STANAG 4285) does
not anchor its equalizer on the acquisition's timing estimate and hope the channel is
causal from there. It estimates the channel over a window wider than the equalizer's span
from the known probe/preamble symbols, then places the equalizer's **reference tap** so that
the span captures the channel's energy — pre-cursor included. That is the standard
"reference tap placement" rule of a probe-trained equalizer, and `prd_tap_alignment` §1.5
already names it as the settled structure this modem shipped without. The second shape
considered — decode under two alignment hypotheses and keep the one the decoder accepts —
is the list-decoding-over-sync-candidates that FT8/WSJT-X use, kept here only as the
`fallback` variant. The prior-art file for this domain is `docs/reference/prior_art_phy.md`
§10 (turbo equalization); a paragraph on reference-tap placement is added there with this
result.

**The rule built** (`QAMTurboLink.select_tap_lead`). For a frame with `L = n_taps` and a
ceiling `P_max = tap_lead_max`, fit a window of `W = L + P_max` taps over lags
`−P_max … L−1` to every training run long enough to determine it well (`≥ 4W` symbols: only
the preamble at the shipped geometries — the 20-symbol pilot runs give 11 equations for 10
unknowns and their `|ĥ|²` is amplified noise, which biased the capture at every lag when
they were admitted). Power-average `|ĥ|²` across those runs. For each `P ∈ [0, P_max]`, sum
the energy in the receiver's own `L`-wide sub-window `−P … L−1−P`. Choose the **smallest**
`P` whose capture is within `tap_lead_tol` of the best (0.05 when the falsifiers below
were written and the main sweep ran; **0.02 after F5**, see there). So a channel with no
pre-cursor keeps the shipped `P = 0`, `moderate` anchored late picks 2, `poor` anchored late
picks 4, and `poor` anchored *early* picks 0 because a lead would drop the +4 echo — which is
the case a first-arrival rule gets wrong and the fixed lead measurably got wrong.

**Improvement over the baseline:** none in the rule; the only asset is that this waveform's
preamble (60–120 symbols) is long enough to fit the wide window per frame with ≥ 3
equations per tap, so the decision is per frame rather than per session.

**Two variants, both receiver-only, both default off.**
`select`: one turbo pass at the selected lead (CPU ≈ shipped + one 10-tap LS on the
preamble). `fallback`: the shipped `P = 0` pass first, the selected lead only if that fails
to converge; a frame shipped decodes is returned bit for bit, a double failure returns the
shipped result (its channel LLRs), so a Chase combiner sees today's numbers. The cost is a
second pass on failing frames only.

**What it forecloses / risks.** The lead spends span: `L − P` taps remain for post-cursor
energy, which a real 8.8 ms delay spread wants (`n_taps = 6` on the shipped rungs, 12 on the
station). The rule prices that directly (it never picks a lead that loses more energy than
it gains) but a channel with energy both 4 symbols before and 4 after the anchor cannot
be held at 6 taps by any `P`. The decision is made on the preamble; a pre-cursor path that
fades in later in the frame is missed by `select` (not by `fallback`, which only needs the
shipped pass to fail). And every number below is on the two-equal-tap Watterson model whose
structure created the defect.

## Falsifiers — written before the sweep ran

The sweep is rungs 0/4/8 × `awgn`/`good`/`moderate`/`poor` × five SNRs per rung × 160
frames per cell, 8 Hz CFO, through `RungLink` (the station's own link), four arms paired
on identical audio: `shipped`, `fixed2` (`tap_lead = 2`, the C2b reference), `select`,
`fallback`. Exact McNemar on the discordant pairs.

* **F0 — the harness must reproduce.** (a) +24 dB@4k AWGN decodes 8/8 on every rung and
  arm with zero receive exceptions. (b) On the genie harness's own frames (rung 8,
  `ccir_moderate`, +8…+16 dB@4k, 0 Hz CFO, 160 frames) this harness's `shipped` arm must
  agree with `run_shipped_genie_ladder`'s `passband` arm **frame for frame**, and the two
  published numbers must reproduce within binomial noise: shipped **0.238**, genie timing
  **0.056** (±0.035 at n = 160). (c) `fixed2` must reproduce C2b's sign on both channels:
  a large gain on `moderate` and a **loss** on `poor`. If any of these fail, nothing else
  in this document is read.
* **F1 — no significant loss anywhere.** For every (rung, channel, SNR) cell, `select` vs
  `shipped` must not have `lose > win` with McNemar `p < 0.05`, `awgn` and `poor` included
  (`poor` is where the fixed lead lost; `awgn` is where the anchor lead lost 0/89). The
  same for `fallback`, which can only lose through a false convergence. **Fires → the rule
  is channel-dependent like the fixed lead and is not proposed for a default.**
* **F2 — it recovers the gap.** On `moderate`, rung 8, pooled over the plateau band
  (+8 and +12 dB@4k here, 320 frames), `select`'s FER must be at or below the midpoint
  between `shipped` and the genie-timing residual: with shipped ≈ 0.24 and genie ≈ 0.056
  that is **≤ 0.15**. Measured against this harness's own `shipped` on the same frames, the
  genie figure taken from F0(b). **Fires → the mechanism is real but the estimate-side rule
  does not reach it, and the gate is on the timing stage instead.**
* **F3 — it beats the fixed lead where the fixed lead lost.** On `poor`, `select` must not
  be significantly worse than `shipped` (F1) **and** must be significantly better than
  `fixed2` pooled over `poor`'s SNRs. Otherwise the adaptive rule has bought nothing over a
  fixed 2 except on the channel the fixed 2 was tuned to.
* **F4 — the switch is inert where there is no pre-cursor.** On `awgn`, above each rung's
  waterfall, `select` chooses `P = 0` on ≥ 95% of frames. A rule that spends span on noise
  fails this even if F1 passes.
* **CPU.** `select` ≤ 1.10× shipped receive CPU (process_time, BLAS pinned, one process,
  interleaved) on every point; `fallback` reported as measured — it is bounded by
  `1 + FER_shipped` and expected between 1.0× (AWGN, nothing fails) and ~1.3× (a fading
  plateau at FER ≈ 0.25).

Predictions, so the outcome can be graded rather than rationalised: `select` recovers
most of the genie gap on rungs 4 and 0 (where genie timing reaches 0.000) and lands near
`fixed2`'s 0.047 on rung 8 (the residual there is partly CFO wraps, which no lead
touches); on `poor` it is at or above `shipped` and clearly above `fixed2`; on `good` the
gain is small because the shipped receiver is already near clean at these SNRs; on `awgn`
it is byte-identical on nearly every frame.

## A fifth falsifier, written after the main sweep and before the sweep that tests it

The main sweep (below) left one residual: `fixed2` still beats `select` on `good` and
`moderate` at rung 0 (paired 50/3 and 25/2 over 800 frames each) and on `moderate` at
rung 8 (23/0), a ~3% absolute FER gap, while `select` dominates it everywhere on `poor`.
Hypothesis: the **tolerance**. A late-anchored frame whose first path is momentarily below
5% of the wide-window energy keeps `P = 0`; two independent Rayleigh paths sit in that
ratio about 5% of the time, and a −13 dB pre-cursor the equalizer cannot model is fatal to
16-QAM r3/4 while BPSK r1/2 shrugs it off — which is the rung ordering of the residual
(rung 0 ≫ rung 8). A spurious lead on a flat channel costs nothing measurable at 6 taps
(`fixed2` = `shipped` on all 15 AWGN cells here, 0/0), so the asymmetry says the tolerance
should be lower.

* **F5.** With `tap_lead_tol` at 0.02 and 0.01, on a **fresh seed**, `select` must close at
  least half of the `fixed2`-vs-`select` gap on rung 0 `good`/`moderate` (paired
  `fixed2` wins minus `select` wins falls by ≥ 50%) **without** a significant loss against
  the 0.05 arm on any AWGN or `poor` cell (F1's standard). Prediction: 0.02 closes most
  of it and 0.01 all of it, with a handful of noise-triggered leads appearing at rung 8's
  −2 dB AWGN cell that cost nothing. **Fires → the residual is not the tolerance, and the
  mechanism claim above is withdrawn.**

## Results

### F0 — the harness reproduces (sanity, repro)

+24 dB@4k AWGN: **8/8 on every rung and every arm, 0 receive exceptions.**

Repro leg — rung 8, `ccir_moderate`, +8…+16 dB@4k, **0 Hz CFO**, the genie harness's own
seeds (`run_shipped_genie_ladder`'s bases `50000 + 1000·i` for `i = 9…13`), 160 frames,
every arm on the same received array:

| arm | FER | win/lose vs shipped | p |
|---|---|---|---|
| shipped (`RungLink(8)`, this harness) | 0.231 | — | — |
| genie harness `passband` (its own call) | **0.238** | 0/1 | 1 |
| genie harness `genie_timing` | **0.056** | 28/0 | 7.5e-09 |
| fixed2 | 0.094 | 22/0 | 4.8e-07 |
| select | 0.100 | 21/0 | 9.5e-07 |
| fallback | 0.100 | 21/0 | 9.5e-07 |

The two published numbers reproduce **exactly** (0.238 and 0.056 — the same seeds, so this
is a regression check rather than a statistical one). Our `shipped` arm agrees with the
genie harness's `passband` arm on **159 of 160 frames**; the one discordant frame (+8 dB,
frame 24) decodes when the audio is cast to `float32` (the station's path, and this
harness's) and fails as `float64` (`run_frame` hands the array in unconverted) — a
decode-boundary quantisation, verified by decoding that frame both ways, not a harness
defect. `fixed2` reproduces C2b's sign on both channels in the ladder leg below (a large
gain on `moderate`, a large loss on `poor`). **F0 passes.**

### The ladder — rungs 0/4/8 × awgn/good/moderate/poor × 5 SNRs, 160 frames per cell, 8 Hz CFO

Pooled per (rung, channel) over the five SNRs, 800 frames each, paired:

| rung | channel | n | shipped | fixed2 | select | fallback | select vs shipped | fallback vs shipped | select vs fixed2 |
|---|---|---|---|---|---|---|---|---|---|
| 8 | awgn | 800 | 0.002 | 0.002 | 0.002 | 0.002 | 0/0 p=1 | 0/0 p=1 | 0/0 p=1 |
| 8 | good | 800 | 0.185 | 0.123 | 0.127 | 0.127 | 46/0 p=2.8e-14 | 46/0 p=2.8e-14 | 1/5 p=0.22 |
| 8 | moderate | 800 | 0.414 | 0.194 | 0.223 | 0.223 | 153/0 p=1.8e-46 | 153/0 p=1.8e-46 | 0/23 p=2.4e-07 |
| 8 | poor | 800 | 0.440 | 0.748 | 0.177 | 0.177 | 210/0 p=1.2e-63 | 210/0 p=1.2e-63 | 457/1 p=1.2e-135 |
| 4 | awgn | 800 | 0.000 | 0.000 | 0.000 | 0.000 | 0/0 p=1 | 0/0 p=1 | 0/0 p=1 |
| 4 | good | 800 | 0.230 | 0.113 | 0.116 | 0.115 | 92/1 p=1.9e-26 | 92/0 p=4e-28 | 2/5 p=0.45 |
| 4 | moderate | 800 | 0.328 | 0.108 | 0.118 | 0.116 | 169/1 p=2.3e-49 | 169/0 p=2.7e-51 | 1/9 p=0.021 |
| 4 | poor | 800 | 0.396 | 0.649 | 0.113 | 0.113 | 227/0 p=9.3e-69 | 227/0 p=9.3e-69 | 434/5 p=1.9e-121 |
| 0 | awgn | 800 | 0.000 | 0.000 | 0.000 | 0.000 | 0/0 p=1 | 0/0 p=1 | 0/0 p=1 |
| 0 | good | 800 | 0.600 | 0.204 | 0.262 | 0.264 | 270/0 p=1.1e-81 | 269/0 p=2.1e-81 | 3/50 p=5.5e-12 |
| 0 | moderate | 800 | 0.554 | 0.219 | 0.248 | 0.248 | 245/0 p=3.5e-74 | 245/0 p=3.5e-74 | 2/25 p=5.6e-06 |
| 0 | poor | 800 | 0.599 | 0.938 | 0.250 | 0.250 | 279/0 p=2.1e-84 | 279/0 p=2.1e-84 | 550/0 p=5.4e-166 |

**F1 does not fire.** `select` loses **2 frames of 9 600** against shipped (rung 4 `good`
+2 dB and `moderate` +2 dB, one each, against 19 and 26 wins in those cells) and `fallback`
loses **0** — no cell anywhere has `lose > win`, at any p. On the 15 AWGN cells all four
arms are identical (0/0 discordant on every one). **F3 does not fire** on any rung: on `poor`
`select` beats shipped 210/0, 227/0 and 279/0 and beats `fixed2` 457/1, 434/5 and 550/0,
while `fixed2` loses to shipped 253/7, 220/18 and 271/0 — the C2b loss reproduced and
removed by the same switch. **F4 does not fire**: on AWGN above each rung's waterfall the
selector keeps `P = 0` on 99.9%, 100% and 100% of frames (one lead of 1 in 2 400 frames, at
rung 8's −2 dB cell, costing nothing).

**F2 does not fire.** Rung 8, `moderate`, +8 and +12 dB@4k pooled (320 frames, 8 Hz CFO):
shipped **0.281**, `select` **0.116**, `fallback` 0.116 — **74% of the shipped → genie-timing
gap** recovered against the 0.056 genie residual (which was measured at 0 Hz; at 8 Hz the
genie floor can only be higher, so 74% is a lower bound). On rungs 4 and 0, where the genie
reaches 0.000 on `moderate`: 0.328 → 0.118 (64%) and 0.554 → 0.248 (55%).

What the selector does, per channel (all rungs and SNRs, 2 400 frames each):

| channel | n | select leads P=0..4 | fallback second passes | of which decoded |
|---|---|---|---|---|
| awgn | 2400 | [2399, 1, 0, 0, 0] | 1 | 0 |
| good | 2400 | [1235, 1125, 20, 13, 7] | 640 | 407 |
| moderate | 2400 | [1317, 20, 1048, 11, 4] | 767 | 567 |
| poor | 2400 | [1277, 10, 5, 6, 1102] | 894 | 716 |

The lead histograms are the mechanism made visible: on `good` (0.5 ms = 1 symbol) it picks
1 on 47% of frames, on `moderate` (2 symbols) 2 on 44%, on `poor` (4 symbols) 4 on 46%,
and on AWGN 0 on 99.96% — the late-anchor fraction the genie ladder measured (0.44–0.62 at
rung 8) read off the channel estimate rather than off the true frame start. The `fallback`
arm's second pass fires on 27–37% of fading frames and converts 64–80% of those.

Per cell (bold = significant at p < 0.05; `win/lose` is paired against shipped):

| rung | channel | SNR@4k | n | shipped | fixed2 | select | fallback | select leads P=0..4 |
|---|---|---|---|---|---|---|---|---|
| 8 | awgn | -2 | 160 | 158/160 (0.012) | 158/160 (0.012) 0/0 p=1 | 158/160 (0.012) 0/0 p=1 | 158/160 (0.012) 0/0 p=1 | [159, 1, 0, 0, 0] |
| 8 | awgn | +0 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 8 | awgn | +4 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 8 | awgn | +8 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 8 | awgn | +12 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 8 | good | -2 | 160 | 78/160 (0.512) | **96/160 (0.400) 18/0 p=7.6e-06** | **94/160 (0.412) 16/0 p=3.1e-05** | **94/160 (0.412) 16/0 p=3.1e-05** | [71, 74, 8, 4, 3] |
| 8 | good | +0 | 160 | 121/160 (0.244) | **132/160 (0.175) 11/0 p=0.00098** | **130/160 (0.188) 9/0 p=0.0039** | **130/160 (0.188) 9/0 p=0.0039** | [87, 67, 1, 3, 2] |
| 8 | good | +4 | 160 | 145/160 (0.094) | **155/160 (0.031) 10/0 p=0.002** | **155/160 (0.031) 10/0 p=0.002** | **155/160 (0.031) 10/0 p=0.002** | [87, 71, 1, 1, 0] |
| 8 | good | +8 | 160 | 154/160 (0.037) | 159/160 (0.006) 5/0 p=0.062 | 159/160 (0.006) 5/0 p=0.062 | 159/160 (0.006) 5/0 p=0.062 | [79, 80, 0, 0, 1] |
| 8 | good | +12 | 160 | 154/160 (0.037) | **160/160 (0.000) 6/0 p=0.031** | **160/160 (0.000) 6/0 p=0.031** | **160/160 (0.000) 6/0 p=0.031** | [79, 79, 2, 0, 0] |
| 8 | moderate | -2 | 160 | 46/160 (0.713) | **87/160 (0.456) 41/0 p=9.1e-13** | **83/160 (0.481) 37/0 p=1.5e-11** | **83/160 (0.481) 37/0 p=1.5e-11** | [68, 8, 78, 4, 2] |
| 8 | moderate | +0 | 160 | 81/160 (0.494) | **118/160 (0.262) 37/0 p=1.5e-11** | **113/160 (0.294) 32/0 p=4.7e-10** | **113/160 (0.294) 32/0 p=4.7e-10** | [95, 4, 59, 1, 1] |
| 8 | moderate | +4 | 160 | 112/160 (0.300) | **149/160 (0.069) 37/0 p=1.5e-11** | **143/160 (0.106) 31/0 p=9.3e-10** | **143/160 (0.106) 31/0 p=9.3e-10** | [93, 0, 67, 0, 0] |
| 8 | moderate | +8 | 160 | 116/160 (0.275) | **148/160 (0.075) 32/0 p=4.7e-10** | **145/160 (0.094) 29/0 p=3.7e-09** | **145/160 (0.094) 29/0 p=3.7e-09** | [78, 0, 82, 0, 0] |
| 8 | moderate | +12 | 160 | 114/160 (0.287) | **143/160 (0.106) 29/0 p=3.7e-09** | **138/160 (0.137) 24/0 p=1.2e-07** | **138/160 (0.137) 24/0 p=1.2e-07** | [94, 4, 62, 0, 0] |
| 8 | poor | -2 | 160 | 60/160 (0.625) | **10/160 (0.938) 0/50 p=1.8e-15** | **93/160 (0.419) 33/0 p=2.3e-10** | **93/160 (0.419) 33/0 p=2.3e-10** | [90, 1, 0, 1, 68] |
| 8 | poor | +0 | 160 | 83/160 (0.481) | **18/160 (0.887) 3/68 p=5.1e-17** | **129/160 (0.194) 46/0 p=2.8e-14** | **129/160 (0.194) 46/0 p=2.8e-14** | [98, 2, 4, 3, 53] |
| 8 | poor | +4 | 160 | 95/160 (0.406) | **49/160 (0.694) 3/49 p=1e-11** | **142/160 (0.113) 47/0 p=1.4e-14** | **142/160 (0.113) 47/0 p=1.4e-14** | [85, 0, 0, 1, 74] |
| 8 | poor | +8 | 160 | 99/160 (0.381) | **55/160 (0.656) 1/45 p=1.3e-12** | **146/160 (0.088) 47/0 p=1.4e-14** | **146/160 (0.088) 47/0 p=1.4e-14** | [78, 0, 0, 0, 82] |
| 8 | poor | +12 | 160 | 111/160 (0.306) | **70/160 (0.562) 0/41 p=9.1e-13** | **148/160 (0.075) 37/0 p=1.5e-11** | **148/160 (0.075) 37/0 p=1.5e-11** | [90, 0, 0, 0, 70] |
| 4 | awgn | +2 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 4 | awgn | +4 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 4 | awgn | +8 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 4 | awgn | +12 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 4 | awgn | +16 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 4 | good | +2 | 160 | 82/160 (0.488) | **102/160 (0.363) 21/1 p=1.1e-05** | **100/160 (0.375) 19/1 p=4e-05** | **101/160 (0.369) 19/0 p=3.8e-06** | [77, 75, 3, 4, 1] |
| 4 | good | +4 | 160 | 112/160 (0.300) | **135/160 (0.156) 23/0 p=2.4e-07** | **134/160 (0.162) 22/0 p=4.8e-07** | **134/160 (0.162) 22/0 p=4.8e-07** | [94, 61, 4, 1, 0] |
| 4 | good | +8 | 160 | 133/160 (0.169) | **153/160 (0.044) 20/0 p=1.9e-06** | **153/160 (0.044) 20/0 p=1.9e-06** | **153/160 (0.044) 20/0 p=1.9e-06** | [82, 77, 1, 0, 0] |
| 4 | good | +12 | 160 | 139/160 (0.131) | **160/160 (0.000) 21/0 p=9.5e-07** | **160/160 (0.000) 21/0 p=9.5e-07** | **160/160 (0.000) 21/0 p=9.5e-07** | [83, 77, 0, 0, 0] |
| 4 | good | +16 | 160 | 150/160 (0.062) | **160/160 (0.000) 10/0 p=0.002** | **160/160 (0.000) 10/0 p=0.002** | **160/160 (0.000) 10/0 p=0.002** | [95, 65, 0, 0, 0] |
| 4 | moderate | +2 | 160 | 83/160 (0.481) | **108/160 (0.325) 27/2 p=1.6e-06** | **108/160 (0.325) 26/1 p=4.2e-07** | **109/160 (0.319) 26/0 p=3e-08** | [99, 2, 54, 4, 1] |
| 4 | moderate | +4 | 160 | 105/160 (0.344) | **135/160 (0.156) 30/0 p=1.9e-09** | **131/160 (0.181) 26/0 p=3e-08** | **131/160 (0.181) 26/0 p=3e-08** | [100, 1, 58, 1, 0] |
| 4 | moderate | +8 | 160 | 105/160 (0.344) | **153/160 (0.044) 48/0 p=7.1e-15** | **151/160 (0.056) 46/0 p=2.8e-14** | **151/160 (0.056) 46/0 p=2.8e-14** | [77, 0, 82, 1, 0] |
| 4 | moderate | +12 | 160 | 131/160 (0.181) | **159/160 (0.006) 28/0 p=7.5e-09** | **157/160 (0.019) 26/0 p=3e-08** | **157/160 (0.019) 26/0 p=3e-08** | [99, 0, 61, 0, 0] |
| 4 | moderate | +16 | 160 | 114/160 (0.287) | **159/160 (0.006) 45/0 p=5.7e-14** | **159/160 (0.006) 45/0 p=5.7e-14** | **159/160 (0.006) 45/0 p=5.7e-14** | [71, 0, 89, 0, 0] |
| 4 | poor | +2 | 160 | 72/160 (0.550) | **38/160 (0.762) 1/35 p=1.1e-09** | **116/160 (0.275) 44/0 p=1.1e-13** | **116/160 (0.275) 44/0 p=1.1e-13** | [83, 2, 0, 0, 75] |
| 4 | poor | +4 | 160 | 91/160 (0.431) | **44/160 (0.725) 4/51 p=2e-11** | **130/160 (0.188) 39/0 p=3.6e-12** | **130/160 (0.188) 39/0 p=3.6e-12** | [91, 2, 0, 1, 66] |
| 4 | poor | +8 | 160 | 105/160 (0.344) | **64/160 (0.600) 3/44 p=2.5e-10** | **151/160 (0.056) 46/0 p=2.8e-14** | **151/160 (0.056) 46/0 p=2.8e-14** | [78, 1, 0, 0, 81] |
| 4 | poor | +12 | 160 | 114/160 (0.287) | **67/160 (0.581) 3/50 p=5.5e-12** | **160/160 (0.000) 46/0 p=2.8e-14** | **160/160 (0.000) 46/0 p=2.8e-14** | [85, 0, 1, 0, 74] |
| 4 | poor | +16 | 160 | 101/160 (0.369) | **68/160 (0.575) 7/40 p=1.1e-06** | **153/160 (0.044) 52/0 p=4.4e-16** | **153/160 (0.044) 52/0 p=4.4e-16** | [81, 0, 0, 0, 79] |
| 0 | awgn | +10 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +14 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +18 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +24 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +30 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | good | +10 | 160 | 35/160 (0.781) | **62/160 (0.613) 27/0 p=1.5e-08** | **53/160 (0.669) 18/0 p=7.6e-06** | **53/160 (0.669) 18/0 p=7.6e-06** | [92, 68, 0, 0, 0] |
| 0 | good | +14 | 160 | 58/160 (0.637) | **114/160 (0.287) 57/1 p=4.1e-16** | **102/160 (0.363) 44/0 p=1.1e-13** | **102/160 (0.363) 44/0 p=1.1e-13** | [82, 78, 0, 0, 0] |
| 0 | good | +18 | 160 | 77/160 (0.519) | **150/160 (0.062) 73/0 p=2.1e-22** | **145/160 (0.094) 68/0 p=6.8e-21** | **144/160 (0.100) 67/0 p=1.4e-20** | [81, 79, 0, 0, 0] |
| 0 | good | +24 | 160 | 74/160 (0.537) | **155/160 (0.031) 81/0 p=8.3e-25** | **146/160 (0.088) 72/0 p=4.2e-22** | **146/160 (0.088) 72/0 p=4.2e-22** | [72, 88, 0, 0, 0] |
| 0 | good | +30 | 160 | 76/160 (0.525) | **156/160 (0.025) 80/0 p=1.7e-24** | **144/160 (0.100) 68/0 p=6.8e-21** | **144/160 (0.100) 68/0 p=6.8e-21** | [74, 86, 0, 0, 0] |
| 0 | moderate | +10 | 160 | 28/160 (0.825) | **52/160 (0.675) 25/1 p=8e-07** | **53/160 (0.669) 25/0 p=6e-08** | **53/160 (0.669) 25/0 p=6e-08** | [82, 0, 78, 0, 0] |
| 0 | moderate | +14 | 160 | 62/160 (0.613) | **107/160 (0.331) 45/0 p=5.7e-14** | **102/160 (0.363) 40/0 p=1.8e-12** | **102/160 (0.363) 40/0 p=1.8e-12** | [85, 0, 75, 0, 0] |
| 0 | moderate | +18 | 160 | 79/160 (0.506) | **148/160 (0.075) 70/1 p=6.1e-20** | **141/160 (0.119) 62/0 p=4.3e-19** | **141/160 (0.119) 62/0 p=4.3e-19** | [87, 0, 73, 0, 0] |
| 0 | moderate | +24 | 160 | 99/160 (0.381) | **159/160 (0.006) 60/0 p=1.7e-18** | **153/160 (0.044) 54/0 p=1.1e-16** | **153/160 (0.044) 54/0 p=1.1e-16** | [99, 1, 60, 0, 0] |
| 0 | moderate | +30 | 160 | 89/160 (0.444) | **159/160 (0.006) 70/0 p=1.7e-21** | **153/160 (0.044) 64/0 p=1.1e-19** | **153/160 (0.044) 64/0 p=1.1e-19** | [90, 0, 70, 0, 0] |
| 0 | poor | +10 | 160 | 26/160 (0.838) | **4/160 (0.975) 0/22 p=4.8e-07** | **46/160 (0.713) 20/0 p=1.9e-06** | **46/160 (0.713) 20/0 p=1.9e-06** | [80, 1, 0, 0, 79] |
| 0 | poor | +14 | 160 | 58/160 (0.637) | **12/160 (0.925) 0/46 p=2.8e-14** | **113/160 (0.294) 55/0 p=5.6e-17** | **113/160 (0.294) 55/0 p=5.6e-17** | [85, 1, 0, 0, 74] |
| 0 | poor | +18 | 160 | 70/160 (0.562) | **13/160 (0.919) 0/57 p=1.4e-17** | **140/160 (0.125) 70/0 p=1.7e-21** | **140/160 (0.125) 70/0 p=1.7e-21** | [80, 0, 0, 0, 80] |
| 0 | poor | +24 | 160 | 80/160 (0.500) | **10/160 (0.938) 0/70 p=1.7e-21** | **151/160 (0.056) 71/0 p=8.5e-22** | **151/160 (0.056) 71/0 p=8.5e-22** | [85, 0, 0, 0, 75] |
| 0 | poor | +30 | 160 | 87/160 (0.456) | **11/160 (0.931) 0/76 p=2.6e-23** | **150/160 (0.062) 63/0 p=2.2e-19** | **150/160 (0.062) 63/0 p=2.2e-19** | [88, 0, 0, 0, 72] |

Two things the per-cell table shows that the pooled one hides. On `good` at rung 0 the
shipped receiver never clears FER 0.5 anywhere on a grid to +30 dB — a plateau — and the
adaptive arm takes it to 0.088–0.100 from +18 up; C2b had recorded `good` as
"uninformative" for the fixed lead at rung 8's geometry, and at 16-QAM r3/4 it is the
largest single effect in the sweep. And the residual against `fixed2` sits at rung 0 on
`good`/`moderate` (paired 50/3 and 25/2) and rung 8 `moderate` (0/23), never on `poor` and
never on AWGN — the pattern F5 was written for.

### CPU — `time.process_time`, BLAS pinned, one process, arms interleaved, 32 frames per point

Platform: macOS 27.0, Apple Silicon (`arm64`), load ~10 from two other agents' sweeps
(a ratio, never a budget — a Pi figure is the R1 gate's to supply).

| rung | channel | SNR@4k | shipped median | `select` × median [IQR] | `fallback` × median [IQR] | Σ ratio select / fallback | decoded s / sel / fb |
|---|---|---|---|---|---|---|---|
| 8 | moderate | +8 | 85 ms | 0.99 [0.86, 1.01] | 1.00 [0.99, 1.03] | **0.76 / 1.02** | 21 / 28 / 28 |
| 8 | awgn | +12 | 83 ms | 1.00 [0.99, 1.01] | 1.00 [1.00, 1.01] | 1.00 / 1.00 | 32 / 32 / 32 |
| 0 | moderate | +18 | 62 ms | 0.99 [0.52, 1.01] | 1.02 [0.99, 1.08] | **0.75 / 1.06** | 19 / 28 / 28 |
| 0 | awgn | +24 | 41 ms | 1.00 [0.98, 1.03] | 1.00 [0.99, 1.02] | 1.00 / 1.00 | 32 / 32 / 32 |

`select` is **at or below 1.00× on every point** — the extra 10-tap LS on the preamble is
invisible, and on a fading cell it is *cheaper* in total (0.75–0.76×) because a correctly
aligned frame converges in one or two turbo iterations where a mis-aligned one runs all
eight and fails. `fallback` is 1.00× where nothing fails and **1.02–1.06×** on the fading
cells: the second pass fires on the failing ~30% and is short when it succeeds. Neither is
the "decode-twice doubles receive CPU" the brief priced; the CPU objection to a
two-hypothesis receiver does not survive measurement on this waveform. The CPU falsifier
(`select` ≤ 1.10×) passes.

### F5 — the tolerance, on a fresh seed (rungs 8 and 0 × four channels × three SNRs, 96 frames per cell, seed +1)

| rung | channel | n | shipped | fixed2 | select 0.05 | select 0.02 | select 0.01 | 0.02 vs 0.05 | 0.01 vs 0.05 |
|---|---|---|---|---|---|---|---|---|---|
| 8 | awgn | 288 | 0.014 | 0.014 | 0.014 | 0.014 | 0.014 | 0/0 p=1 | 0/0 p=1 |
| 8 | good | 288 | 0.191 | 0.142 | 0.146 | 0.142 | 0.142 | 1/0 p=1 | 1/0 p=1 |
| 8 | moderate | 288 | 0.372 | 0.184 | 0.219 | 0.191 | 0.188 | 8/0 p=0.0078 | 9/0 p=0.0039 |
| 8 | poor | 288 | 0.458 | 0.778 | 0.205 | 0.194 | 0.188 | 3/0 p=0.25 | 6/1 p=0.12 |
| 0 | awgn | 288 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0/0 p=1 | 0/0 p=1 |
| 0 | good | 288 | 0.528 | 0.160 | 0.229 | 0.201 | 0.198 | 8/0 p=0.0078 | 9/0 p=0.0039 |
| 0 | moderate | 288 | 0.503 | 0.135 | 0.191 | 0.163 | 0.160 | 8/0 p=0.0078 | 9/0 p=0.0039 |
| 0 | poor | 288 | 0.573 | 0.924 | 0.156 | 0.149 | 0.135 | 2/0 p=0.5 | 6/0 p=0.031 |

Pooled over all 2 304 frames: 0.02 is **30/0** against the 0.05 arm and 0.01 is **40/1**;
0.01 is 10/1 against 0.02 (p = 0.012). No cell loses at either tolerance. The `fixed2`
gap at rung 0, paired: `good` 20 → 12 → 11, `moderate` 16 → 8 → 7 (fixed2 wins minus
select wins, at 0.05 / 0.02 / 0.01).

**F5 half-fires, and the half that fires is recorded.** The tolerance *is* part of the
residual and the direction was right — tightening it is monotone, significant and never
loses — but the prediction that 0.01 closes *all* of the `fixed2` gap is **wrong**: it
closes 45% on `good` and 56% on `moderate` at rung 0 (the pre-registered bar was ≥ 50%,
met on one of the two), and 89% at rung 8 `moderate`. About half of the rung-0 residual is
something else. The candidate not yet tested: `good`'s echo is 0.5 ms = exactly 1.0 symbol
and a fractional timing error spreads each path's energy over adjacent lags, so a lead of 1
can leave energy at lag −2 that a fixed 2 holds; that would show as the residual being
largest on `good`, which it is (11 against 7). Hypothesis, not a result. The noise-triggered
leads predicted at rung 8's −2 dB AWGN cell appeared (23/96 frames at 0.02, 38/96 at
0.01, 4/96 at 0.05, against 0–1/96 at every other AWGN cell) and cost nothing there, as
predicted.

**The default moves to `tap_lead_tol = 0.02` on this evidence.** 0.01 measured marginally
better and is not chosen: the cost it adds is span spent on noise at the waterfall (38/96
against 23/96), which is free at 6 taps on a 2 ms channel (`poor` 6/0) and is not measured
at the delay spreads a real path may carry. The main sweep above was run at 0.05 — the
value the falsifiers were written against — and every number in it is a lower bound for
the shipped 0.02 (30/0 paired over it, no losing cell).

## Verdict

**The per-frame alignment keeps the fixed lead's gain and removes its loss, and it costs no
receive CPU.** Four falsifiers pre-registered, none fires; the fifth, written after the
main sweep for its one residual, half-fires and is recorded as such.

| | shipped | fixed2 | **select** | fallback |
|---|---|---|---|---|
| `moderate`, rung 8 / 4 / 0, pooled FER (800 each) | 0.414 / 0.328 / 0.554 | 0.194 / 0.108 / 0.219 | **0.223 / 0.118 / 0.248** | 0.223 / 0.116 / 0.248 |
| `poor`, rung 8 / 4 / 0 | 0.440 / 0.396 / 0.599 | **0.748 / 0.649 / 0.938** (loses) | **0.177 / 0.113 / 0.250** | 0.177 / 0.113 / 0.250 |
| `good`, rung 8 / 4 / 0 | 0.185 / 0.230 / 0.600 | 0.123 / 0.113 / 0.204 | **0.127 / 0.116 / 0.262** | 0.127 / 0.115 / 0.264 |
| `awgn`, all | identical | identical | **identical** (0/0) | identical |
| paired vs shipped, 9 600 frames | — | 1 112 won / 750 lost | **1 691 won / 2 lost** | 1 690 won / 0 lost |
| receive CPU, median / Σ | 1.00 | — | **0.99–1.00 / 0.75–1.00** | 1.00–1.02 / 1.00–1.06 |

Read the rung-8 `moderate` row against the genie: shipped 0.281 at +8/+12 dB, `select`
0.116, genie timing 0.056 — **74% of the receiver's recoverable timing loss, from the
channel estimate alone, with the frame start left where acquisition put it.** On `poor` the
fixed lead's 0.516 became 0.177 (rung 8) and 0.113 (rung 4): the case that refused a fixed
default is the case the rule handles best.

`select` and `fallback` are indistinguishable on delivery (1 691/2 against 1 690/0 in
9 600 frames). `fallback` is the variant to prefer for a station: it is
provably byte-identical to shipped on every frame shipped decodes, so its worst case is the
present receiver plus 2–6% CPU, while `select` trusts one 60–120-symbol estimate per frame
and lost two frames to it.

**Threats to validity.** (1) Every number is on the two-equal-tap Watterson model whose
structure created the defect; a real profile with a weak, late or diffuse first arrival is
exactly where an energy rule and a fixed rule differ, and none has been measured. (2) One
Doppler per profile (0.1/0.5/1 Hz), one CFO (8 Hz), symbol-spaced 6 taps; the station flies
`--t2 --taps 12`, whose receiver has the same floor (`prd_tap_alignment` §1.4) and carries
the switch (byte-identity pinned on T/2), but its FER with the switch on is not measured
here — the `t2` leg exists and was not run for time (*superseded 2026-09-26: run at both spans, §"the two legs" below*). (3) 8 Hz CFO makes rung 8's `good`
and `moderate` shipped floors higher than the 0 Hz genie doc's (0.414 against 0.238
pooled), so the gap accounting at rung 8 leans on the 0 Hz repro leg. (4) `sim` only, and
the only real captures the fixed lead was tried on were saturated (option A §5 item 5).

## Recommendation for the owner gate

Three decisions, in the order they should be taken:

1. **Merge the switch default-off** (this branch): receiver-only, `tap_lead_max = 0`
   everywhere, byte-identity pinned, registered `opt_in` with `--tap-lead-max` /
   `--tap-lead-fallback` on the station. Nothing in the published corpus moves.
2. **A default is now defensible where the fixed lead's was not, and it should be
   `tap_lead_max = 4, tap_lead_fallback = True` on the coherent rungs** — the variant that
   cannot lose a frame shipped decodes — **but not on this evidence alone**, for the reason
   `prd_tap_alignment` §5 gave the fixed lead: the win is measured on the model whose
   structure made the defect. What the default gate needs first is (a) the `t2` leg through
   the station's own `--t2 --taps 12` receiver, and (b) the switch run on a captured real
   path — *the claim that followed here, that the 2026-09-21/23 KiwiSDR recordings hold no
   coherent-rung decode to re-run, was **false** (five are recorded, 84 blocks keyed) and
   the re-decode was done 2026-09-26: 8/0 frames won, 0 lost, see the section below*. If (a) reproduces and (b) shows no loss, take the default and
   regenerate the FER surface, `expected_fer` and the OLLA clamp in one run
   (`prd_tap_alignment` §4) — the surface's fading columns are measuring this defect today.
3. **The timing stage is still worth fixing underneath it.** The rule hides the late anchor
   rather than moving it (26% of the rung-8 gap and ~half the rung-0 residual remain), and
   the estimate-side window is bounded by span a real delay spread may want. A first-arrival
   anchor plus this rule would be the complete answer; the tolerance sweep's open half
   (F5) is the measurement that says how much is left.

## 2026-09-26 — the two legs the default gate was waiting on: T/2, and the real HF corpus

**Evidence classes:** leg 1 `passband-sim`; leg 2 **`real-HF`** — the KiwiSDR sounding corpus
under `results/active_sounding/`, re-decoded. **Harnesses:** `scripts/run_adaptive_alignment.py
--leg t2 [--taps 12]` (extended: `n_taps` threaded through every leg, and the T/2 leg now runs
its own +24 dB sanity gate first) and the new `scripts/redecode_coherent_captures.py`, graded by
`scripts/analyze_redecode_coherent_captures.py`; tests beside all three
(`scripts/tests/test_run_adaptive_alignment.py`, `test_redecode_coherent_captures.py`).
**Data (gitignored):** `results/adaptive_alignment_t2.json`, `results/adaptive_alignment_t2_taps12.json`,
`results/redecode_coherent_captures.json`. Every arm is a `RungLink` constructor argument;
no default, no ladder entry and no wire byte moves.

### Expectations, written before either run

Leg 1, T/2 at the shipped 6 taps and at the station's 12: the doc's ladder (rungs 0/4/8 ×
awgn/good/moderate/poor × the same SNRs, 160 paired frames, 8 Hz CFO, four arms on identical
audio, exact McNemar) under the same F0(a)/F1/F2/F3/F4 — with F2 graded against the
**symbol-spaced** genie residual 0.056, because no T/2 genie has been measured, and that
substitution said so in advance. Predictions: (1) the T/2 shipped arm starts from a *lower*
FER than the symbol-spaced shipped arm on every fading cell (a fractionally spaced equalizer
sees the half-symbol phase; the probe frame the symbol-spaced receiver failed on decoded at
T/2 with lead 0), so the switch's gain is smaller at T/2 and smaller again at 12 taps;
(2) same sign everywhere, `fixed2` still loses on `poor` at 6 taps; (3) at 12 taps the causal
window already spans `poor`'s 4-symbol echo, so `fixed2` stops losing there and the switch's
`poor` gain shrinks to the late-anchor term — and if `select` *loses* a cell at 12 taps it is
span spent that the wider window no longer needs, F1 fires, and any default is per-span;
(4) AWGN byte-identical at both spans; (5) the rung-0 `good`/`moderate` residual against
`fixed2` persists at T/2, smaller.

Leg 2, the corpus: **R0** (gate) — the `shipped` arm (`link_for(rung)`: symbol-spaced, 6
taps, the receiver that wrote every `decodes.json`) on the *same samples* `decode_block`
sliced (`block_audio`, now shared) must equal `decodes.json`'s frame-0 `bit_exact` on every
attempted (session, receiver, block), and the multi-frame counts CLAUDE.md records must
reproduce (4/4 rung 8 and 4/4 rung 7 at the Philippines, 8/8 rung 7 at Taiwan, 12/16 rung 7
at the Philippines with frames [0–7, 9–12]); otherwise nothing on/off is read. **R1** —
`fallback` loses no frame `shipped` decodes (a loss is a false convergence and is named).
**R2** (prediction) — the gain is small or absent: the bench defect needs two near-equal
paths 1–2 symbols apart and the 15 m path's delay spread is unmeasured, so the selector
should pick `P = 0` on most decoded frames; the bar for a real-HF win is ≥ 1 of the 4 lost
frames in the 12/16 burst, or any frame in a block that was 0/N shipped, with its lead;
none recovered *and* non-zero leads chosen means alignment is not what fails on this path;
`P = 0` everywhere means the leg is uninformative rather than negative. **R3** — the
station's default receiver (`--t2 --taps 12`) decodes at least what symbol-spaced 6 taps
does on the five recorded blocks; a loss there is a finding about the station default, not
the switch, and is reported separately.

### First, the corpus check: the coherent-rung captures exist

The previous report said *"no real capture holds a coherent-rung decode."* Checked before
anything ran: 66 manifests (63 with `decodes.json`), **84 coherent-rung blocks (rungs 0–8)
keyed across 23 sessions**, 269 attempted (block × capture) pairs, 1 304 frame slots, and
**five recorded coherent bit-exact decodes** — rung 7 and rung 8 at `philippines`
(`20260923T074315Z`), rung 7 at `taiwan` (`080847Z`), rung 7 at `philippines` (`083413Z`
and `084053Z`). `decode_sounding_session.py` scores only frame 0 (`receive_burst(audio, 1)`);
the 4/4, 8/8 and 12/16 in the tracker came from re-decoding those recordings for every
frame, which is what `redecode_coherent_captures.py` now does for every block, every capture
and every arm. The claim was false, and it was one directory listing from being checked.

### Leg 2 — real HF: every coherent key-down, every frame, nine receivers

Arms, all on the identical audio slice: `shipped` / `select` / `fallback` (symbol-spaced, 6
taps); `t2` / `t2_select` / `t2_fallback` (`frac_spaced=True`, 6 taps); `t2_12` /
`t2_12_select` / `t2_12_fallback` (`frac_spaced=True, n_taps=12` — **the station's default
receiver**). 74 (session, receiver) captures, 269 attempted blocks, 1 304 frame slots, of
which the shipped arm demodulated 911 (the rest: no acquisition, or a slot past the end of
the recording).

**R0 passes: 269/269 agree with `decodes.json`, and all four tracker bursts reproduce
slot for slot** — `074315Z philippines` rung 7 **4/4** [0–3] and rung 8 **4/4** [0–3],
`080847Z taiwan` rung 7 **8/8** [0–7], `083413Z philippines` rung 7 **12/16**
[0–7, 9–12]. The fifth recorded block, `084053Z philippines` rung 7, is **6/16** shipped
[0, 4, 6, 7, 8, 11] — a partial burst the tracker never counted, since `decodes.json` only
knew frame 0 had decoded.

| arm | frames bit-exact (of 1 304) | blocks with ≥ 1 | vs `shipped` win/lose, p | vs own-span shipped | leads P=0..4 on its decoded frames | fallback fired / converted |
|---|---|---|---|---|---|---|
| shipped (sym, 6) | **34** | 5 | — | — | [34, 0, 0, 0, 0] | — |
| select | **42** | 8 | **8/0, p = 0.0078** | same | [1, 41, 0, 0, 0] | — |
| fallback | **42** | 8 | **8/0, p = 0.0078** | same | [34, 8, 0, 0, 0] | 591 / 8 |
| t2 (T/2, 6) | **47** | 8 | **13/0, p = 0.00024** | — | [47, 0, 0, 0, 0] | — |
| t2_select | **48** | 9 | **14/0, p = 0.00012** | 1/0 vs t2 | [3, 44, 1, 0, 0] | — |
| t2_fallback | **48** | 9 | **14/0, p = 0.00012** | 1/0 vs t2 | [47, 1, 0, 0, 0] | 580 / 1 |
| t2_12 (T/2, 12 — station default) | 35 | 7 | 5/**4**, p = 1 | **0/12 vs t2, p = 0.00049** | [35, 0, 0, 0, 0] | — |
| t2_12_select | 38 | 8 | 7/**3**, p = 0.34 | 4/1 vs t2_12 | [4, 32, 1, 0, 1] | — |
| t2_12_fallback | 39 | 8 | 7/**2**, p = 0.18 | 4/0 vs t2_12 | [35, 2, 1, 0, 1] | 599 / 4 |

Per block, every block with a decode in any arm (W = manifest `watts_mean`):

| session | receiver | rung | frames | W | shipped | select | fallback | t2 | t2_select | t2_fallback | t2_12 | t2_12_select | t2_12_fallback |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 20260923T073346Z | philippines | 4 | 3 | 57.2 | 0/3 | 0/3 | 0/3 | 0/3 | **1/3** | **1/3** | 0/3 | 0/3 | 0/3 |
| 20260923T073346Z | philippines | 8 | 3 | 48.4 | 0/3 | **2/3** | **2/3** | 2/3 | 2/3 | 2/3 | 2/3 | 2/3 | 2/3 |
| 20260923T074315Z | philippines | 7 | 4 | 52.1 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 |
| 20260923T074315Z | philippines | 8 | 4 | 60.6 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 |
| 20260923T080847Z | philippines | 7 | 8 | 57.8 | 0/8 | **2/8** | **2/8** | **4/8** | 4/8 | 4/8 | 2/8 | 2/8 | 2/8 |
| 20260923T080847Z | taiwan | 7 | 8 | 57.8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| 20260923T083413Z | philippines | 7 | 16 | 54.5 | 12/16 | 12/16 | 12/16 | **13/16** | 13/16 | 13/16 | 10/16 | 10/16 | 11/16 |
| 20260923T084053Z | philippines | 7 | 16 | 53.2 | 6/16 | **9/16** | **9/16** | **11/16** | 11/16 | 11/16 | 5/16 | 7/16 | 7/16 |
| 20260923T084435Z | philippines | 7 | 16 | 58.9 | 0/16 | **1/16** | **1/16** | 1/16 | 1/16 | 1/16 | 0/16 | 1/16 | 1/16 |

Every one-way frame is listed in `results/redecode_coherent_captures.json` and the grader's
output (85 lines: session, receiver, rung, slot, arm, lead). Reading them:

* **R1 passes.** `fallback` loses 0 frames to `shipped`, `t2_fallback` 0 to `t2`,
  `t2_12_fallback` 0 to `t2_12`. `select` also loses 0 to `shipped` here; its only loss in
  the whole leg is `t2_12_select`'s 1 against `t2_12` (slot 10 of `083413Z`, lead 2).
* **R2's prediction was wrong, in the direction that matters: the gain is real and every
  win is at lead 1.** With the switch on, symbol-spaced delivery goes **34 → 42 frames
  (8/0, p = 0.0078)** and 5 → 8 blocks, and the 8 wins are all decoded at `P = 1`. More
  telling than the wins: on the 34 frames the *shipped* receiver decoded, the selector
  chose `P = 1` on **33** (`t2_select`: 33/34; `t2_12_select`: 30/34). So on this path —
  JA1CALL to the Philippines and Taiwan, 21.080 MHz, 2 068–2 900 km — essentially every
  coherent frame that decodes is anchored one symbol (0.5 ms) late by the estimate-side
  rule's own measure: the mechanism the bench found on the two-tap model, at the lag the
  bench put on CCIR `good`. The pre-registered bar is met on both counts: the 12/16 burst's
  lost frame 8 is recovered (by T/2, not by the lead — see below), and three 0/N blocks
  become decodes: `073346Z` rung 8 **0/3 → 2/3**, `080847Z philippines` rung 7 **0/8 → 2/8**
  (4/8 at T/2), `084435Z` rung 7 **0/16 → 1/16**. The fallback fired on 591 of the 911
  demodulated slots and converted 8, so the other 583 misses are not alignment — they are
  level, which is what a −2…−7 dB path against a 0…+2 dB floor should give.
* **T/2 alone buys more than the lead does, and the two overlap almost completely.** The
  station's `--t2` receiver at the shipped 6 taps, lead 0, wins **13/0** over symbol-spaced
  (p = 0.00024), 34 → 47 frames; adding the switch on top of it is **+1/0** (48). On this
  path a fractionally spaced equalizer already holds most of what the one-symbol lead
  holds. *Hypothesis, not a result:* a real first arrival sits at a fractional lag and the
  half-symbol phase captures part of its energy where the symbol-spaced causal window
  captures none; the bench did not show this (T/2 shipped equals symbol-spaced shipped
  there, leg 1 below) because Watterson's taps sit on exact symbol lags.
* **R3 fires, and it is a finding about the station default, not the switch.** The
  receiver the station actually flies, `--t2 --taps 12`, delivers **35 frames against T/2's
  47 at 6 taps — 0 won / 12 lost, p = 0.00049** — and 5/4 against symbol-spaced 6 taps
  (p = 1): on this real path the wider span *loses* what T/2 gained. The losses are lead-0
  frames on the 16-frame Philippines bursts (`083413Z` slots 9 and 11, `084053Z` 4 and 11),
  the same shape as the 2026-09-13 bench note that 12 → 20 taps cost −50 at p = 1.7e−13:
  taps fitted to noise the channel does not carry. The switch recovers part of it (4/0 for
  `t2_12_fallback` over `t2_12`, 39 frames) and not all. The 12-tap default was measured
  on the IC-7300 → FTX-1F bench, where rungs 2 and 1 went 0/3 at 6 taps; it had never been
  measured on an ionospheric capture until now, and here it is the worst of the three
  receivers. That is an owner question of its own (`--taps 6` is one flag) and is outside
  this doc's gate.
* **Two firsts, small, single-block, reported as such.** `073346Z philippines` rung 4
  (QPSK r1/2, 1 653 bps, floor +3.0 dB@4k) decodes **one frame of three at T/2 with the
  switch on, lead 1** — no rung-4 frame had been recovered over the ionosphere before
  (A2: "rung 4 out, 1.6 under") — and only in that arm pair; n = 1. And rung 8 at
  `philippines` in `073346Z`, 2/3 in every arm but shipped, is a coherent block the
  campaign had scored as nothing.

**Threats to validity for this leg.** One transmitter, one antenna, two receivers, one band,
one evening — 9 blocks with any decode, 34–48 frames. The paired counts are small enough
that a single block dominates (`084053Z` supplies 3 of the 8 switch wins and 5 of T/2's 13).
`snr4k_db` on a failed block reads the band and is not quoted. Nothing here is a station
run: it is the corpus re-decoded, which is what recommendation 2(b) asked for and which a
receiver-only change with no wire byte allows.

### Leg 1 — T/2 at the shipped 6 taps (`passband-sim`, `tap_lead_tol = 0.02`)

Sanity: 8/8 on every rung and every arm at +24 dB@4k AWGN through the T/2 receiver, 0
exceptions. Note the tolerance: the main sweep above ran at 0.05, the value the falsifiers
were written against; this leg ran at the **shipped 0.02** (moved on F5), so it is the first
full ladder at the shipped tolerance on any receiver. 2 358 s wall on 2 workers.

Pooled per (rung, channel), 800 frames each, paired:

| rung | channel | shipped | fixed2 | select | fallback | select vs shipped | fallback vs shipped | select vs fixed2 |
|---|---|---|---|---|---|---|---|---|
| 8 | awgn | 0.002 | 0.002 | 0.002 | 0.002 | 0/0 p=1 | 0/0 p=1 | 0/0 p=1 |
| 8 | good | 0.169 | 0.125 | 0.125 | 0.124 | 36/1 p=5.5e-10 | 36/0 p=2.9e-11 | 2/2 p=1 |
| 8 | moderate | 0.417 | 0.199 | 0.208 | 0.208 | 168/0 p=5.3e-51 | 168/0 p=5.3e-51 | 1/8 p=0.039 |
| 8 | poor | 0.453 | 0.748 | 0.171 | 0.170 | 226/1 p=2.1e-66 | 226/0 p=1.9e-68 | 462/1 p=3.9e-137 |
| 4 | awgn | 0.000 | 0.000 | 0.000 | 0.000 | 0/0 p=1 | 0/0 p=1 | 0/0 p=1 |
| 4 | good | 0.211 | 0.109 | 0.113 | 0.113 | 79/0 p=3.3e-24 | 79/0 p=3.3e-24 | 1/4 p=0.38 |
| 4 | moderate | 0.333 | 0.113 | 0.118 | 0.116 | 173/1 p=1.5e-50 | 173/0 p=1.7e-52 | 1/5 p=0.22 |
| 4 | poor | 0.404 | 0.645 | 0.114 | 0.114 | 232/0 p=2.9e-70 | 232/0 p=2.9e-70 | 430/5 p=2.9e-120 |
| 0 | awgn | 0.000 | 0.000 | 0.000 | 0.000 | 0/0 p=1 | 0/0 p=1 | 0/0 p=1 |
| 0 | good | 0.589 | 0.194 | 0.223 | 0.223 | 293/0 p=1.3e-88 | 293/0 p=1.3e-88 | 1/24 p=1.5e-06 |
| 0 | moderate | 0.581 | 0.235 | 0.252 | 0.252 | 263/0 p=1.3e-79 | 263/0 p=1.3e-79 | 2/16 p=0.0013 |
| 0 | poor | 0.634 | 0.932 | 0.294 | 0.294 | 272/0 p=2.6e-82 | 272/0 p=2.6e-82 | 512/1 p=3.8e-152 |

**F1 does not fire** (no cell anywhere with lose > win at any p; `select` 1 742 won / 3
lost over 9 600 frames, `fallback` 1 742 / 0). **F2 does not fire**: rung 8 `moderate`
+8/+12 pooled, shipped **0.275 → select 0.100**, 80% of the gap to the (symbol-spaced,
0 Hz) genie residual. **F3 does not fire** on any rung (`poor`: 226/1, 232/0, 272/0 over
shipped; 462/1, 430/5, 512/1 over `fixed2`). **F4 does not fire**: lead 0 on 95.9% / 97.5% /
100% of AWGN frames above the waterfall — closer to the bar than the main sweep's 99.9%
because 0.02 admits more noise-triggered leads at rung 8's −2 dB cell (25/160 there), which
cost nothing (0/0 on every AWGN cell), as F5 predicted.

Predictions graded: **(1) wrong** — the T/2 shipped arm is *not* lower than symbol-spaced
shipped (rung 8: 0.169/0.417/0.453 against 0.185/0.414/0.440 on good/moderate/poor), so
the probe frame was one frame and the gain available at T/2 is the same size; (2) right;
(4) right; (5) right and smaller (rung 0 `good` 1/24, `moderate` 2/16 against the main
sweep's 3/50 and 2/25, consistent with the tolerance move). Per-cell table:

| rung | channel | SNR@4k | n | shipped | fixed2 | select | fallback | select leads P=0..4 |
|---|---|---|---|---|---|---|---|---|
| 8 | awgn | -2 | 160 | 158/160 (0.012) | 158/160 (0.012) 0/0 p=1 | 158/160 (0.012) 0/0 p=1 | 158/160 (0.012) 0/0 p=1 | [135, 11, 6, 6, 2] |
| 8 | awgn | +0 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [152, 7, 1, 0, 0] |
| 8 | awgn | +4 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 8 | awgn | +8 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 8 | awgn | +12 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 8 | good | -2 | 160 | 83/160 (0.481) | **96/160 (0.400) 13/0 p=0.00024** | **96/160 (0.400) 13/0 p=0.00024** | **96/160 (0.400) 13/0 p=0.00024** | [46, 76, 25, 7, 6] |
| 8 | good | +0 | 160 | 123/160 (0.231) | **130/160 (0.188) 8/1 p=0.039** | **131/160 (0.181) 8/0 p=0.0078** | **131/160 (0.181) 8/0 p=0.0078** | [56, 88, 7, 4, 5] |
| 8 | good | +4 | 160 | 149/160 (0.069) | **155/160 (0.031) 6/0 p=0.031** | 154/160 (0.037) 6/1 p=0.12 | **155/160 (0.031) 6/0 p=0.031** | [73, 75, 6, 4, 2] |
| 8 | good | +8 | 160 | 155/160 (0.031) | 159/160 (0.006) 4/0 p=0.12 | 159/160 (0.006) 4/0 p=0.12 | 159/160 (0.006) 4/0 p=0.12 | [67, 87, 5, 0, 1] |
| 8 | good | +12 | 160 | 155/160 (0.031) | 160/160 (0.000) 5/0 p=0.062 | 160/160 (0.000) 5/0 p=0.062 | 160/160 (0.000) 5/0 p=0.062 | [67, 88, 4, 1, 0] |
| 8 | moderate | -2 | 160 | 44/160 (0.725) | **82/160 (0.488) 39/1 p=7.5e-11** | **82/160 (0.488) 38/0 p=7.3e-12** | **82/160 (0.488) 38/0 p=7.3e-12** | [55, 10, 72, 17, 6] |
| 8 | moderate | +0 | 160 | 81/160 (0.494) | **119/160 (0.256) 38/0 p=7.3e-12** | **117/160 (0.269) 36/0 p=2.9e-11** | **117/160 (0.269) 36/0 p=2.9e-11** | [80, 11, 58, 8, 3] |
| 8 | moderate | +4 | 160 | 109/160 (0.319) | **149/160 (0.069) 40/0 p=1.8e-12** | **147/160 (0.081) 38/0 p=7.3e-12** | **147/160 (0.081) 38/0 p=7.3e-12** | [87, 2, 70, 1, 0] |
| 8 | moderate | +8 | 160 | 116/160 (0.275) | **148/160 (0.075) 32/0 p=4.7e-10** | **147/160 (0.081) 31/0 p=9.3e-10** | **147/160 (0.081) 31/0 p=9.3e-10** | [74, 1, 85, 0, 0] |
| 8 | moderate | +12 | 160 | 116/160 (0.275) | **143/160 (0.106) 27/0 p=1.5e-08** | **141/160 (0.119) 25/0 p=6e-08** | **141/160 (0.119) 25/0 p=6e-08** | [84, 6, 70, 0, 0] |
| 8 | poor | -2 | 160 | 55/160 (0.656) | **10/160 (0.938) 1/46 p=6.8e-13** | **87/160 (0.456) 33/1 p=4.1e-09** | **88/160 (0.450) 33/0 p=2.3e-10** | [86, 2, 0, 1, 71] |
| 8 | poor | +0 | 160 | 83/160 (0.481) | **17/160 (0.894) 1/67 p=4.7e-19** | **131/160 (0.181) 48/0 p=7.1e-15** | **131/160 (0.181) 48/0 p=7.1e-15** | [86, 7, 3, 2, 62] |
| 8 | poor | +4 | 160 | 93/160 (0.419) | **49/160 (0.694) 4/48 p=1.3e-10** | **147/160 (0.081) 54/0 p=1.1e-16** | **147/160 (0.081) 54/0 p=1.1e-16** | [76, 1, 1, 0, 82] |
| 8 | poor | +8 | 160 | 97/160 (0.394) | **55/160 (0.656) 4/46 p=4.5e-10** | **149/160 (0.069) 52/0 p=4.4e-16** | **149/160 (0.069) 52/0 p=4.4e-16** | [70, 0, 1, 0, 89] |
| 8 | poor | +12 | 160 | 110/160 (0.312) | **71/160 (0.556) 1/40 p=3.8e-11** | **149/160 (0.069) 39/0 p=3.6e-12** | **149/160 (0.069) 39/0 p=3.6e-12** | [88, 0, 0, 0, 72] |
| 4 | awgn | +2 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [143, 9, 4, 4, 0] |
| 4 | awgn | +4 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [157, 3, 0, 0, 0] |
| 4 | awgn | +8 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 4 | awgn | +12 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 4 | awgn | +16 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 4 | good | +2 | 160 | 80/160 (0.500) | **104/160 (0.350) 24/0 p=1.2e-07** | **101/160 (0.369) 21/0 p=9.5e-07** | **101/160 (0.369) 21/0 p=9.5e-07** | [56, 73, 18, 6, 7] |
| 4 | good | +4 | 160 | 116/160 (0.275) | **135/160 (0.156) 19/0 p=3.8e-06** | **135/160 (0.156) 19/0 p=3.8e-06** | **135/160 (0.156) 19/0 p=3.8e-06** | [69, 68, 15, 5, 3] |
| 4 | good | +8 | 160 | 135/160 (0.156) | **154/160 (0.037) 19/0 p=3.8e-06** | **154/160 (0.037) 19/0 p=3.8e-06** | **154/160 (0.037) 19/0 p=3.8e-06** | [65, 87, 8, 0, 0] |
| 4 | good | +12 | 160 | 146/160 (0.088) | **160/160 (0.000) 14/0 p=0.00012** | **160/160 (0.000) 14/0 p=0.00012** | **160/160 (0.000) 14/0 p=0.00012** | [73, 84, 3, 0, 0] |
| 4 | good | +16 | 160 | 154/160 (0.037) | **160/160 (0.000) 6/0 p=0.031** | **160/160 (0.000) 6/0 p=0.031** | **160/160 (0.000) 6/0 p=0.031** | [84, 75, 1, 0, 0] |
| 4 | moderate | +2 | 160 | 79/160 (0.506) | **106/160 (0.338) 28/1 p=1.1e-07** | **104/160 (0.350) 26/1 p=4.2e-07** | **105/160 (0.344) 26/0 p=3e-08** | [88, 7, 52, 8, 5] |
| 4 | moderate | +4 | 160 | 104/160 (0.350) | **132/160 (0.175) 29/1 p=5.8e-08** | **131/160 (0.181) 27/0 p=1.5e-08** | **131/160 (0.181) 27/0 p=1.5e-08** | [92, 1, 63, 1, 3] |
| 4 | moderate | +8 | 160 | 106/160 (0.338) | **154/160 (0.037) 48/0 p=7.1e-15** | **154/160 (0.037) 48/0 p=7.1e-15** | **154/160 (0.037) 48/0 p=7.1e-15** | [70, 0, 87, 2, 1] |
| 4 | moderate | +12 | 160 | 131/160 (0.181) | **159/160 (0.006) 28/0 p=7.5e-09** | **158/160 (0.012) 27/0 p=1.5e-08** | **158/160 (0.012) 27/0 p=1.5e-08** | [93, 2, 65, 0, 0] |
| 4 | moderate | +16 | 160 | 114/160 (0.287) | **159/160 (0.006) 45/0 p=5.7e-14** | **159/160 (0.006) 45/0 p=5.7e-14** | **159/160 (0.006) 45/0 p=5.7e-14** | [68, 1, 89, 2, 0] |
| 4 | poor | +2 | 160 | 69/160 (0.569) | **38/160 (0.762) 2/33 p=3.7e-08** | **112/160 (0.300) 43/0 p=2.3e-13** | **112/160 (0.300) 43/0 p=2.3e-13** | [75, 2, 2, 1, 80] |
| 4 | poor | +4 | 160 | 88/160 (0.450) | **43/160 (0.731) 5/50 p=2.1e-10** | **129/160 (0.194) 41/0 p=9.1e-13** | **129/160 (0.194) 41/0 p=9.1e-13** | [84, 3, 1, 1, 71] |
| 4 | poor | +8 | 160 | 106/160 (0.338) | **63/160 (0.606) 2/45 p=1.6e-11** | **154/160 (0.037) 48/0 p=7.1e-15** | **154/160 (0.037) 48/0 p=7.1e-15** | [75, 0, 0, 1, 84] |
| 4 | poor | +12 | 160 | 112/160 (0.300) | **70/160 (0.562) 7/49 p=7.5e-09** | **160/160 (0.000) 48/0 p=7.1e-15** | **160/160 (0.000) 48/0 p=7.1e-15** | [80, 0, 0, 0, 80] |
| 4 | poor | +16 | 160 | 102/160 (0.363) | **70/160 (0.562) 7/39 p=1.8e-06** | **154/160 (0.037) 52/0 p=4.4e-16** | **154/160 (0.037) 52/0 p=4.4e-16** | [77, 0, 0, 0, 83] |
| 0 | awgn | +10 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +14 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +18 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +24 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +30 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | good | +10 | 160 | 33/160 (0.794) | **58/160 (0.637) 25/0 p=6e-08** | **55/160 (0.656) 22/0 p=4.8e-07** | **55/160 (0.656) 22/0 p=4.8e-07** | [79, 76, 5, 0, 0] |
| 0 | good | +14 | 160 | 60/160 (0.625) | **117/160 (0.269) 57/0 p=1.4e-17** | **108/160 (0.325) 48/0 p=7.1e-15** | **108/160 (0.325) 48/0 p=7.1e-15** | [72, 87, 1, 0, 0] |
| 0 | good | +18 | 160 | 79/160 (0.506) | **153/160 (0.044) 74/0 p=1.1e-22** | **147/160 (0.081) 68/0 p=6.8e-21** | **147/160 (0.081) 68/0 p=6.8e-21** | [68, 91, 1, 0, 0] |
| 0 | good | +24 | 160 | 77/160 (0.519) | **157/160 (0.019) 80/0 p=1.7e-24** | **156/160 (0.025) 79/0 p=3.3e-24** | **156/160 (0.025) 79/0 p=3.3e-24** | [63, 96, 1, 0, 0] |
| 0 | good | +30 | 160 | 80/160 (0.500) | **160/160 (0.000) 80/0 p=1.7e-24** | **156/160 (0.025) 76/0 p=2.6e-23** | **156/160 (0.025) 76/0 p=2.6e-23** | [65, 95, 0, 0, 0] |
| 0 | moderate | +10 | 160 | 24/160 (0.850) | **49/160 (0.694) 25/0 p=6e-08** | **47/160 (0.706) 23/0 p=2.4e-07** | **47/160 (0.706) 23/0 p=2.4e-07** | [78, 0, 80, 1, 1] |
| 0 | moderate | +14 | 160 | 53/160 (0.669) | **102/160 (0.363) 49/0 p=3.6e-15** | **94/160 (0.412) 41/0 p=9.1e-13** | **94/160 (0.412) 41/0 p=9.1e-13** | [80, 0, 80, 0, 0] |
| 0 | moderate | +18 | 160 | 78/160 (0.512) | **144/160 (0.100) 68/2 p=4.2e-18** | **145/160 (0.094) 67/0 p=1.4e-20** | **145/160 (0.094) 67/0 p=1.4e-20** | [77, 0, 83, 0, 0] |
| 0 | moderate | +24 | 160 | 94/160 (0.412) | **158/160 (0.012) 64/0 p=1.1e-19** | **155/160 (0.031) 61/0 p=8.7e-19** | **155/160 (0.031) 61/0 p=8.7e-19** | [88, 1, 71, 0, 0] |
| 0 | moderate | +30 | 160 | 86/160 (0.463) | **159/160 (0.006) 73/0 p=2.1e-22** | **157/160 (0.019) 71/0 p=8.5e-22** | **157/160 (0.019) 71/0 p=8.5e-22** | [81, 0, 79, 0, 0] |
| 0 | poor | +10 | 160 | 22/160 (0.863) | **5/160 (0.969) 1/18 p=7.6e-05** | **41/160 (0.744) 19/0 p=3.8e-06** | **41/160 (0.744) 19/0 p=3.8e-06** | [74, 0, 0, 1, 85] |
| 0 | poor | +14 | 160 | 48/160 (0.700) | **12/160 (0.925) 0/36 p=2.9e-11** | **97/160 (0.394) 49/0 p=3.6e-15** | **97/160 (0.394) 49/0 p=3.6e-15** | [81, 1, 0, 0, 78] |
| 0 | poor | +18 | 160 | 63/160 (0.606) | **14/160 (0.912) 3/52 p=1.5e-12** | **134/160 (0.162) 71/0 p=8.5e-22** | **134/160 (0.162) 71/0 p=8.5e-22** | [73, 0, 0, 0, 87] |
| 0 | poor | +24 | 160 | 75/160 (0.531) | **10/160 (0.938) 1/66 p=9.2e-19** | **145/160 (0.094) 70/0 p=1.7e-21** | **145/160 (0.094) 70/0 p=1.7e-21** | [81, 0, 0, 0, 79] |
| 0 | poor | +30 | 160 | 85/160 (0.469) | **13/160 (0.919) 2/74 p=7.7e-20** | **148/160 (0.075) 63/0 p=2.2e-19** | **148/160 (0.075) 63/0 p=2.2e-19** | [83, 0, 0, 0, 77] |

### Leg 1b — T/2 at the station's 12 taps (`passband-sim`, `tap_lead_tol = 0.02`)

Sanity: 8/8 on every rung and arm at +24 dB@4k AWGN through the T/2 receiver at 12 taps, 0
exceptions. 2 291 s wall on 2 workers. Pooled per (rung, channel), 800 frames each, paired:

| rung | channel | shipped | fixed2 | select | fallback | select vs shipped | fallback vs shipped | select vs fixed2 |
|---|---|---|---|---|---|---|---|---|
| 8 | awgn | 0.002 | 0.002 | 0.002 | 0.002 | 0/0 p=1 | 0/0 p=1 | 0/0 p=1 |
| 8 | good | 0.179 | 0.131 | 0.134 | 0.132 | 37/1 p=2.8e-10 | 37/0 p=1.5e-11 | 0/2 p=0.5 |
| 8 | moderate | 0.453 | 0.256 | 0.264 | 0.262 | 152/1 p=2.7e-44 | 152/0 p=3.5e-46 | 3/9 p=0.15 |
| 8 | poor | 0.549 | 0.554 | 0.287 | 0.286 | 210/1 p=1.3e-61 | 210/0 p=1.2e-63 | 216/3 p=4.2e-60 |
| 4 | awgn | 0.000 | 0.000 | 0.000 | 0.000 | 0/0 p=1 | 0/0 p=1 | 0/0 p=1 |
| 4 | good | 0.184 | 0.105 | 0.108 | 0.108 | 61/0 p=8.7e-19 | 61/0 p=8.7e-19 | 2/4 p=0.69 |
| 4 | moderate | 0.321 | 0.159 | 0.161 | 0.160 | 129/1 p=1.9e-37 | 129/0 p=2.9e-39 | 1/3 p=0.62 |
| 4 | poor | 0.451 | 0.446 | 0.292 | 0.291 | 128/1 p=3.8e-37 | 128/0 p=5.9e-39 | 129/6 p=3.6e-31 |
| 0 | awgn | 0.000 | 0.000 | 0.000 | 0.000 | 0/0 p=1 | 0/0 p=1 | 0/0 p=1 |
| 0 | good | 0.575 | 0.190 | 0.210 | 0.210 | 292/0 p=2.5e-88 | 292/0 p=2.5e-88 | 1/17 p=0.00014 |
| 0 | moderate | 0.609 | 0.295 | 0.319 | 0.319 | 232/0 p=2.9e-70 | 232/0 p=2.9e-70 | 2/21 p=6.6e-05 |
| 0 | poor | 0.696 | 0.679 | 0.453 | 0.453 | 195/0 p=4e-59 | 195/0 p=4e-59 | 195/14 p=5.8e-42 |

**F1 does not fire** (`select` 1 436 won / 5 lost over 9 600 frames, `fallback` 1 436 / 0;
no cell with lose > win at any p). **F2 does not fire**: rung 8 `moderate` +8/+12 pooled,
shipped **0.316 → select 0.122**, 75% of the gap to the symbol-spaced 0 Hz genie residual.
**F3 does not fire** on any rung. **F4 does not fire**: lead 0 on 95.5% / 95.1% / 100% of
AWGN frames above the waterfall (the same 0.02-tolerance noise leads as leg 1, 0/0 on every
AWGN cell).

Predictions graded: **(3) right on `fixed2` and wrong on the switch.** At 12 taps the fixed
lead of 2 no longer loses on `poor` — it is a wash (0.554 / 0.446 / 0.679 against shipped
0.549 / 0.451 / 0.696), since the causal window now spans the 4-symbol echo from either
anchor — but the switch's `poor` gain did *not* shrink to nothing: 210/1, 128/1, 195/0,
because at a lead of 4 the wider window still needs the pre-cursor held. What the wider
span does instead is cost the whole receiver: **the 12-tap shipped arm is worse than the
6-tap shipped arm on every fading cell** — rung 8 `moderate` 0.453 against 0.417, `poor`
0.549 against 0.453; rung 4 `poor` 0.451 against 0.404; rung 0 `poor` 0.696 against 0.634
— and the switch at 12 taps ends below the switch at 6 (rung 8 `poor` 0.287 against 0.171,
rung 0 `poor` 0.453 against 0.294). That is the real-HF R3 finding (T/2-12 lost 12/0 to
T/2-6) reproduced on the bench from the other direction: six extra taps fitted to a
2-path channel add estimation noise on every frame and buy span only a longer echo would
use. The 12-tap default was chosen on the IC-7300 → FTX-1F bench for rungs 2 and 1
(`frac_spaced_station.md`), which this ladder does not include; at rungs 0/4/8 on CCIR
profiles, and on the one real path measured, it costs delivery. Per-cell table:

| rung | channel | SNR@4k | n | shipped | fixed2 | select | fallback | select leads P=0..4 |
|---|---|---|---|---|---|---|---|---|
| 8 | awgn | -2 | 160 | 158/160 (0.012) | 158/160 (0.012) 0/0 p=1 | 158/160 (0.012) 0/0 p=1 | 158/160 (0.012) 0/0 p=1 | [135, 9, 10, 5, 1] |
| 8 | awgn | +0 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [149, 6, 3, 2, 0] |
| 8 | awgn | +4 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 8 | awgn | +8 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 8 | awgn | +12 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 8 | good | -2 | 160 | 79/160 (0.506) | **92/160 (0.425) 14/1 p=0.00098** | **91/160 (0.431) 13/1 p=0.0018** | **92/160 (0.425) 13/0 p=0.00024** | [47, 71, 23, 11, 8] |
| 8 | good | +0 | 160 | 121/160 (0.244) | **129/160 (0.194) 8/0 p=0.0078** | **128/160 (0.200) 7/0 p=0.016** | **128/160 (0.200) 7/0 p=0.016** | [57, 81, 8, 8, 6] |
| 8 | good | +4 | 160 | 148/160 (0.075) | **155/160 (0.031) 7/0 p=0.016** | **155/160 (0.031) 7/0 p=0.016** | **155/160 (0.031) 7/0 p=0.016** | [74, 76, 7, 2, 1] |
| 8 | good | +8 | 160 | 155/160 (0.031) | 159/160 (0.006) 4/0 p=0.12 | 159/160 (0.006) 4/0 p=0.12 | 159/160 (0.006) 4/0 p=0.12 | [64, 91, 4, 0, 1] |
| 8 | good | +12 | 160 | 154/160 (0.037) | **160/160 (0.000) 6/0 p=0.031** | **160/160 (0.000) 6/0 p=0.031** | **160/160 (0.000) 6/0 p=0.031** | [68, 88, 3, 1, 0] |
| 8 | moderate | -2 | 160 | 39/160 (0.756) | **64/160 (0.600) 26/1 p=4.2e-07** | **63/160 (0.606) 25/1 p=8e-07** | **64/160 (0.600) 25/0 p=6e-08** | [52, 10, 80, 14, 4] |
| 8 | moderate | +0 | 160 | 73/160 (0.544) | **106/160 (0.338) 34/1 p=2.1e-09** | **103/160 (0.356) 30/0 p=1.9e-09** | **103/160 (0.356) 30/0 p=1.9e-09** | [79, 4, 62, 10, 5] |
| 8 | moderate | +4 | 160 | 107/160 (0.331) | **141/160 (0.119) 35/1 p=1.1e-09** | **142/160 (0.113) 35/0 p=5.8e-11** | **142/160 (0.113) 35/0 p=5.8e-11** | [80, 6, 70, 3, 1] |
| 8 | moderate | +8 | 160 | 113/160 (0.294) | **145/160 (0.094) 33/1 p=4.1e-09** | **145/160 (0.094) 32/0 p=4.7e-10** | **145/160 (0.094) 32/0 p=4.7e-10** | [73, 0, 87, 0, 0] |
| 8 | moderate | +12 | 160 | 106/160 (0.338) | **139/160 (0.131) 33/0 p=2.3e-10** | **136/160 (0.150) 30/0 p=1.9e-09** | **136/160 (0.150) 30/0 p=1.9e-09** | [83, 5, 72, 0, 0] |
| 8 | poor | -2 | 160 | 35/160 (0.781) | 34/160 (0.787) 2/3 p=1 | **52/160 (0.675) 18/1 p=7.6e-05** | **53/160 (0.669) 18/0 p=7.6e-06** | [69, 3, 3, 8, 77] |
| 8 | poor | +0 | 160 | 67/160 (0.581) | 64/160 (0.600) 1/4 p=0.38 | **104/160 (0.350) 37/0 p=1.5e-11** | **104/160 (0.350) 37/0 p=1.5e-11** | [88, 4, 0, 8, 60] |
| 8 | poor | +4 | 160 | 83/160 (0.481) | 82/160 (0.488) 1/2 p=1 | **134/160 (0.162) 51/0 p=8.9e-16** | **134/160 (0.162) 51/0 p=8.9e-16** | [73, 3, 2, 0, 82] |
| 8 | poor | +8 | 160 | 79/160 (0.506) | 79/160 (0.506) 2/2 p=1 | **140/160 (0.125) 61/0 p=8.7e-19** | **140/160 (0.125) 61/0 p=8.7e-19** | [69, 0, 0, 1, 90] |
| 8 | poor | +12 | 160 | 97/160 (0.394) | 98/160 (0.387) 1/0 p=1 | **140/160 (0.125) 43/0 p=2.3e-13** | **140/160 (0.125) 43/0 p=2.3e-13** | [88, 0, 0, 0, 72] |
| 4 | awgn | +2 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [129, 18, 6, 5, 2] |
| 4 | awgn | +4 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [152, 2, 4, 2, 0] |
| 4 | awgn | +8 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 4 | awgn | +12 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 4 | awgn | +16 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 4 | good | +2 | 160 | 88/160 (0.450) | **107/160 (0.331) 19/0 p=3.8e-06** | **107/160 (0.331) 19/0 p=3.8e-06** | **107/160 (0.331) 19/0 p=3.8e-06** | [54, 73, 17, 11, 5] |
| 4 | good | +4 | 160 | 116/160 (0.275) | **135/160 (0.156) 19/0 p=3.8e-06** | **134/160 (0.162) 18/0 p=7.6e-06** | **134/160 (0.162) 18/0 p=7.6e-06** | [70, 69, 15, 4, 2] |
| 4 | good | +8 | 160 | 143/160 (0.106) | **154/160 (0.037) 11/0 p=0.00098** | **153/160 (0.044) 10/0 p=0.002** | **153/160 (0.044) 10/0 p=0.002** | [69, 85, 5, 1, 0] |
| 4 | good | +12 | 160 | 150/160 (0.062) | **160/160 (0.000) 10/0 p=0.002** | **160/160 (0.000) 10/0 p=0.002** | **160/160 (0.000) 10/0 p=0.002** | [74, 81, 5, 0, 0] |
| 4 | good | +16 | 160 | 156/160 (0.025) | 160/160 (0.000) 4/0 p=0.12 | 160/160 (0.000) 4/0 p=0.12 | 160/160 (0.000) 4/0 p=0.12 | [85, 74, 1, 0, 0] |
| 4 | moderate | +2 | 160 | 81/160 (0.494) | **102/160 (0.363) 21/0 p=9.5e-07** | **102/160 (0.363) 21/0 p=9.5e-07** | **102/160 (0.363) 21/0 p=9.5e-07** | [88, 6, 52, 8, 6] |
| 4 | moderate | +4 | 160 | 101/160 (0.369) | **123/160 (0.231) 23/1 p=3e-06** | **122/160 (0.238) 21/0 p=9.5e-07** | **122/160 (0.238) 21/0 p=9.5e-07** | [92, 3, 60, 3, 2] |
| 4 | moderate | +8 | 160 | 110/160 (0.312) | **144/160 (0.100) 34/0 p=1.2e-10** | **144/160 (0.100) 34/0 p=1.2e-10** | **144/160 (0.100) 34/0 p=1.2e-10** | [69, 1, 86, 4, 0] |
| 4 | moderate | +12 | 160 | 132/160 (0.175) | **154/160 (0.037) 22/0 p=4.8e-07** | **153/160 (0.044) 21/0 p=9.5e-07** | **153/160 (0.044) 21/0 p=9.5e-07** | [91, 4, 65, 0, 0] |
| 4 | moderate | +16 | 160 | 119/160 (0.256) | **150/160 (0.062) 32/1 p=7.9e-09** | **150/160 (0.062) 32/1 p=7.9e-09** | **151/160 (0.056) 32/0 p=4.7e-10** | [67, 2, 89, 2, 0] |
| 4 | poor | +2 | 160 | 59/160 (0.631) | 59/160 (0.631) 2/2 p=1 | **79/160 (0.506) 21/1 p=1.1e-05** | **80/160 (0.500) 21/0 p=9.5e-07** | [60, 6, 10, 3, 81] |
| 4 | poor | +4 | 160 | 75/160 (0.531) | 76/160 (0.525) 2/1 p=1 | **95/160 (0.406) 20/0 p=1.9e-06** | **95/160 (0.406) 20/0 p=1.9e-06** | [76, 6, 2, 5, 71] |
| 4 | poor | +8 | 160 | 98/160 (0.387) | 98/160 (0.387) 2/2 p=1 | **124/160 (0.225) 26/0 p=3e-08** | **124/160 (0.225) 26/0 p=3e-08** | [73, 1, 2, 0, 84] |
| 4 | poor | +12 | 160 | 106/160 (0.338) | 108/160 (0.325) 4/2 p=0.69 | **138/160 (0.137) 32/0 p=4.7e-10** | **138/160 (0.137) 32/0 p=4.7e-10** | [80, 0, 0, 0, 80] |
| 4 | poor | +16 | 160 | 101/160 (0.369) | 102/160 (0.363) 2/1 p=1 | **130/160 (0.188) 29/0 p=3.7e-09** | **130/160 (0.188) 29/0 p=3.7e-09** | [77, 0, 0, 0, 83] |
| 0 | awgn | +10 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +14 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +18 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +24 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | awgn | +30 | 160 | 160/160 (0.000) | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | 160/160 (0.000) 0/0 p=1 | [160, 0, 0, 0, 0] |
| 0 | good | +10 | 160 | 33/160 (0.794) | **62/160 (0.613) 29/0 p=3.7e-09** | **57/160 (0.644) 24/0 p=1.2e-07** | **57/160 (0.644) 24/0 p=1.2e-07** | [78, 74, 6, 2, 0] |
| 0 | good | +14 | 160 | 61/160 (0.619) | **117/160 (0.269) 56/0 p=2.8e-17** | **109/160 (0.319) 48/0 p=7.1e-15** | **109/160 (0.319) 48/0 p=7.1e-15** | [72, 87, 0, 1, 0] |
| 0 | good | +18 | 160 | 83/160 (0.481) | **152/160 (0.050) 69/0 p=3.4e-21** | **150/160 (0.062) 67/0 p=1.4e-20** | **150/160 (0.062) 67/0 p=1.4e-20** | [69, 91, 0, 0, 0] |
| 0 | good | +24 | 160 | 81/160 (0.494) | **157/160 (0.019) 76/0 p=2.6e-23** | **157/160 (0.019) 76/0 p=2.6e-23** | **157/160 (0.019) 76/0 p=2.6e-23** | [61, 98, 1, 0, 0] |
| 0 | good | +30 | 160 | 82/160 (0.488) | **160/160 (0.000) 78/0 p=6.6e-24** | **159/160 (0.006) 77/0 p=1.3e-23** | **159/160 (0.006) 77/0 p=1.3e-23** | [64, 96, 0, 0, 0] |
| 0 | moderate | +10 | 160 | 23/160 (0.856) | **46/160 (0.713) 23/0 p=2.4e-07** | **44/160 (0.725) 21/0 p=9.5e-07** | **44/160 (0.725) 21/0 p=9.5e-07** | [77, 1, 81, 1, 0] |
| 0 | moderate | +14 | 160 | 51/160 (0.681) | **97/160 (0.394) 46/0 p=2.8e-14** | **87/160 (0.456) 36/0 p=2.9e-11** | **87/160 (0.456) 36/0 p=2.9e-11** | [80, 0, 79, 1, 0] |
| 0 | moderate | +18 | 160 | 66/160 (0.588) | **132/160 (0.175) 67/1 p=4.7e-19** | **128/160 (0.200) 62/0 p=4.3e-19** | **128/160 (0.200) 62/0 p=4.3e-19** | [77, 0, 83, 0, 0] |
| 0 | moderate | +24 | 160 | 91/160 (0.431) | **147/160 (0.081) 57/1 p=4.1e-16** | **146/160 (0.088) 55/0 p=5.6e-17** | **146/160 (0.088) 55/0 p=5.6e-17** | [88, 1, 71, 0, 0] |
| 0 | moderate | +30 | 160 | 82/160 (0.488) | **142/160 (0.113) 60/0 p=1.7e-18** | **140/160 (0.125) 58/0 p=6.9e-18** | **140/160 (0.125) 58/0 p=6.9e-18** | [81, 0, 79, 0, 0] |
| 0 | poor | +10 | 160 | 19/160 (0.881) | 22/160 (0.863) 3/0 p=0.25 | **35/160 (0.781) 16/0 p=3.1e-05** | **35/160 (0.781) 16/0 p=3.1e-05** | [76, 1, 0, 0, 83] |
| 0 | poor | +14 | 160 | 42/160 (0.738) | 44/160 (0.725) 2/0 p=0.5 | **80/160 (0.500) 38/0 p=7.3e-12** | **80/160 (0.500) 38/0 p=7.3e-12** | [80, 1, 0, 0, 79] |
| 0 | poor | +18 | 160 | 52/160 (0.675) | 55/160 (0.656) 4/1 p=0.38 | **101/160 (0.369) 49/0 p=3.6e-15** | **101/160 (0.369) 49/0 p=3.6e-15** | [72, 0, 0, 0, 88] |
| 0 | poor | +24 | 160 | 60/160 (0.625) | **66/160 (0.588) 6/0 p=0.031** | **112/160 (0.300) 52/0 p=4.4e-16** | **112/160 (0.300) 52/0 p=4.4e-16** | [82, 0, 0, 0, 78] |
| 0 | poor | +30 | 160 | 70/160 (0.562) | 70/160 (0.562) 3/3 p=1 | **110/160 (0.312) 40/0 p=1.8e-12** | **110/160 (0.312) 40/0 p=1.8e-12** | [83, 0, 0, 0, 77] |

### What this does to the default gate

Recommendation 2's two prerequisites were (a) the `t2` leg through the station's own
receiver and (b) the switch on a captured real path with no loss. **(b) is met and then
some**: on the real corpus `fallback` loses 0 frames at every span and wins 8/0
symbol-spaced, 1/0 over T/2 at 6 taps and 4/0 over T/2 at 12; the selector's `P = 1` on 33
of 34 decoded real frames says the mechanism is on the path, not only in the model. **(a) is
met at 6 taps** (F1–F4 all pass on the T/2 receiver, 80% of the rung-8 gap) and at 12 taps
as graded in leg 1b. So `tap_lead_max = 4, tap_lead_fallback = True` is ready for the owner
as a receiver-only default on the coherent rungs, with one thing the gate should carry with
it: **the station's `--taps 12` default lost 12/0 frames to 6 taps on the only real captures
the coherent rungs have**, and that decision is older (2026-09-13, bench) and separate.
Taking the switch does not settle it; it makes it more visible, since the switch's own gain
at 12 taps on the real path (4/0) is a third of what dropping to 6 taps buys (12/0).

Still open, unchanged: the timing stage underneath (recommendation 3), the tolerance's
other half (F5), and a real profile with a diffuse or late-fading first arrival, which one
evening on one path does not supply.
