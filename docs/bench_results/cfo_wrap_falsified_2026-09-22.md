# The CFO wrap is not the mid-ladder defect — and the fix for what is, is already in the tree

**Evidence class:** `passband-sim`. Nothing here has been on the air.
**Date:** 2026-09-22. **Harness:** `scripts/run_cfo_wrap_margin.py`
(tests: `scripts/tests/test_run_cfo_wrap_margin.py`).
**Data:** `results/cfo_wrap_{margin,margin_deep,mech,m}.json` (gitignored, as this repo
does for results).

## Verdict

**Falsified.** The wrap resolver's discriminant *does* collapse under fading — median
best/2nd margin **2.00 on `ccir_moderate` against 2.64 on AWGN at −4 dB@4k**, p10
**1.05 against 2.26**, wrap fraction **0.16 against 0.00** — but a genie arm handed the
**correct wrap branch on every frame**, paired on identical audio, delivers **exactly
what the shipped receiver delivers** at 11 of 12 operating points. Floor gain: **+0.0 dB
on both channels.** The one exception is AWGN at −10 dB@4k, 4/32 → 5/32.

So [`sync_loss_under_fading_2026-09-22.md`](sync_loss_under_fading_2026-09-22.md)'s
4 dB is in the right *stage* and the wrong *term*. It is Schmidl–Cox **precision**
against a 1.0–1.5 Hz tolerance cliff, not wrap resolution. And most of that term is
already recoverable without writing any receiver code: the coherence-bounded fine-CFO
stage `a49e119` shipped is **switched off** in the mid-ladder harness, worth
**+4.1 dB on AWGN and +1.1 dB on `ccir_moderate`** when turned back on.

## Why the 125 Hz errors were misread

A raw Schmidl–Cox reading is `angle(P)·fs/(2π·ls·sps)` and `angle` is bounded to ±π, so
the raw estimate **cannot leave ±62.5 Hz** at this geometry. The p90 ≈ 125 Hz in the
sync-loss table is therefore necessarily **post-resolver**: only `_resolve_cfo_wrap` adds
whole multiples of `fs/(ls·sps)`. Reading a post-resolver error as an estimator error is
what named the wrong defect.

Separating them is the whole measurement. The **branch-corrected** residual —
`acq.cfo_hz + correct_k·step − true` — is what the tolerance cliff actually sees:

| `ccir_moderate`, R=8, m=64 | 0 | −2 | −4 | −6 | −8 | −10 |
|---|---|---|---|---|---|---|
| median \|err\| (Hz) | 0.19 | 0.37 | 0.50 | 0.80 | 1.21 | 1.85 |
| p90 (Hz) | 0.55 | 1.06 | 1.58 | 2.45 | 5.18 | 7.36 |
| **fraction past the 1.0 Hz cliff** | 0.03 | 0.12 | **0.22** | **0.34** | **0.62** | **0.72** |
| shipped delivered /32 | 30 | 26 | 20 | 13 | 6 | 3 |

No bimodality, no alias step, and the over-cliff fraction tracks the delivery curve
point for point. That is the mechanism.

## The decomposition

R=8 (frame T = 8.06 s), 2000 chips/s, `ota_m=64`, `fine_cfo=False`, dial 0 Hz, **32
frames per point**, every arm on the **same audio**. Floors at the ladder's own
criterion (lowest SNR@4k whose delivery, and every point above it, is ≥ 0.55),
interpolated between 2 dB grid points — which buys resolution, not accuracy: with 32
frames the binomial standard error on 0.55 is ±0.088, so read these as **±1 dB and read
the ordering**.

| arm | what it is handed | awgn | vs shipped | `ccir_moderate` | vs shipped |
|---|---|---|---|---|---|
| `shipped` | nothing (the deployed receiver) | −7.20 | — | −4.69 | — |
| `genie_wrap` | the correct wrap **branch** | −7.20 | **+0.0** | −4.69 | **+0.0** |
| `recv_fine` | `fine_cfo=True` (a config flag) | −11.35 | **+4.1** | −5.76 | **+1.1** |
| `true_cfo` | the exact carrier offset | −12.32 | +5.1 | −6.93 | +2.2 |
| `gt_genie_wrap` | genie timing + correct branch | −7.54 | +0.3 | −6.76 | +2.1 |
| `gt_true_cfo` | genie timing + exact offset | −12.90 | +5.7 | −11.60 | +6.9 |

`recv_off`, the literal `OTALink.receive` path with the shipped config, reproduces
`shipped` at **every one of the 18 points measured** — which is what licenses reading
the five hand-built arms as the receiver.

Three things fall out.

**The wrap is worth nothing, twice.** `genie_wrap` = `shipped` with shipped timing, and
`gt_genie_wrap` ≈ `gt_true_cfo` − 5.1 dB *on AWGN* with genie timing. Granting the branch
changes nothing either way. The reason is in the discriminant itself: the median
`c_correct/c_best` is **1.000 at every one of the 18 points**. The correct candidate *is*
the winner in the median frame; wraps happen only where the discriminant has gone flat
(margin min 1.00–1.01), i.e. on frames whose preamble is already buried in noise or a
fade — and those frames do not decode on either branch.

**`ccir_moderate` is timing-and-CFO jointly, not CFO alone.** At −4 dB, 32 frames:
shipped 20/32 → `true_cfo` 25/32 (CFO precision alone, +5 frames) → `gt_genie_wrap`
26/32 (timing alone, +6 frames) → `gt_true_cfo` 32/32. On AWGN the timing term is
absent (`gt_genie_wrap` +0.3 dB) and the whole 5.1 dB is CFO.

**The genie ceiling is the code, not the channel.** `gt_true_cfo` reaches 32/32 at
−12 dB@4k on AWGN and 15/32 on moderate, and **0/32 at −14 on both** — the turbo/LDPC
limit, consistent with the sync-loss ladder's `chip_rate` arm landing at −12.

## H1 vs H2: what actually degrades the discriminant

Two candidate mechanisms for the margin collapse, each isolated by a channel that has
one property and not the other. 32 frames, paired seeds, −4 dB@4k:

| channel | margin med | wrap frac | err med | err p90 | >1 Hz | shipped /32 |
|---|---|---|---|---|---|---|
| `awgn` | 2.63 | 0.00 | 0.38 | 0.90 | 0.09 | 27 |
| **flat Rayleigh 0.5 Hz** (moving, not selective) | 2.37 | 0.12 | 0.49 | 1.95 | 0.31 | 20 |
| **flat Rayleigh 1.0 Hz** | 2.21 | **0.25** | **0.84** | **4.50** | **0.44** | **14** |
| **static two-tap 1 ms** (selective, not moving) | **2.03** | 0.12 | 0.48 | 1.58 | 0.22 | 22 |
| **static two-tap 2 ms** | **1.99** | 0.06 | 0.32 | 1.80 | 0.25 | 24 |
| `ccir_moderate` (1 ms, 0.5 Hz) | 2.11 | 0.12 | 0.35 | 2.23 | 0.25 | 18 |

Both mechanisms are real and they act on different quantities.

* **H2 (delay spread splitting the PN peak) owns the margin.** A *static* two-tap
  channel degrades the median margin **more** than a flat channel moving at 1.0 Hz
  (2.03 / 1.99 against 2.21, from AWGN's 2.63) — with zero Doppler. The discriminant
  correlates against the transmitted PN, and a 1–4 chip echo splits its peak whether or
  not the channel moves.
* **H1 (time variation) owns everything that matters.** Delivery, the Schmidl–Cox
  residual and the wrap *rate* all track **Doppler and not delay spread**: flat 1.0 Hz
  is the worst row on every one of them, while the static two-tap rows sit at AWGN's own
  estimator error (0.32–0.48 Hz median against 0.38).

So the coordinator's re-framing is half right and the half that is right is the half
that does not matter. H2 explains the margin collapse; the margin collapse costs
nothing. The loss is H1's, acting one stage earlier — on `estimate_cfo_timing`, whose
repeated-preamble autocorrelation is insensitive to a *static* filter (the same filter
applies to both halves of the lag) and is degraded by a moving one.

This sits alongside, not against, the split leg's flat +7.5…+8.8 dB across 0.1–1.0 Hz:
that leg measured `passband` minus `genie_channel`, a cumulative difference carrying
timing, CFO **and** channel estimation together. Only the terms separate by Doppler.

## The `ota_m` prediction: falsified, and the opposite is true

Predicted: wrap resolution gets **worse** as `m` rises, because a longer acquisition
preamble pushes the de-rotation window further out. Measured on `ccir_moderate`, 32
frames per point:

| `ota_m` | preamble | wrap frac @−4 | err med @−4 | err p90 @−4 | shipped @−4 | shipped @−8 |
|---|---|---|---|---|---|---|
| 16 | 0.128 s | 0.12 | 1.13 | 4.57 | 13/32 | 5/32 |
| 32 | 0.256 s | 0.06 | 0.74 | 3.37 | 16/32 | 3/32 |
| 64 | 0.512 s | **0.03** | **0.41** | **1.23** | 20/32 | 8/32 |
| 128 | 1.024 s | **0.03** | 0.40 | 1.41 | 21/32 | 6/32 |

Wrap fraction falls monotonically 0.12 → 0.03, the estimator error falls 1.13 → 0.40 Hz
median and 4.57 → 1.23 Hz p90, and delivery rises 13 → 21 of 32. Raising `m` improves
wrap resolution *and* precision together; the median margin does drift down
(2.11 → 1.78) but, as everywhere else here, the margin is not what delivers. The
family's `m=64` choice is vindicated for a second, independent reason, and `m=128` buys
nothing further at −4 dB for twice the preamble.

## What to do instead

1. **Do not fix the wrap resolver.** It is not costing frames at this geometry, at any
   SNR from 0 to −10 dB@4k, on either channel. `cfo_wrap_candidates` remains load-bearing
   for its actual job — a real ±150 Hz dial offset, where the resolver is correct and the
   frame is undecodable without it (asserted at +100 Hz in the harness tests).
2. **Re-measure the mid-ladder family with `fine_cfo=True`.** `run_midladder_rungs`
   set `FINE_CFO = False` in `77b0816` on the finding that the stage "fits the fade
   rather than a CFO". `a49e119` bounded that stage's baseline at the coherence time and
   made it non-coherent across segments — **the same day, after that constant was set** —
   and the family never picked it up. `OTALinkConfig.fine_cfo` is `True` by default, so
   this family is the thing that differs from the deployed receiver. Worth +4.1 dB on
   AWGN and +1.1 dB on `ccir_moderate` at R=8 / `m=64` / the 0.55 criterion, and it
   independently reproduces `a49e119`'s own bound sweep at the same operating point.
   Flipping it re-declares the family's published floors, so it is **flagged here, not
   flipped** — legs A–E want a deliberate re-run.
3. **The remaining moderate gap is timing.** With `fine_cfo` on, `ccir_moderate` still
   sits at −5.8 against `gt_true_cfo`'s −11.6, and the decomposition above puts roughly
   half of the rest in timing recovery (+2.1 dB from genie timing alone at −4 dB). That
   is the sync-loss ladder's separate ~2 dB term and it is still unaddressed.

## Threats to validity

* 32 frames/point on a 2 dB grid. Floor *differences* are ±1 dB; the +0.0 dB wrap result
  is stronger than that, because it is 11 of 12 points **frame-for-frame identical**, not
  a floor subtraction.
* One spread factor (R=8, T = 8.06 s) and one chip rate (2000). The alias step is
  `fs/(ls·sps)`; a different geometry is a different step.
* Dial offset 0 Hz throughout the sweeps, so `correct_k` is 0 in every swept frame. The
  resolver's *intended* case — a dial past the ±62.5 Hz capture range — is exercised only
  in the harness tests (+100 Hz → `k = +1`, resolved to within 1 Hz), not swept. **This
  result says the resolver is not the mid-ladder defect; it does not say the resolver is
  useless.**
* AWGN at −4 dB@4k delivered 32/32 on the `margin` seed set and 27/32 on the `mech` set.
  Both are 32 independent frames at the same operating point; the spread is wider than a
  common binomial comfortably allows and is a reminder that single-point reads here carry
  a few frames of slop. Every comparison in this note is *within* a seed set.
* `fine_cfo` was A/B'd through `OTALink.receive` at this geometry only. `a49e119`'s own
  bound sweep is the corroborating measurement, not an independent one.
