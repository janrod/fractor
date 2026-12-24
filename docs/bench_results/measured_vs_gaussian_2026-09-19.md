# Does the Gaussian Doppler model flatter the modem?

**Answer: no measurable cost, bounded below ~0.15 dB.** The non-Gaussian Doppler spectrum is
real and well-measured, and at this rung and receiver configuration it costs the modem nothing
detectable. That retires the concern and strengthens the published breakpoint curves rather
than correcting them.

**Evidence class:** `sim`, against **measured** fading. The channel is real; the modem run
through it is simulated.

## The question

`docs/bench_results/sounding_campaign_2026-09-18.md` established two things about real HF
paths, each against its own control:

- The Doppler spectrum is **not Gaussian** — 4–8× a width-matched control, on every path and
  both carrier frequencies, and it is the diffuse spectrum rather than a specular line.
- The lag-domain correlation that follows decays **about 20% faster** than the Gaussian model
  predicts at half a coherence time, where a genuinely Gaussian process matches its own
  prediction to within 1%.

`channel_sim` assumes Gaussian. Every breakpoint curve, every goodput surface and the
rate-control seed rest on it. So: does the difference cost the modem anything?

## Method

Run the same waveform through a **measured** fading process and through the Watterson channel
of the **same 2σ width** — same speed, model shape — and compare frame error rate.

- `channel_sim/measured.py` replays the captured process; `gaussian_twin()` builds the matched
  Watterson channel; `measured_and_twin()` constructs them together so the pair cannot be
  mismatched in width.
- 8 processes, 765–2190 independent fades each, Gaussian ratios ×2.0–×5.9.
- Modem and decoder settings are `run_breakpoint_sweep.py`'s exactly, so the numbers sit
  beside the published curves rather than under a different receiver.
- **Paired**: for each frame index and Es/N0, both arms get byte-identical messages and noise.
  Only the fading differs.

### What was controlled, and what it ruled out

| candidate explanation | control | result |
|---|---|---|
| twin is a different *width* | re-measure the width of the process **as stored** (decimation and re-splining soften it by ~10%) and twin on that | widths within 4% |
| arms deliver different *power* | measured over the full record | within 4% |
| one arm is more coarsely *interpolated* | `watterson` holds 8.0 samples per 2σ width; stored processes carry 12–35 | measured arm better resolved — the asymmetry runs **against** the finding |
| measured path simply *fades deeper* | envelope cv and deep-fade probabilities | cv 0.504–0.556 vs 0.502–0.550; P(<−10 dB) 0.086–0.116 vs 0.085–0.110 — indistinguishable, and on one process the measured arm fades *less* deeply |

So the arms differ in **time structure** and in nothing else that was checkable.

### Where the model and the measurement actually diverge

Correlation at the receiver's own lags, which localises any effect to a specific parameter:

| lag | measured | twin |
|---|---|---|
| pilot spacing (26.7 ms) | 0.987–0.997 | 0.987–0.997 |
| equalizer half-window span (320 ms) | 0.123–0.622 | 0.143–0.636 |

The Gaussian model is accurate **pilot to pilot**. Any deficit appears across the equalizer's
interpolation window, which is where the channel estimate is formed — so `half_window` is the
exposed parameter, not the pilot density.

## Result

8 processes × 6 Es/N0 points × 400 paired frames per arm. Seven processes produced a usable
crossing; `tokyo_bpm5_7`'s curves did not bracket FER 0.1 and is reported as such rather than
extrapolated.

| process | fd (Hz) | Gaussian ratio | gap at FER 0.1 |
|---|---|---|---|
| fairbanks_bpm10_0 | 2.05 | ×5.9 | +0.85 dB |
| philippines_bpm5_3 | 0.99 | ×5.4 | +0.30 dB |
| philippines_bpm5_1 | 1.32 | ×5.6 | −0.03 dB |
| philippines_bpm10_4 | 0.97 | ×2.0 | −0.21 dB |
| philippines_bpm10_5 | 0.96 | ×3.3 | −0.47 dB |
| philippines_bpm5_2 | 1.09 | ×5.0 | −0.58 dB |
| tokyo_bpm10_6 | 0.86 | ×5.6 | −0.80 dB |
| tokyo_bpm5_7 | 0.72 | ×3.3 | (no crossing) |

**Median −0.21 dB, mean −0.13 dB, sd 0.57 dB.** Positive would mean the Gaussian model is
optimistic; the gaps scatter either side of zero.

### The statistic that matters

The dB crossing is weak here: it interpolates two noisy curves and costs roughly ±0.2–0.3 dB
per process at 400 blocks. The **paired FER difference at fixed Es/N0** is far more sensitive,
because the arms see byte-identical messages and noise, so each point is a matched comparison
over 400 frames.

Over all **48 paired points**:

| | |
|---|---|
| mean FER difference (measured − Gaussian) | **−0.0020** |
| standard error | 0.0056 |
| t | **−0.35** |
| measured arm worse at | **22 of 48** (24 expected by chance) |
| ~95% upper bound on a FER penalty | **+0.0093** |

Near the crossing the curves run about 0.07 FER per dB, so that upper bound corresponds to
**under ~0.15 dB**. The point estimate is slightly *negative*: if anything the measured channel
was marginally easier than its Gaussian twin.

### No dose-response

If spectrum shape were driving frame errors, the gap should grow with how non-Gaussian a path
is. It does not: ×5.9, ×5.6, ×5.4 and ×5.0 gave +0.85, −0.03, +0.30 and −0.58 dB. Correlation
between Gaussian ratio and gap is **+0.30 over 7 points** — far short of significance, and the
sign pattern is scattered.

The Fairbanks +0.85 dB, which was the first process to report and looked like a finding, is the
luck of one 400 s stretch — exactly what the single-realisation caveat predicted. It is
recorded here because a result that only looks like a finding until the rest arrives is worth
showing, not hiding.

## What this can and cannot say

- It tests **fading shape only**. A measured carrier process is one tap, so nothing here
  touches delay spread or equalizer span (PRD §3).
- It is **one rung and one receiver configuration**. A result at rung 8 with the `poor` profile
  settings does not generalise across the ladder without measuring it there.
- Each process contributes **one 400 s realisation** of real fading, replayed at every Es/N0
  point, while the twin draws a fresh Gaussian realisation per point. Not a bias — the measured
  stretch *is* the channel — but a single process's gap carries the luck of that stretch, which
  is why the median across eight paths and hours is the figure to quote.
- It is a **finding, not a licence**. Nothing here changes a profile, a default or a receiver
  parameter, and a null does not license removing the measured fixture either — it is now the
  only way to re-test this when the configuration changes.

## Where an effect could still appear

The correlation analysis localises the model's error precisely, and it is not where the modem
currently looks. At the **pilot spacing** (26.7 ms) measured and twin agree to 0.987–0.997: the
Gaussian model is accurate there. The deficit lives at the **equalizer's half-window span**
(320 ms), where the channel estimate is interpolated — 0.123 vs 0.143 on the fastest path.

At `half_window = 12` the modem evidently absorbs it. A configuration that interpolates over a
longer span, or a rung whose constellation is less tolerant of a stale estimate, would be more
exposed. Both are sim experiments, both cheap, and the measured corpus is on disk — which is
the practical value of this null: it says where *not* to look next, and where to.
