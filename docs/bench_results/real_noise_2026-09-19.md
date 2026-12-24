# Decoding through real HF noise instead of AWGN

**Evidence class:** `sim`, against **real captured noise**. The noise is real; the
modem, the channel geometry and the link are simulated. Nothing was transmitted, and the
channel here is **additive only** — no fading, no delay spread. This isolates one variable.

**The assumption under test.** Every SNR figure in this repo — the −20 dB floor, the FER
surface, the rate-control criterion, the whole ladder — is measured against additive *white
Gaussian* noise. Real HF noise is neither. Nothing here had ever decoded a frame through the
real thing, and the passive sounding campaign left 1.6 GB of GPS-disciplined IQ from real HF
receivers sitting unused as a noise sample.

## Headline: it is an error floor, not a waterfall shift

The waterfall barely moves — **+0.05 to +0.28 dB** at 50% FER. What real noise does instead is
leave a **residual error floor above the waterfall**, at operating points where AWGN is already
clean.

Rung 8 (turbo BPSK r1/2, 803 bps), Tokyo sample, over the whole region where the AWGN arm is
essentially error-free:

| SNR@4k | real noise | AWGN |
|---|---|---|
| −3.0 dB | 11/60 | 1/60 |
| −2.5 dB | 7/60 | 2/60 |
| −2.0 dB | 7/60 | 2/60 |
| −1.0 dB | 2/60 | 0/60 |
| 0.0 dB | 5/60 | 0/60 |
| +2.0 dB | 1/60 | 0/60 |
| +4.0 dB | 3/60 | 0/60 |
| +6.0 dB | **0/60** | 0/60 |
| **pooled** | **36/480 = 7.5%** | **5/480 = 1.0%** |

One-sided Fisher exact **p = 2.4 × 10⁻⁷**. The first sweep point at which real noise delivers a
clean run is **+6.0 dB against −3.0 dB for AWGN — nine dB of extra margin** for error-free
operation, even though the 50% point moved by a quarter of a dB.

**Rung 0 (16-QAM r3/4, 5554 bps) does the same thing**, so it is not a property of the deep
rung: AWGN reaches FER ≤ 0.02 at 9.0 dB and stays there, while real noise still fails 20/60 at
9.0 dB (p < 10⁻⁴), 16/60 at 9.5, and 5/60 at 10.0 (p = 0.029).

**What this means operationally.** A link will see retransmissions at SNRs where the shipped FER
surface predicts none. Fractor has the mechanism for that — `RateController.observe`, the OLLA
outer loop, exists to correct the seed against observed delivery — but its known behaviour is to
rest at zero once a rung's FER curve flattens, and here the curve flattens to ~5% rather than to
zero. Whether the loop then gives away rate it did not need to is **a hypothesis, not a
measurement**; it is the obvious next experiment and nothing here tested it.

### The waterfall, for completeness

| noise source | kurtosis | 50% FER, real | 50% FER, AWGN | shift |
|---|---|---|---|---|
| Tokyo (10 MHz) | **3.22** | −3.45 dB | −3.73 dB | +0.28 dB |
| Fairbanks (10 MHz) | 2.40 | −3.68 dB | −3.73 dB | +0.05 dB |

Kurtosis is `E[|z|⁴]/E[|z|²]²`, which is **exactly 2.0** for circular complex Gaussian noise.
Both captures exceed it; Tokyo substantially, and Tokyo carries the larger penalty on both
rungs. **Two sources is not a dose-response curve** — the ordering is consistent with
impulsiveness driving the effect, and does not establish it.

## What the noise is, and what it is not

| source | kurtosis | spectral flatness | peak/median |
|---|---|---|---|
| Tokyo | 3.22 | 0.538 | **2.9 dB** |
| Fairbanks | 2.40 | 0.546 | **7.2 dB** |
| Philippines | 2.39 | 0.525 | 9.2 dB |

**Peak/median is the control that decides what this result means.** A strong co-channel carrier
stands tens of dB clear, and decoding through one is a *QRM* measurement — a question this repo
answers separately (`whiten_qrm`, `modem.otalink` prewhitening, `RESULTS.md` §QRM) and not the
one asked here. At 2.9–9.2 dB there is no coherent interferer in any sample. This is natural HF
noise: impulsive, structured, incoherent.

## Method, and the control that makes it a measurement

`scripts/run_real_noise_bench.py`. Each point runs **twice on the same frames with the same
seeds** — once through captured noise, once through AWGN passed through the **same
band-limiting filter** and scaled to the **same in-band power**. The only difference between
the arms is the noise's statistics.

- The noise sample is taken **+3000 Hz from the time station's carrier**, because the carrier
  and its skirts dominate ±1500 Hz (measured peak/median 33 dB there against 16 dB at the
  offset) and sampling them would make the "noise" a coherent tone.
- Levels follow the repo's published SNR@4k convention: a band-limited sample of total power
  `Pn` in `B` Hz has `N0 = Pn/B`, so `Pn = P_sig · (B/4000) / 10^(snr/10)`.
- **Band-matching the control is not a detail.** Comparing band-limited real noise against
  full-band white noise would confound the noise's *statistics* — the question — with its
  *bandwidth*, and the bandwidth effect is far larger.
- The AWGN arm's own threshold lands between −4 and −2 dB, consistent with the repo's
  documented ≈ −4 to −5 dB floor for rung 8. That agreement is what validates the harness.

## Two defects found while building this, both in the harness

1. **A bare `except Exception` around the decode scored a `TypeError` as FER 1.000** — in
   *both* arms, so the run printed a clean `+0.000` difference that read as a null result.
   `RungLink.receive_burst` takes no `noise_var` and never raises on a bad reception by
   contract, so any exception there is a wiring error. Now pinned by a test that parses the
   AST rather than grepping the source — the first version of that test matched its own
   explanatory comment.
2. **Spectral flatness was reported as 0.000** for every sample: measured over the whole FFT
   of a band-limited signal, most bins are exactly zero and the geometric mean collapses. That
   is a property of the filter, not the noise. Now measured inside the occupied band.

## Limits

- **Two rungs** (8, turbo BPSK r1/2; 0, 16-QAM r3/4), two noise sources, one band (10 MHz), one
  time of day, 60 trials per point. The floor appears on both rungs, so it is not a property of
  the deep rung — but two rungs at one band on one day is not a survey.
- **The floor's depth is measured coarsely.** 60 trials resolves a 5% floor to about ±3%, and
  the sweeps stop at +6 dB (rung 8) and +10 dB (rung 0). Whether it clears entirely at high SNR
  or persists lower down is unresolved: rung 8 hit 0/60 at +6 dB, which bounds it under ~5% but
  does not show it is zero.
- **Additive only.** No fading and no delay spread, deliberately, so the noise is the only
  variable. Fading over measured paths is `measured_vs_gaussian_2026-09-19.md`; the two
  together is the active leg's job.
- The receivers are public KiwiSDRs with unknown antennas and unknown front-end behaviour, so
  the *absolute* noise level means nothing here. Only the paired comparison does.
- It is a finding, not a licence. No profile, default, ladder entry or surface has changed.
