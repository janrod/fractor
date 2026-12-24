# The split-baud estimator's ceiling is delay spread, and that reclassifies C3

**2026-09-25** · `sim` (synthetic, `modem.snr.fsk_inburst_snr4k` driven directly) · C3

## The measurement

C3 records that the split-baud in-burst estimator "saturates on a 1 ms path", with a report
ceiling of +6.7 dB@4k at rung 20. This isolates the mechanism with a control: the same synthetic
8-FSK burst, known tones, one arm flat and one through two equal taps 1 ms apart (the CCIR shape),
swept over true SNR.

| true SNR@4k | flat | 1 ms, 2 taps |
|---|---|---|
| +0 | −0.03 | −2.09 |
| +4 | 3.82 | 0.02 |
| +8 | 8.24 | 1.32 |
| +12 | 12.07 | 2.13 |
| +16 | 16.05 | 2.37 |
| +20 | 20.02 | 2.51 |
| +30 | 29.96 | **2.55** |

**Flat tracks the truth to within 0.25 dB across 30 dB. The dispersive arm ceilings at +2.55 dB
and stops responding to SNR entirely above about +12.** The ceiling is delay spread, not a coding
error, a search artefact or a depth effect.

## Why it happens, and why the estimator is not wrong

`fsk_inburst_snr4k` builds an orthonormal basis over every tone's cos/sin pair, takes the occupied
pair as signal and the remaining `2M − 2` dimensions as noise — which is what makes it robust to a
receive filter's colouring, since `Nd` is measured at the tones rather than assumed.

An echo delayed by τ puts part of the previous symbol, and a phase-rotated copy of the current
one, into exactly those unoccupied dimensions. That energy is **signal-derived, so it scales with
the signal**: as true SNR rises the thermal part of `Nd` falls away and the ISI part does not, so
`S / 2Nd` converges on a signal-to-ISI ratio. The estimator reports signal-to-(noise + ISI) and
says so in its own derivation; nothing in it is miscomputed.

## What that changes about C3

C3 was carried — by me, earlier this session — as a **defect fix, ungated**, on the grounds that
"an estimator whose report ceiling is +6.7 dB when the truth is higher is broken". That
classification is wrong and is withdrawn.

Signal-to-(noise + ISI) is arguably the *right* quantity for choosing a split-baud rung, which has
no equalizer and really is limited by that ISI. The defect is narrower and lives one level up:
**the ladder spans two families with very different ISI tolerance and prices both off one
number.** A coherent rung carries a 6-tap equalizer spanning 3 ms at 2000 Bd and can undo the
very echo that ceilings the split-baud report, so penalising it by that report delays a climb the
channel would actually support — which is the 2–4 dB C3 records.

That is Mercury's finding in our own shape: their OFDM Es/No estimator was mode-dependent, fast
modes under-reported by 3–10 dB, and they fixed it with explicit per-mode offsets rather than by
changing the estimator. Ours spans coherent QAM *and* split-baud M-FSK, a far wider span than
their OFDM family.

**So C3 is a design gate, not a defect fix**, and it needs a calibration: either per-family
offsets measured across the spread axis, or an estimator that separates thermal noise from ISI
(feasible — a two-tap echo is structured — but real DSP work, and it would need the spread
estimate the receiver does not currently have).

## What this does not say

Synthetic and single-geometry: 8-FSK at 200 Bd, two equal taps, one spread. The +2.55 dB ceiling
is this geometry's, not a ladder-wide constant; C3's own +6.7 dB at rung 20 and +9.6…+16.7 dB at
rungs 16–19/21 are the per-rung figures. What generalises is the mechanism and the control — flat
does not saturate, dispersive does.
