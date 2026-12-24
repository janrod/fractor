# Coherent rungs on dispersive channels: delay spread is the wall, not Doppler (2026-10-09)

Dated record; not edited after the fact. **Correction (same night):** Result 3 calls 12 taps
"the station default since 2026-09-13"; that gate was reversed on 2026-09-27 and the station runs
the ladder's 6 taps, so Result 3 measures the `--taps 12` opt-in (`ladder_floors_2026-10-09.md`). Evidence class `passband-sim`: the station chain of
`scripts/run_surface_through_chain.py` (RungLink transmit, Watterson on the analytic passband at
48 kHz, +8 Hz dial, own acquisition in a 3x window, the shipped receiver), 64 blocks per cell,
seeded per (SNR, block, rung). Script `scripts/run_coherent_dispersion_sweep.py`; cells in
`results/doppler_sweep_2026-10-09/` (git-ignored).

## Question, and the falsifier written before the run

The sky flights of the same morning ([`sky_tests_2026-10-09.md`](sky_tests_2026-10-09.md)) had
rung 4 at 0/576 from 08:30 while the received power held, and measured 1.4-2.1 ms rms delay
spread with 1.9-4.6 Hz differential Doppler. The owner's question: if multipath Doppler is always
there, does it destroy coherent decoding whatever the SNR? A rung whose frame error rate stays
above 0.10 at +30 dB@4k on a channel has a floor there that no power removes; one that clears at
+10 does not. Control: `ccir_moderate` must reproduce the chain surface (rung 4 FER <= 0.10 from
~+6, rung 8 from +2, rung 22 from -2), or the harness is not trusted.

## Result 1: the control reproduces; Doppler spread to 5 Hz costs nothing

FER (failed / 64), shipped 6-tap equalizer:

| channel | rung 4 @+5 / +10 / +30 | rung 8 @+5 / +10 / +30 | rung 22 @+5 / +10 / +30 |
|---|---|---|---|
| ccir_moderate (1 ms, 0.5 Hz) | 0.11 / 0.00 / 0.00 | 0.00 / 0.00 / 0.00 | 0.02 / 0.00 / 0.02 |
| 2 ms, spread 1 Hz | 0.12 / 0.00 / 0.00 | 0.00 / 0.00 / 0.02 | 0.00 / 0.00 / 0.00 |
| 2 ms, spread 2 Hz | 0.06 / 0.00 / 0.02 | 0.00 / 0.00 / 0.02 | 0.00 / 0.00 / 0.00 |
| 2 ms, spread 3 Hz | 0.03 / 0.00 / 0.00 | 0.00 / 0.00 / 0.00 | 0.00 / 0.00 / 0.00 |
| 2 ms, spread 5 Hz | 0.09 / 0.00 / 0.00 | 0.00 / 0.00 / 0.00 | 0.00 / 0.00 / 0.02 |
| measured, Kobe-like (4.2 ms, +1.9 Hz) | 0.59 / 0.31 / **0.22** | 0.27 / 0.05 / 0.09 | 0.03 / 0.03 / 0.00 |
| measured, ecoh-like (2.8 ms, +4.6 Hz) | 0.55 / 0.28 / **0.20** | 0.12 / 0.08 / 0.05 | 0.02 / 0.00 / 0.00 |

## Result 2: split, it is the path separation

FER at +10 / +30 dB@4k, two equal taps, 0.5 Hz spread:

| channel | rung 4 | rung 8 | rung 22 |
|---|---|---|---|
| 1 or 2 ms apart, tap 1 shifted +4.6 Hz | 0.03 / 0.00 | 0.00 / 0.02 | 0.00 / 0.00 |
| 2 ms apart, shifted +1.9 Hz | 0.03 / 0.00 | 0.00 / 0.02 | 0.00 / 0.00 |
| 2.8 ms apart, no shift | **0.22 / 0.17** | 0.08 / 0.02 | 0.02 / 0.00 |
| 4.2 ms apart, no shift | **0.25 / 0.17** | **0.25 / 0.11** | 0.06 / 0.00 |
| 6 ms apart, no shift | **0.31 / 0.23** | **0.22 / 0.14** | 0.00 / 0.00 |

Differential Doppler up to 4.6 Hz and Gaussian spread up to 5 Hz are harmless at these SNRs. A
path separation of 2.8 ms or more puts an error floor under rung 4 (and from 4.2 ms under rung 8)
that +30 dB does not remove. Rung 22 (rung 8's waveform, NR r1/4) stays at <= 0.06 on every
channel here, including 6 ms.

## Result 3: the station's 12-tap equalizer is not the cure

Same split channels with `RungLink(rung, n_taps=12)` (the station default since 2026-09-13):
rung 4 at 4.2 ms 0.25 -> 0.11 (+10) and 0.17 -> 0.08 (+30), at 2.8 ms 0.22 -> 0.14; nothing at
6 ms (0.31 -> 0.31); and worse on the 2 ms / +4.6 Hz channel (0.03 -> 0.12, 0.00 -> 0.14). Rung 8
mixed within noise. At 64 blocks a difference under ~0.1 is near the noise; no default follows.

## What it means

* The answer to the owner's question is **no, for Doppler** (in sim, to 5 Hz) and **yes, for
  delay spread** on the faster coherent rungs: past ~2.8 ms between paths, rung 4 (and rung 8
  from ~4 ms) has a floor more power does not fix. Rung 22 does not, at least to 6 ms.
* The ladder gates rungs 0-4 on **Doppler** (<= 0.15 Hz) and nothing on delay spread; this sweep
  says the gate is on the wrong quantity. Hypothesis, not tested here: the sky's 0/576 was the
  delay floor plus the ~0 dB@4k the Kiwis delivered (the measured channels at +5 dB already give
  rung 4 FER 0.55-0.59).
* Untested on air: rung 22 was not flown after 08:30. This sweep predicts it decodes in that
  window at the SNR the control showed.
* Limits: two-tap models only; the measured spreads came from one extractor estimate per path
  (`sky_tests_2026-10-09.md` caveat); 64 blocks per cell.
