# First Fractor frame received over an ionospheric path

**2026-09-21, 04:34Z.** Evidence class `real-HF` — the first in this repo.

## The measurement

Station JA1CALL (PM95tq, IC-7300, HF20X vertical) transmitted five blocks on
14.118 MHz, PKTUSB, **80 W**, rungs 0/2/4/6/8 at three frames each. Five public
KiwiSDRs recorded 70 s continuously.

`daegu` (HL5NTR, Daegu, Republic of Korea, **~1100 km**) contains the rung-2
burst — `turbo-good-16qam-3703bps`.

| template | correlation | peak lag |
|---|---|---|
| **the payload actually transmitted** | **0.126** | 26.14 s |
| 10 decoys: same rung, same length, never sent | 0.038–0.047 | 26.14 s |

Decoy mean 0.043, sd 0.003 — the true payload is **30.7 sd above it, rank 1 of
11**. The peak lands at recording time 26.14 s against a manifest key-on of
**26.09 s**, a 50 ms agreement with a time the correlator was never given.
Residual CFO −20.8 Hz (1.5 ppm, consistent in sign with the −10 Hz TCXO offset
measured independently by the pulse test the same hour).

**Why the decoys also peak at 26.14 s, and why that strengthens the result.**
Any same-rung template finds its best match where the real transmission sits,
because the waveform's *structure* is shared. Only the correct bits add the
payload-specific match on top. A generic-structure artefact would lift all
eleven equally; it lifted exactly one, threefold.

## What this does NOT establish

`MIN_CORRELATION` is 0.25 and this is 0.126, so the block is still reported
`no_signal` and **no channel parameter was extracted** — no delay spread, no
per-tap Doppler, no decode. Presence of our bits is established; the PRD §7.3
measurement is not. Nothing here says a link would close.

The other four receivers (loganlake_bc, halfmoonbay, chelan_wa, fairbanks,
7600–8000 km) show 0.011–0.032 across all rungs: nothing.

## Getting to an extractable correlation

Needed: roughly 2× the correlation, so ~6 dB. Available levers, cheapest first —
a closer in-footprint receiver (daegu at 1100 km beat the west coast by ~4×
correlation), 100 W (+1 dB over 80), more frame repeats per block (coherent gain
across repeats), and picking the hour by MUF rather than by when the operator is
free.

## Provenance

Session `results/active_sounding/20260921T043418Z`. Same run, same manifest.
The dial was commanded and verified by readback before PTT; the band-plan check
ran against the readback (`radio.band_plan`, 14 MHz 狭帯域の全電波型式).
