# Does the reported SNR depend on which rung carried the frame? (C3)

**Evidence class:** `sim`. Harness `scripts/run_estimator_bias.py`, test
`scripts/tests/test_estimator_bias.py`. Master-plan row C3, the per-rung calibration check.

## Falsifier (written 2026-09-23, before the sweep ran)

> If, at every true SNR@4k where two rungs are both measured, every rung's **median
> (reported − true)** is within **±1 dB** of every other rung's — on both AWGN and
> `ccir_moderate`, over frames that decode — then a mode-dependent estimator bias is **not**
> a component of OLLA's resting offset, and C3's second hypothesis is closed negative.
> If any pair of rungs the controller moves between differs by more than 1 dB at a shared
> point, with the *faster* rung reading lower, the Mercury gear-shift mechanism is present
> and is quantified here.

## Answer

The falsifier fires, but not where the hypothesis pointed.

- **The −6.6 dB OLLA offset contains no estimator bias, by construction.** That figure came from
  `scripts/run_olla_error_floor.py`, which feeds the **true** SNR to `select`/`observe`; no
  estimator is in that loop. The coherent family it was measured on is also unbiased here:
  rungs 0–8 read within **0.3 dB of the realised SNR** at every point, on both channels.
  (C2 separately found that offset to be a stale-geometry artefact that now rests at zero.)
- **The split-baud in-burst estimator saturates on a delay-spread channel.** On
  `ccir_moderate` its report stops following the true SNR at a per-rung ceiling of
  **+6.7 dB@4k (rung 20)** to **+16.7 (rung 19)**. On AWGN it tracks to within 0.5 dB up to
  +14 dB.
- **Inside the split-baud family the faster rung reads lower.** This is the Mercury direction.
  On `ccir_moderate` rung 20 (198 bps) reads **1.1–1.3 dB below rung 21** (99 bps) at −2 and
  +3 dB@4k, and **3–5 dB below rungs 19/21** at +6…+10 dB. That pair crosses the 1 dB bar.
- **Between families it runs the other way.** The coherent rung the controller climbs into,
  rung 8, reads correctly. Rung 20 reads 2–5 dB low beneath it. The climb out of the crawl
  family is therefore delayed, not oscillating.

## Where the number comes from

**Reported value.** The link layer reports `arq.link.AdaptiveLink._window_snr`, which becomes
`snr_q` on the wire and is what `RateController.select`/`observe` consume:

| rung family | receiver | estimator | when used |
|---|---|---|---|
| coherent 0–8 | `RungLink._receive_coherent` → `OTALink._snr_estimates` | **gap method** (`modem.snr.estimate_snr4k_db`): N0 from the lead silence, measured in the waveform's own band; signal = burst power − σ² | every window with a ≥ 151 ms gap (else NaN). Decode-independent |
| split-baud 16–21 | `RungLink._receive_floor` → `SplitBaudLink.receive` | **in-burst** (`modem.snr.fsk_inburst_snr4k`): re-encode the decoded frame's tones and project each payload symbol onto the span of all M tones. The occupied pair holds S+N; the other 2M−2 dimensions are taken as noise only | only for a CRC-valid frame; otherwise the gap estimate (`SplitBaudLink._estimate_snr`) |

**Harness.** Each frame is transmitted by the shipped `RungLink`, with 1.0 s of noise-only air
before it and 0.5 s after. It passes a channel with an 8 Hz SSB dial offset and is decoded by
`RungLink.receive_burst` (own acquisition, no genie).

- Noise is transmit-power referenced, `snr4k_noise_var(tx_power(x), snr, fs, band="real")`,
  the convention of `make_profile`/`make_hf_channel`.
- `ccir_moderate` is 1 ms / 0.5 Hz two-path, built noiseless with the noise added afterwards.
  That lets each frame's **realised** SNR (label + fade gain over the keyed span) be recorded.
  "Reported − realised" is the estimator's own error with the fade removed.
- Seeds depend on (channel, SNR, frame) only, so rungs share channel realisations at each point.
- 24 frames/point. Grid: −23…+30 dB, from 3 dB below each rung's floor.
- 15 rungs, 2 channels, 7200 frames. About 1.5 h of single-core CPU, pinned BLAS, two
  single-process runs.

**Known-good input first.** On AWGN far above each floor, rung 8 at +20 and rung 16 at +6 dB
decode 8/8. They read −0.24 and −0.07 dB (`--validate`, pinned in the test).

## Result

Median (reported − true) over decoded frames, dB. `*` marks points where under half the frames
decode. On AWGN the realised SNR equals the label, so these values are also the estimator's error.

**AWGN**

| rung | −11 | −5 | −2 | 0 | +3 | +6 | +10 | +14 | +22 | +30 |
|---|---|---|---|---|---|---|---|---|---|---|
| 0–7 (range) | | | | −0.0…+0.1 | −0.0…+0.1 | −0.1…−0.0 | −0.1…−0.0 | −0.1…−0.0 | −0.1…−0.0 | −0.1…−0.0 |
| 8 | | | −0.3 | −0.2 | −0.2 | −0.3 | −0.3 | −0.3 | −0.3 | −0.3 |
| 16 | −0.2 | −0.2 | −0.3 | −0.1 | −0.1 | −0.3 | −0.2 | −0.3 | −0.7 | **−2.5** |
| 17 | −0.2 | −0.1 | −0.2 | −0.1 | −0.2 | −0.2 | −0.2 | −0.4 | −1.1 | **−4.5** |
| 18 | −0.2 | −0.1 | −0.2 | −0.2 | −0.2 | −0.2 | −0.3 | −0.3 | −0.7 | **−3.0** |
| 19 | −0.1 | −0.0 | −0.0 | −0.1 | −0.0 | −0.1 | −0.1 | −0.1 | −0.1 | −0.3 |
| 20 | | −0.3 | −0.3 | −0.3 | −0.3 | −0.3 | −0.3 | −0.3 | −0.5 | −1.6 |
| 21 | | −0.4 | −0.4 | −0.4 | −0.4 | −0.4 | −0.4 | −0.4 | −0.4 | −0.7 |

Up to +10 dB every rung sits within **0.47 dB** of every other rung. Rung 8's constant −0.25 dB
is a label convention, not the estimator. `tx_power` averages only the non-zero samples, and
6.7 % of rung 8's keyed span is near-zero, so its label is ~0.28 dB above the span's power.
Above +22 dB the binary crawl rungs start to compress, reaching −2.5…−4.5 dB at +30.

**`ccir_moderate`** — reported − true (decoded frames) / reported − realised (fade removed)

| rung | −5 | −2 | 0 | +3 | +6 | +10 | +14 | +22 | +30 |
|---|---|---|---|---|---|---|---|---|---|
| 0–8 reported−realised | | −0.2 | −0.3…+0.1 | −0.3…+0.0 | −0.2…−0.0 | −0.3…−0.0 | −0.2…−0.0 | −0.3…−0.0 | −0.3…−0.0 |
| 8 | | +0.4* / −0.2 | +0.2 / −0.3 | −0.5 / −0.3 | −1.6 / −0.2 | +0.2 / −0.3 | −0.7 / −0.2 | +0.3 / −0.3 | −1.5 / −0.3 |
| 16 | +0.4 / +0.2 | −0.9 / −0.1 | −1.3 / −1.1 | −1.1 / −0.9 | −2.2 / −1.7 | −3.1 / −3.1 | −5.9 / −5.3 | −12.2 / −11.8 | −20.4 / −20.1 |
| 17 | −0.3 / −0.4 | −0.9 / −0.7 | −0.8 / −0.6 | −1.1 / −1.0 | −2.2 / −1.6 | −3.9 / −3.5 | −5.8 / −5.7 | −12.4 / −12.4 | −20.4 / −20.1 |
| 18 | −0.2 / −0.1 | −0.4 / −0.0 | −0.6 / −0.2 | −0.2 / −0.2 | −0.7 / −0.6 | −0.8 / −1.0 | −1.9 / −2.0 | −6.3 / −6.3 | −13.9 / −13.8 |
| 19 | −0.1 / +0.1 | +0.1 / +0.0 | −0.3 / −0.1 | −0.3 / −0.1 | −0.6 / −0.5 | −1.0 / −0.9 | −2.0 / −1.7 | −6.5 / −6.7 | −13.3 / −13.3 |
| 20 | −0.2 / −0.6 | −1.1 / −1.1 | −1.6 / −0.9 | **−2.0 / −1.8** | **−3.1 / −3.3** | **−5.1 / −5.6** | −8.8 / −8.3 | −16.1 / −15.9 | −23.3 / −23.5 |
| 21 | −0.9 / −0.5 | −0.0 / −0.3 | −0.9 / −1.0 | −0.7 / −0.6 | −1.5 / −1.2 | −2.0 / −2.0 | −3.2 / −3.4 | −9.0 / −8.9 | −16.2 / −16.0 |

On a coherent rung, reported − true swings ±2 dB from point to point with an IQR of 2–6 dB.
That spread is the fade itself: reported − realised stays at ≤ 0.3 dB. A 24-frame median of a
Rayleigh-faded power is not stable to 1 dB, and a decoded-only median also selects the
kinder fades. Read literally, the falsifier fires on coherent pairs too (up to 1.9 dB at
+14 dB). The fade-removed column shows those pairs agree to 0.29 dB, so that part is
sampling, not estimator bias.

**Reporting ceiling on `ccir_moderate`** (highest median report over the grid):

| rung | 16 | 17 | 18 | 19 | 20 | 21 | 0–8 |
|---|---|---|---|---|---|---|---|
| payload baud / M | 50 / 2 | 50 / 2 ×3 | 25 / 2 ×3 | 34.2 / 32 | 200 / 8 | 100 / 8 | — |
| ceiling, dB@4k | +10.7 | +9.6 | +16.3 | +16.7 | **+6.7** | +13.8 | +27.7…+29.1 (unsaturated) |

**Mechanism: delay spread, not Doppler. Measured on 6 frames per point, so treat it as a
pointer rather than a result.** On a static equal-gain two-path channel
(`make_hf_channel(echo_ms, echo_gain=1)`, no fading) at +25 dB@4k, rung 20 reads
−0.8 / −15.3 / −22.2 dB at 0 / 0.5 / 1.0 ms of echo, and rung 16 reads −1.1 / −6.0 / −20.8.
The estimator assumes the 2M−2 unoccupied dimensions hold noise only. A delayed path puts
the previous symbol's tone into the current window, and that energy is counted as noise.
The ceiling therefore falls as the symbol shortens: 200 Bd gives +6.7 and 25–34 Bd gives
+16…+17. Whether ISI or tone-leakage geometry dominates is untested. The binary 50 Bd rungs
sit ~3 dB below a simple T_sym/τ scaling; their non-orthogonal 120 Hz spacing is a plausible
reason, also untested.

## What it means for rate control

1. **The −6.6 dB resting offset.** Estimator bias is not a component of it. The measurement fed
   true SNR, and the coherent estimator is unbiased (≤ 0.3 dB) where that offset lived: rung 0
   at +30 dB. C3's second hypothesis is closed negative for that number.
2. **Climbing out of the crawl family is delayed by 2–5 dB on a 1 ms path.** The controller
   compares the reported SNR with `snr_floor_db + margin_db` (1 dB) plus `up_hysteresis_db`
   (1 dB), and the goodput ranking is priced on the same number. On rung 20 at a true +3 dB it
   hears +1.0, and at +6 it hears +2.9. Rung 8 (needs ≥ +1) becomes eligible ~2 dB late. Rung 4
   (needs ≥ +4 before hysteresis) becomes eligible at a true ~+8…+10 instead of +4. Once on a
   coherent rung the gap estimator reads correctly and the climb continues. So rung 8 loses
   about 2 dB of range and, on this path, rung 20 holds ground a coherent rung would take.
   This costs rate, not stability.
3. **Rungs 21 and 20 are the one pair with the Mercury sign.** At a true −2…+3 dB, rung 21's
   report can clear rung 20's floor + margin (−1 dB) while rung 20's own report falls
   0.7–1.3 dB lower and back below it. That is the setup for 21→20→21 gear-shifting across
   roughly 1 dB of true SNR. The up-hysteresis (1 dB) is about the size of the bias, and the
   per-frame IQR on this channel is 1.1–1.6 dB. **Hypothesis, not measured:** whether the
   closed loop actually oscillates needs a closed-loop run. T6, the seeded virtual-clock
   protocol simulator, would settle it.
4. **OLLA sees this as a rung-dependent surface mispredict.** The offset is one scalar across
   rungs. A bias on rung 20 that the loop learns is carried onto rung 8, which reads correctly.
   In live operation that is how estimator bias *could* feed a resting offset. It has not been
   measured in a closed loop.

## Recommendation (owner gate, nothing changed)

No estimator, OLLA parameter or rate-control code was touched. Options, cheapest first:

- **Per-rung calibration offsets** (Mercury's fix): a table of reported-vs-realised by rung and
  channel. This harness emits one. It is fragile, though: the bias depends on the path's delay
  spread, which the receiver does not know. On AWGN no correction is needed; on 1 ms it is
  2–20 dB.
- **Estimate N0 from the gap for the crawl rungs above a threshold.** Measured on the same
  frames, the crawl rungs' own gap estimate reads **within 0.9 dB of realised at every point
  from −5 to +30 dB** on `ccir_moderate` (median; clean 1 s lead). That is where the in-burst
  one reads 2–23 dB low. The in-burst
  method was adopted for deep SNR, where a previous burst's tail biases the gap
  (`ws2_on_air_2026-09-14.md`). A crossover rule would keep each estimator where it is right.
- **Model the ISI in the in-burst estimator.** Leave a guard at the start of each symbol
  window, or subtract the previous symbol's projection. This is receiver-only, so no wire
  change.

## Limits

- `sim` only; two channels; one delay spread (1 ms). The ceiling will move with τ, and a real
  path's τ is unknown per session.
- One frame per key-down. A coherent multi-frame burst uses the same gap estimate over a longer
  span, which is unlikely to change the coherent result.
- The CRC-valid gate is emulated by a bit-exact comparison. On a failed crawl frame the report
  falls back to the gap estimate.
- The harness's lead gap is clean: 1 s of noise and no previous burst's tail. The gap
  estimate's known on-air weakness, a tail that is too weak to detect, is not exercised.
- 24 frames/point. Coherent medians of reported − true are fade-sampling-limited to about
  ±2 dB; the fade-removed column is the precise one.
