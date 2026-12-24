# Passive carrier sounding — first real ionospheric measurement

**Date:** 2026-09-18. **Evidence class:** `real-HF`, and read the scope line before quoting it.

**Scope — what this is and is not.** This measures **the channel**, over a real ionospheric
path, with GPS-disciplined receiving equipment. It is not a Fractor link result: nothing was
transmitted, nothing was decoded, and no rung was exercised. The project's `real-HF` rows for
*the modem* remain empty; that is the active leg's job
(`docs/reference/prd_channel_sounding.md` §3).

Path lengths here are transmitter-to-receiver great-circle distances, computed from the
transmitter sites in `scripts/run_carrier_doppler.STATIONS`. An earlier draft of this file
quoted 1900 km for the BPM path from a guess rather than a calculation; it is 2733 km.

Harness: `scripts/run_carrier_doppler.py` (PRD §5.1). Receiver: `jp1odj.proxy.kiwisdr.com`,
36 km from PM95tq, `gps_good=10`, AGC off at fixed gain 60, noise blanker off. Captures in
`results/carrier_doppler/`.

## The measurement

**BPM, 10.000 MHz, Pucheng China → Tokyo, 2733 km, 180.4 s from 2026-09-18 01:27 UTC**
(10:27 local, daytime path).

| | measured |
|---|---|
| Carrier above noise floor | **44.1 dB** |
| Carrier offset from nominal | **+0.023 Hz** |
| Doppler shift | **+0.048 Hz** |
| Doppler spread (2σ, Watterson convention) | **0.156 Hz** |
| Coherence time (|R| → 0.5) | **2.41 s** |
| Rician K | **−3.3 dB** (0.47 linear) |
| Envelope coefficient of variation | **0.497** (Rayleigh: 0.523) |

Four independent consistency checks pass, which is what makes this believable rather than
merely plausible:

1. **The chain is calibrated by the result itself.** An atomic-referenced transmitter and a
   GPS-disciplined receiver agree to 23 mHz. A wrong dial, a wrong mixing convention or an
   undisciplined clock could not produce that.
2. **Shift and peak agree** (+0.048 Hz vs +0.023 Hz), from two different methods — a lag-domain
   phase fit and a spectral peak.
3. **Coherence time matches the spread** through the closed form, as it must.
4. **The envelope is Rayleigh to 5%** — cv 0.497 against the theoretical 0.523. This is the
   AGC check (PRD §8.1): a gain control flattens the envelope and drives cv toward zero while
   leaving every other number looking ordinary. It did not.

## What it says about the shipped profiles

One point, one path, one hour — a hypothesis, not a result (CLAUDE.md: sweep, don't sample).
With that stated:

- **Doppler spread 0.156 Hz** puts this daytime 2733 km path between `good` (0.1 Hz) and
  `moderate` (0.5 Hz), nearer `good`. The profiles are not obviously wrong here.
- **Doppler shift +0.048 Hz** is small but non-zero and measurable, on a path where
  `channel_sim` would model exactly 0.000. Far too small to trouble the tracker. The open
  question is what a *two-hop* path does (PRD §5, the 1108–2068 km legs), which one carrier on
  one path cannot answer.
- **K = −3.3 dB sits at the estimator's own Rayleigh floor** (`modem.carrier_channel.rician_k`
  documents K < 0.5 as Rayleigh), so this path shows no detectable dominant ray. Consistent
  with the measured cv.

## The null result, and why it is in this document

**RWM, 9.996 MHz, Taldom (Moscow) → Tokyo, 7424 km, 90.4 s, 01:23 UTC: no carrier.** The band was flat,
the spectral peak stood 10.9 dB over the median, and the path was simply not open.

Before the presence gate existed, the pipeline reported that capture as **Doppler shift
8.718 Hz, spread 10.298 Hz, coherence time 0.036 s** — confident, ordinary-looking, and
entirely noise. Nothing in the output marked it as empty.

That is the failure mode this campaign is built to avoid, met on the first capture. Three
guards now exist because of it, each calibrated against these two captures:

- `carrier_presence_db` with a 20 dB gate (empty channel measured 10.9 dB; live carrier 44.1 dB).
- `MIN_SNAPSHOTS = 1000`, after a reader defect delivered 512 samples of a 1 084 928-sample
  capture and the estimators answered anyway.
- The Rayleigh-cv AGC warning above.

## Defects found and fixed

| Defect | Symptom | Where |
|---|---|---|
| `carrier_gain` returned the sample *rate* where it promised `dt_s` | every estimate scaled by 720 000× | `modem/carrier_channel.py` |
| `read_iq_wav` kept only the last `data` chunk | kiwirecorder writes one `kiwi`+`data` pair **per 512-sample block** (2119 pairs in 90 s); reader returned 512 samples and reported them as the whole record | `scripts/run_carrier_doppler.py` |
| `rician_k` returned `None` for ordinary Rayleigh paths | γ = 2 is the family's edge and sampling noise straddles it | `modem/carrier_channel.py` |
| No carrier-presence test | numbers from an empty channel, see above | added `carrier_presence_db` |

## Method notes for the next session

- **10.000 MHz is shared** with WWV and WWVH. At 2733 km in daylight BPM should dominate, but
  this measurement cannot prove it does — the result may be a superposition. RWM's 4.996 /
  9.996 / 14.996 MHz sit clear of the crowd and are the cleaner choice when the path is open.
  `scripts/run_carrier_doppler.py --list` flags which frequencies are shared.
- **`jp1odj` is an ordinary urban site** (directory noise figure 23/21 dB). A quieter receiver
  — `kiwi.web-sdr.net` (30/27) or `jj8ntm` (35/34) — would raise the presence margin on weak
  paths, at the cost of adding the receiver's own path to the measurement.
- GNSS stamps came back populated on 2118 of 2119 blocks, the first zero (it precedes the
  session's first GPS solution). Check this before aligning captures across receivers.
- The next thing worth doing is the **repeat**: the same path every hour across a day. That
  attacks the nonstationarity row, which no single capture can touch, and needs no transmitter.
