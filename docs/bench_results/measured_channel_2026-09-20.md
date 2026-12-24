# Measured fading and real HF noise, together — and which one actually matters

**Evidence class:** `sim`, against **measured fading and real captured noise**. The fading is
real (or synthetic where a row says so), the noise is real, the modem is simulated, nothing was
transmitted. Harness `scripts/run_measured_channel_bench.py`.

Two campaigns measured the two halves separately and neither said what happens when a frame
meets both. There was no reason to assume they add: a deep fade and an impulse are independent
at the frame level but not at the *bit* level, and an impulse landing inside a fade is exactly
when the decoder has least margin.

## The answer

**They add, and fading dominates.** A fully paired 2×2 — fading {flat, faded} × noise {AWGN,
real captured} on the same frames with the same seeds — at rung 8, pooled over 5–7 SNR points
from 0 to 16 dB:

| channel | flat+AWGN | flat+real | faded+AWGN | faded+real | interaction | noise-under-fading |
|---|---|---|---|---|---|---|
| synthetic 0.1 Hz (CCIR `good`) | 0.000 | 0.030 | **0.070** | 0.095 | −0.005 | p = 0.23 |
| synthetic 0.5 Hz (CCIR `moderate`) | 0.000 | 0.030 | **0.290** | 0.320 | +0.000 | p = 0.29 |
| synthetic 1.0 Hz | 0.000 | 0.030 | **0.235** | 0.295 | +0.030 | p = 0.11 |
| measured 0.72 Hz | 0.000 | 0.017 | **0.188** | 0.221 | +0.017 | p = 0.13 |
| measured 2.05 Hz | 0.000 | 0.017 | **0.160** | 0.195 | +0.019 | p = 0.10 |

The interaction — *both* minus *noise* minus *fading* — runs −0.005 to +0.030 and is **never
significant**. Adding real noise on top of fading never reaches significance either (p = 0.10 to
0.29). So the two costs are separable, and on any path above 0.5 Hz fading is **6–10× the
larger**.

**Where it is not larger.** On a CCIR `good` path (0.1 Hz) fading costs 7.0% and real noise
3.0% — the same order. The relative importance of the real-noise finding is therefore a
function of the path's Doppler, and quoting either figure without its operating point would be
the mistake this repo's measurement discipline exists to prevent.

## The finding underneath: the anchor rung has an unpriced error floor

`flat+AWGN` is **0/420** at every SNR from 0 dB up — rung 8 on a flat channel with Gaussian
noise is simply clean. Under fading it is not, and no amount of SNR clears it: the floor sits at
7% on `good` and 16–29% from 0.5 Hz up, flat across 0 → 16 dB.

**The shipped FER surface does not price rung 8 at all.** `expected_fer` returns `None` for
`turbo-bpsk-803bps` on both `good` and `moderate`, at every SNR — consistent with
`RateController.observe`'s own note that the floor and BPSK rungs are unpriceable. So this floor
is not a disagreement with the surface; it is a measurement where the surface is silent, on the
**rung every session opens on** (`arq.phy.session_rungs` puts the coherent anchor first).

At 0.1 Hz the mechanism is plain and the number is about right for it: a 1.2 s frame spans ~0.12
of a fade, so the channel is effectively static across the frame and the FER is the Rayleigh
*outage* probability — there is no time diversity within a frame to average over. Faster fading
buys diversity but costs channel-estimate currency, and above 0.5 Hz the measured floor is
higher, so staleness is winning.

This is consistent with the repo's existing interleaver guidance — size the interleaver to span
≳ 4 coherence times (`scripts/run_interleaver_depth.py`) — and is the same physics seen from the
frame-error end.

## What must not be concluded

- **No default, profile, ladder entry or surface has been changed.** This is a finding.
- The `0.1 Hz`, `0.5 Hz` and `1.0 Hz` rows are **synthetic** Watterson, from the repo's own
  validated generator, and are labelled so in the harness output and the JSON. They exist
  because every *measured* process in the corpus is 0.716–2.05 Hz: the passive campaign only
  stored captures with enough independent fades to be worth keeping, and those are the fast
  ones. A synthetic row may never be quoted as measured fading.
- **One rung** (8, the BPSK anchor), one noise source, 40–60 trials per cell. A 7% floor is
  resolved to about ±2% at 200 frames, so the non-monotonicity between the 0.5 Hz and 1.0 Hz
  rows (0.290 vs 0.235) is within scatter and is not a trend.
- **Additive only in delay**: single-tap fading, no delay spread, so the `lean` framing geometry
  is flattered here exactly as it was in `measured_surface_2026-09-19.md`. The delay axis is the
  active leg's job.
- The interaction test is *underpowered* to rule out a small effect: the confidence intervals
  admit interactions up to about ±0.04. "Not significant" here means "no evidence of
  compounding at this sample size", not "proved additive".
