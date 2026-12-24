# The coarse-acquisition energy gate: validated across the ladder, and the fix is not the one proposed

**Evidence class:** `passband-sim` for every sweep here; the real-capture leg (V6) is `real-HF`.
**Date:** 2026-09-27. **Harnesses:** `scripts/run_acq_gate_validation.py` (legs `eps`, `silence`,
`f0`, `qrn`, `ladder`), `scripts/redecode_coherent_captures.py` (V6),
`scripts/run_surface_through_chain.py` (the regenerated chain column). **Data:**
`results/acq_gate_validation*.jsonl`, `results/redecode_coherent_captures_gate.json`,
`results/surface_through_chain.jsonl` (gitignored). **Tests:** `modem/tests/test_acquisition.py`,
`scripts/tests/test_acq_gate_validation.py`.
**Superseded 2026-09-28 (`acq_gate_validation_2026-09-28.md`): the same falsifiers re-run at
ε = 0.05 all hold, the three lost blocks are diagnosed (the keying-edge cell at 2.0–3.4% of
peak energy, just over the 0.02 bar), and the peak-relative gate at 0.05 is the shipped
default. This document is the record of the 0.02 candidate and of why it did not land.**

**Outcome at 0.02: the gate fix did NOT land.** Two of the pre-written falsifiers fired — three
blocks lost in ~23 000 paired ladder blocks, all short frames at ≥ +18 dB@4k, all the same
residual — so, per the owner's condition, the alignment default landed alone and the chain
column was regenerated on that receiver. The candidate stayed in the code as a selectable rule
(`modem.acquisition.energy_gate_bar(gate="peak")`, `OTALinkConfig.acq_gate`,
`RungLink(acq_gate="peak")`, default `"legacy"` until 2026-09-28) with its residual diagnosed
below, so the next gate was a one-line default and a re-run of this harness.

## The gate, and what the owner approved

`chain_surface_aligned_2026-09-27.md` part B found that rung 8's chain FER *rises* with SNR on
`ccir_moderate` because `estimate_cfo_timing`'s energy gate flips to its max-relative branch
(`0.5·max(R)`) on any mostly-quiet window from ~+12 dB@4k up, and a fade dip then zeros the
preamble: 20–40% of frames grossly mis-acquired from +12 dB, none on AWGN. Its counterfactual —
`bar = k·median(R)`, k ≈ 4–8 — took rung 8 from 0.35–0.56 to ~0 at +12/+20/+26 with AWGN clean,
*measured on rung 8 only, two channels, three SNRs, 48 frames, one listen-window shape*. The owner
approved it **conditionally**: validate on every coherent rung, `poor`/flutter, impulsive noise
and a real capture, falsifiers first; if any fires, land the alignment alone.

## The proposed fix does not survive its first two checks, and the reason is the window

Before any sweep, two facts about a median-relative bar, both reproducible in seconds:

* **A tightly cut window has its median at the signal level.** `estimate_cfo_timing`'s own
  unit test (`test_estimate_cfo_accurate`: guard 200 samples, then a 2256-sample burst) fails
  at once under `4·median(R)` — the median *is* the burst, `k ≥ 1` zeros the whole trace, and
  the argmax lands at sample 0. The deployable produces exactly that shape:
  `decode_sounding_session.block_audio` cuts airtime + 1 s, so a 20 s coherent burst is 95% of
  its window. The chain harness's 3× window, where the counterfactual was measured, is the one
  shape a median-relative bar is safe in.
* **At the low end a floor-level preamble is only `1 + SNR` times the floor.** In the matched
  filter's ~2.6 kHz, rung 8's own 0 dB@4k floor is 2.5× the noise energy per cell; `k = 4`
  gates the anchor exactly where every session opens. The counterfactual never went below
  +12 dB.

So the replacement is **peak-relative**: `bar = ENERGY_GATE_FLOOR_FRAC · max(R)`. Below
~+13 dB@4k the bar is under the noise floor and inert, which makes the low end of every rung
untouched by construction; above it a preamble only has to be within 1/ε of its own frame's
energy peak. The thing the legacy gate existed for — the self-correlation peak at the burst's
keying edge — is what fixes ε.

### What the edge cell is, measured

Cells whose second Schmidl-Cox block holds only the last symbols of the burst (or its RRC tail)
read a metric *above* the preamble plateau's ≈1, because the first block carries energy the
second does not: at rung 0 with a −80 dB floor the cell with 1.0% of the peak energy inside
reads 1.19, and in digital silence the last-sample cells read ~10⁶. Under the legacy
`0.5·median` bar this is the 22/48 mis-acquisitions on AWGN at +26 dB the chain doc measured;
under the legacy max branch it is hidden by brute force. A peak-relative bar has to sit above
the energy at which that cell's metric drops below the plateau. Probed on the chain harness's
own frames (rung 8 and rung 0, AWGN +20…+60 dB, digital silence, −80 dB dither): the edge
cell's `R/max(R)` runs 0.3–1.2%, and `ε ≥ 0.01` puts the argmax on the plateau in every probe
at rung 8 while rung 0 still loses at 0.01 in near-silent windows.

### Picking ε (leg `eps`, 48 blocks/cell, rungs 0/4/8; leg `silence`, 48 blocks/cell)

Gate-only (G) and gate + fallback alignment (C) at four fractions, against the legacy receiver
L, each cell's blocks shared across arms. Cells are FER; brackets are gross mis-acquisitions
(> 20 symbols from the plateau):

| rung | chan | SNR | L | G 0.005 | G 0.01 | **G 0.02** | G 0.05 | C 0.005 | C 0.01 | **C 0.02** | C 0.05 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | awgn | +26 | 0.000 (0) | 0.062 (3) | 0.042 (2) | 0.000 (0) | 0.000 (0) | 0.062 (3) | 0.042 (2) | 0.000 (0) | 0.000 (0) |
| 0 | awgn | +32 | 0.000 (0) | 0.104 (5) | 0.021 (1) | 0.000 (0) | 0.000 (0) | 0.104 (5) | 0.021 (1) | 0.000 (0) | 0.000 (0) |
| 0 | awgn | +40 | 0.000 (0) | 0.208 (10) | 0.000 (0) | 0.000 (0) | 0.000 (0) | 0.208 (10) | 0.000 (0) | 0.000 (0) | 0.000 (0) |
| 0 | good | +26 | 0.458 (0) | 0.521 (7) | 0.479 (4) | 0.458 (0) | 0.458 (0) | 0.167 (7) | 0.104 (4) | 0.021 (0) | 0.021 (0) |
| 0 | moderate | +26 | 0.542 (1) | 0.604 (5) | 0.583 (3) | 0.542 (1) | 0.521 (0) | 0.104 (5) | 0.062 (3) | 0.021 (1) | 0.000 (0) |
| 0 | poor | +26 | 0.396 (2) | 0.479 (8) | 0.417 (4) | 0.396 (1) | 0.375 (0) | 0.188 (8) | 0.104 (4) | 0.042 (1) | 0.021 (0) |
| 4 | awgn | +32 | 0.000 (0) | 0.021 (1) | 0.021 (1) | 0.000 (0) | 0.000 (0) | 0.021 (1) | 0.021 (1) | 0.000 (0) | 0.000 (0) |
| 4 | moderate | +26 | 0.312 (6) | 0.312 (6) | 0.312 (5) | 0.229 (0) | 0.229 (0) | 0.125 (6) | 0.104 (5) | 0.000 (0) | 0.000 (0) |
| 4 | poor | +26 | 0.312 (8) | 0.292 (6) | 0.229 (2) | 0.188 (0) | 0.188 (0) | 0.125 (6) | 0.042 (2) | 0.000 (0) | 0.000 (0) |
| 8 | moderate | +12 | 0.354 (11) | 0.188 (0) | 0.188 (0) | 0.188 (0) | 0.188 (0) | 0.042 (0) | 0.042 (0) | 0.042 (0) | 0.042 (0) |
| 8 | moderate | +20 | 0.479 (14) | 0.208 (0) | 0.208 (0) | 0.208 (0) | 0.208 (0) | 0.000 (0) | 0.000 (0) | 0.000 (0) | 0.000 (0) |
| 8 | moderate | +26 | 0.562 (22) | 0.208 (0) | 0.208 (0) | 0.208 (0) | 0.208 (0) | 0.000 (0) | 0.000 (0) | 0.000 (0) | 0.000 (0) |
| 8 | poor | +26 | 0.542 (17) | 0.396 (7) | 0.333 (1) | 0.333 (0) | 0.333 (0) | 0.146 (7) | 0.021 (1) | 0.000 (0) | 0.000 (0) |

(The full 24-cell table, with the +12/+20 rows of rungs 0/4 and the AWGN rows of rungs 4/8
where every arm reads the same, is in `results/acq_gate_validation_epsleg.log`.) Pooled over
all 24 cells against L: G at 0.005 / 0.01 / 0.02 / 0.05 wins/loses **60/40, 63/13, 65/1, 66/0**;
C **227/40, 238/13, 247/1, 248/0**.

Near-silent windows (a burst at a random offset in a window whose floor is 40/60/80 dB below
the signal, or digital zero), decodes of 48 and coarse frame-start on the ls-symbol plateau:

| rung | floor | L | G 0.01 | **G 0.02** | G 0.03 | G 0.05 |
|---|---|---|---|---|---|---|
| 0 | −40 dB | 48/48 | 46/48 | 48/48 | 48/48 | 48/48 |
| 0 | −60 dB | 48/48 | 44/48 | 48/48 | 48/48 | 48/48 |
| 0 | −80 dB | 48/48 | 44/48 | 48/48 | 48/48 | 48/48 |
| 0 | silence | 48/48 | 45/48 | 48/48 | 48/48 | 48/48 |
| 4 | −80 dB | 48/48 | 47/48 | 48/48 | 48/48 | 48/48 |
| 4, 8 | all other floors | 48/48 | 48/48 | 48/48 | 48/48 | 48/48 |

**ε = 0.02 (−17 dB).** 0.005 and 0.01 lose edge cells at +26…+40 dB on AWGN and in near-silent
windows (rung 0's short burst is the worst case); 0.02 and 0.05 lose none anywhere; between the
two, the smaller keeps more of a faded preamble — the cost side the chain doc bounded at
0.07·max costing 0/48 and 0.14·max costing 3/48 preambles at +20 dB — and 0.05's one extra
block in 24 cells (rung 0 `moderate` +26, 1/48) is one discordant pair. Below ~+13 dB@4k the
0.02 bar is under the noise floor, so nothing at the low end of any rung can change.

## Falsifiers, written before the validation ran

Any one firing means the gate fix does not land and the alignment default lands alone.

* **V0 reproduction.** L at 256 blocks reproduces the published chain column
  (`FER_SURFACE_CHAIN`, now `FER_SURFACE_CHAIN_LEGACY`) to the emitter's 4-decimal rounding on
  every F0 cell; F at 256 blocks reproduces `FER_SURFACE_CHAIN_ALIGNED`.
* **V1 fading, no loss.** Rungs 0–8 × {good, moderate, poor, flutter} × the validation grid
  (−2…+26 in 4 dB steps, 64 blocks/cell): G never loses to L in any cell at exact McNemar
  p < 0.05, and pooled per (rung, channel) its losses ≤ its wins; the same for C against F.
* **V2 AWGN untouched.** G vs L on AWGN: zero blocks lost at any SNR ≥ +8 dB on every rung, no
  cell lost at p < 0.05 below it; the same for C against F.
* **V3 the gain is there.** C on rung 8 `moderate` reads FER ≤ 0.10 at every grid SNR from +10
  up, and on every rung C's pooled +18…+26 `moderate` FER ≤ F's.
* **V4 impulsive noise.** QRN crashes (5 ms, 3/s, +30 dB over the floor; +40 dB at rung 8) on
  {awgn, moderate}: no cell where G loses to L at p < 0.05, pooled losses ≤ wins; the static-
  crash unit tests pass with the new bar.
* **V5 near-silent windows.** Rungs 0/4/8, floors −40/−60/−80 dB and digital silence: G's
  coarse start is on the plateau wherever L's is, and decodes wherever L decodes.
* **V6 real captures.** Zero frames lost by G against L and by C against F over every coherent
  block in the sounding corpus (the 2026-09-27 sky sessions and the 2026-09-23 ones included).

## Results

### V0 — reproduction (256 blocks)

| rung | channel | SNR | L | published legacy | F | published aligned |
|---|---|---|---|---|---|---|
| 0 | moderate | +20 | 0.4727 | 0.4727 | 0.0625 | 0.0625 |
| 2 | awgn | +2 | 1.0000 | 1.0 | 1.0000 | 1.0 |
| 4 | awgn | +4 | 0.0000 | 0.0 | 0.0000 | (no row) |
| 4 | moderate | +12 | 0.2539 | 0.2539 | 0.0664 | 0.0664 |
| 8 | good | +20 | 0.1016 | 0.1016 | 0.0781 | (no row) |
| 8 | moderate | +8 | 0.2188 | 0.2188 | 0.0039 | 0.0039 |
| 8 | moderate | +20 | 0.4883 | 0.4883 | 0.3438 | 0.3438 |
| 8 | moderate | +26 | 0.4648 | 0.4648 | 0.3555 | 0.3555 |

**Holds**: every cell to the digit, on this tree, with the legacy switch.

### V5 — near-silent windows

The table above: L, G and C decode 48/48 with the coarse start on the plateau on all twelve
(rung, floor) cells. **Holds.**

### V1 / V2 / V3 — the ladder (leg `ladder`, rungs 0–8 × five channels × 8 SNRs, 64 blocks/cell)

Arms on shared audio: L (legacy receiver), G (peak gate alone), F (fallback alignment on the
legacy gate — the receiver that shipped), C (peak gate + fallback alignment — the candidate).
FER pooled over +18…+26 dB, and paired win/lose over the whole −2…+26 grid with exact McNemar:

| rung | chan | L | G | F | C | G vs L w/l (p) | C vs F w/l (p) |
|---|---|---|---|---|---|---|---|
| 0 | moderate | 0.469 | 0.458 | 0.073 | 0.047 | 2/0 (0.5) | 5/0 (0.062) |
| 1 | moderate | 0.422 | 0.380 | 0.089 | 0.042 | 8/0 (0.0078) | 10/1 (0.012) |
| 2 | moderate | 0.370 | 0.349 | 0.031 | 0.005 | 5/1 (0.22) | 6/1 (0.12) |
| 3 | moderate | 0.286 | 0.229 | 0.078 | 0.005 | 12/1 (0.0034) | 16/1 (0.00027) |
| 4 | moderate | 0.365 | 0.224 | 0.161 | 0.000 | 32/1 (7.9e−9) | 36/0 (2.9e−11) |
| 5 | moderate | 0.359 | 0.333 | 0.073 | 0.010 | 9/1 (0.021) | 16/1 (0.00027) |
| 6 | moderate | 0.385 | 0.271 | 0.135 | 0.000 | 24/0 (1.2e−7) | 28/0 (7.5e−9) |
| 7 | moderate | 0.432 | 0.214 | 0.250 | 0.000 | 44/0 (1.1e−13) | 53/0 (2.2e−16) |
| 8 | moderate | 0.495 | 0.208 | 0.370 | 0.000 | 65/0 (5.4e−20) | 83/0 (2.1e−25) |
| 0 | good | 0.500 | 0.505 | 0.078 | 0.083 | **0/1** (1) | **0/1** (1) |
| 1 | good | 0.432 | 0.432 | 0.068 | 0.073 | 0/0 (1) | **0/1** (1) |
| 2 | good | 0.312 | 0.312 | 0.016 | 0.016 | 0/0 | 0/0 |
| 3 | good | 0.193 | 0.193 | 0.000 | 0.000 | 0/0 | 0/0 |
| 4 | good | 0.099 | 0.099 | 0.000 | 0.000 | 0/0 | 0/0 |
| 5 | good | 0.401 | 0.401 | 0.016 | 0.016 | 0/0 | 0/0 |
| 6 | good | 0.172 | 0.161 | 0.021 | 0.005 | 2/0 (0.5) | 3/0 (0.25) |
| 7 | good | 0.078 | 0.068 | 0.016 | 0.000 | 2/0 (0.5) | 3/0 (0.25) |
| 8 | good | 0.062 | 0.016 | 0.047 | 0.000 | 10/0 (0.002) | 10/0 (0.002) |
| 0 | poor | 0.490 | 0.443 | 0.130 | 0.052 | 13/1 (0.0018) | 19/1 (4e−5) |
| 1 | poor | 0.417 | 0.370 | 0.094 | 0.031 | 12/0 (0.00049) | 16/1 (0.00027) |
| 2 | poor | 0.406 | 0.349 | 0.099 | 0.031 | 15/1 (0.00052) | 18/1 (7.6e−5) |
| 3 | poor | 0.448 | 0.307 | 0.177 | 0.010 | 30/0 (1.9e−9) | 36/0 (2.9e−11) |
| 4 | poor | 0.490 | 0.297 | 0.266 | 0.021 | 43/1 (5.1e−12) | 56/1 (8e−16) |
| 5 | poor | 0.490 | 0.323 | 0.203 | 0.010 | 35/0 (5.8e−11) | 41/0 (9.1e−13) |
| 6 | poor | 0.505 | 0.312 | 0.255 | 0.016 | 38/0 (7.3e−12) | 52/0 (4.4e−16) |
| 7 | poor | 0.510 | 0.286 | 0.302 | 0.010 | 51/0 (8.9e−16) | 67/0 (1.4e−20) |
| 8 | poor | 0.594 | 0.286 | 0.396 | 0.005 | 80/0 (1.7e−24) | 97/0 (1.3e−29) |
| 0–2 | flutter | 0.97–1.00 | 0.97–1.00 | 0.93–1.00 | 0.92–1.00 | 0/0, 1/0, 0/0 | 0/0, 1/1, 3/1 |
| 3 | flutter | 0.911 | 0.901 | 0.792 | 0.745 | 7/5 (0.77) | 16/6 (0.052) |
| 4 | flutter | 0.766 | 0.719 | 0.464 | 0.359 | 13/2 (0.0074) | 35/5 (1.4e−6) |
| 5 | flutter | 0.839 | 0.797 | 0.609 | 0.536 | 12/2 (0.013) | 24/7 (0.0033) |
| 6 | flutter | 0.745 | 0.698 | 0.406 | 0.312 | 14/1 (0.00098) | 31/3 (7.7e−7) |
| 7 | flutter | 0.714 | 0.568 | 0.328 | 0.104 | 36/0 (2.9e−11) | 57/2 (6.1e−15) |
| 8 | flutter | 0.625 | 0.422 | 0.385 | 0.062 | 52/3 (1.5e−12) | 84/4 (1.6e−20) |
| 0–8 | awgn | 0.000 | 0.000 (rung 1: 0.005) | 0.000 | 0.000 (rung 1: 0.005) | 0/0 except rung 1 **0/1** | same |

Pooled over the whole leg: G vs L **667 won / 22 lost** (p = 1.4e−166), C vs F **922 / 40**
(p = 6e−219). The anchor's full `moderate` row, −2…+26 in 4 dB steps: L 0.625 0.453 0.328
0.188 0.328 0.484 0.484 0.516 · F 0.422 0.125 0.016 0.016 0.172 0.312 0.391 0.406 · **C 0.422
0.125 0.016 0.000 0.000 0.000 0.000 0.000** — the rise with SNR the chain doc named is gone,
and rung 4 reads the same shape (F 0.016/0.062/0.250/0.125/0.109 from +10 up, C 0.000
throughout). First validation-grid SNR at FER ≤ 0.10 on `moderate`, F / C: rung 0 +22/+18,
1 +18/+18, 2 +14/+14, 3 +10/+10, 4 +6/+6, 5 +14/+14, 6 +10/+10, 7 +6/+6, 8 +6/+6; on `poor`
F / C: 0 +26/+18, 1 +26/+18, 2 +22/+14, 5 never/+18, the rest equal; on `flutter` only rung 8
reaches it (F and C at +2) and rung 7 with C (+18).

**V3 holds** (rung 8 `moderate` C ≤ 0.10 at every point from +10; C ≤ F pooled on every rung).

**V1 and V2 fire — on three blocks.** Every block the candidate lost, in the whole leg
(G vs L and C vs F together), with the coarse-then-fine frame start each arm recovered:

| arm pair | rung | chan | SNR | block | reference start | candidate start |
|---|---|---|---|---|---|---|
| G vs L, C vs F | 0 | good | +18 | 38 | 0.0 sym | **+609.1 sym** |
| G vs L, C vs F | 1 | awgn | +22 | 35 | 0.0 sym | **+512.3 sym** |
| C vs F | 1 | good | +22 | 35 | +1.0 sym | **+512.0 sym** |

Three blocks, two of them the same block seen by both pairs; all rung 0/1 (the 0.44 s frames);
all at ≥ +18 dB; all mis-acquired hundreds of symbols into the payload. That is the end-of-burst
cell again: at 0.02 the bar clears it on 48/48 near-silent windows and 48/48 blocks at +26…+40
on AWGN for rungs 0/4/8, and still loses 1 of 64 at rung 1 `awgn` +22 and 1 of 64 at rung 0
`good` +18, where the plateau's metric sits at S/(S+N) ≈ 0.993 and a cell holding the last
symbols of a *short* frame with just over 2% of the peak energy inside reads above it. Pooled
per (rung, channel) that is 0/1 on rung 0 `good` and rung 1 `good`, and one AWGN block lost at
≥ +8 dB — exactly what V1 and V2 were written to catch, at p = 1 in every cell. The rule the
owner set was "any falsifier fires, do not land", and a falsifier loosened after it fires is
not a falsifier, so the candidate does not land.

**What would have cleared it, measured on the eps leg and not on the ladder:** ε = 0.05 lost
nothing on any eps-leg or silence-leg cell (48 blocks each) and cost one block in 24 cells
against 0.02; the next gate should run this leg at 0.05 — or bound the metric by construction
(normalise by both blocks' energies, `|P|²/(R₁R₂) ≤ 1`, which removes the > 1 edge reading
rather than gating it) and re-run. Either is a re-run of `run_acq_gate_validation.py`, not a
new design.

### V4 — impulsive noise (leg `qrn`, 64 blocks/cell)

Static crashes of 5 ms at 3 per second, each +30 dB over the noise floor (and +40 dB at rung 8),
composed on the faded, dialled frame before the AWGN, on `awgn` and `moderate`. Gate alone (G)
against the legacy receiver (L), paired win/lose with exact McNemar; every cell not listed reads
identically in both arms (0/0):

| rung | chan | SNR | crash | L | G | w/l | p |
|---|---|---|---|---|---|---|---|
| 4 | moderate | +20 | +30 | 0.344 | 0.297 | 3/0 | 0.25 |
| 4 | moderate | +26 | +30 | 0.344 | 0.266 | 5/0 | 0.062 |
| 8 | awgn | +6 | +40 | 0.969 | 0.906 | 4/0 | 0.12 |
| 8 | awgn | +12 | +40 | 0.719 | 0.656 | 7/3 | 0.34 |
| 8 | awgn | +20 | +40 | 0.203 | 0.219 | 1/2 | 1 |
| 8 | moderate | +6 | +30 | 0.547 | 0.562 | 0/1 | 1 |
| 8 | moderate | +6 | +40 | 0.969 | 0.922 | 4/1 | 0.38 |
| 8 | moderate | +12 | +30 | 0.375 | 0.344 | 3/1 | 0.62 |
| 8 | moderate | +12 | +40 | 0.812 | 0.781 | 3/1 | 0.62 |
| 8 | moderate | +20 | +30 | 0.406 | 0.266 | 9/0 | 0.0039 |
| 8 | moderate | +20 | +40 | 0.516 | 0.484 | 4/2 | 0.69 |
| 8 | moderate | +26 | +30 | 0.531 | 0.203 | 21/0 | 9.5e−7 |
| 8 | moderate | +26 | +40 | 0.438 | 0.281 | 12/2 | 0.013 |

Pooled per (rung, channel), G vs L: rung 0 0/0 on both channels; rung 4 `moderate` 8/0; rung 8
`awgn` 12/5, `moderate` 56/8. Shipped (C) against the legacy-gate fallback arm (F): rung 4
`moderate` 6/0 (p = 0.031) at +20 and 7/0 (p = 0.016) at +26, rung 8 `awgn` +40 dB crashes 5/0,
7/3 and 1/2 at +6/+12/+20, and 0/0 on every rung-0 cell. **Holds**: no cell where the new gate
loses at p < 0.05, no (rung, channel) with more losses than wins. Under +30 dB crashes the two
bars are identical on rung 0 and on every AWGN cell of rungs 4 and 8 (the crash never lifts
`max(R)` enough for 2% of it to reach the floor), and the rung-8 fading cells show the same
gate rescue as without crashes. Under +40 dB crashes, the case the legacy median branch was
written for, the two trade single blocks (1/2, 7/3) with no direction — the legacy rule was
already on its max branch there, so neither bar spares a floor-level preamble from a crash
17 dB above the frame. The `test_acquisition.py` static-crash cases pass with the new bar.

### V6 — the real captures (`real-HF`; `redecode_coherent_captures.py`, every coherent block in the corpus)

87 (session, receiver) captures with coherent-rung blocks, 291 attempted blocks, 1437 frame
slots, 1000 of which the legacy arm demodulated — the 2026-09-23 sessions and the three
2026-09-27 sky sessions (`022520Z_taiwan_up`, `023235Z_87_x8`, `024318Z_87_x8_b`) included. Ten
arms on the identical audio slice: `shipped` (the legacy receiver, causal fit), `gate` (peak
gate alone), `fallback` = `current` (the receiver that shipped tonight), `peak` (the
candidate), and the same four at the station's T/2 spacing. Reproduction gate: the legacy arm
reproduces each block's `decodes.json` on **290/291**; the one miss (`084053Z philippines` rung
7, recorded [0, 4, 6, 7], legacy today [0, 4, 6, 7, 8, 11]) is the same direction on every arm
and is the scorer generation that wrote that file at 20:36, not the receiver — today's scorer on
the same block reads 9/16 with the shipped receiver, exactly what `current` reads here.

| arm | frames bit-exact (of 1437) | blocks ≥ 1 | vs `shipped` w/l, p | vs own-span shipped |
|---|---|---|---|---|
| shipped (sym, 6, causal, legacy gate) | 42 | 9 | — | — |
| gate (peak gate alone) | 73 | 12 | **31/0, 9.3e−10** | — |
| fallback = current (the receiver that shipped) | 61 | 12 | 19/0, 3.8e−6 | — |
| peak (gate + fallback: the candidate) | **96** | 15 | 54/0 | **35/0 vs current, 5.8e−11** |
| t2 (T/2, legacy) | 62 | 12 | 20/0 | — |
| t2_gate | 99 | 15 | 57/0 | **37/0 vs t2, 1.5e−11** |
| t2_fallback = t2_current (the station's receiver) | 66 | 13 | 24/0 | 4/0 vs t2 |
| t2_peak | **105** | 16 | 63/0 | **39/0 vs t2_current, 3.6e−12** |

**V6 holds, and it is the strongest result in this document**: over 1437 real frame slots the
peak gate loses **zero** frames to the legacy gate at either span, with or without the
alignment, and wins 31–39 — more than the alignment itself won on the same corpus (19/24).
Per block, every block with a decode in any arm (W = manifest watts):

| session | receiver | rung | frames | shipped | gate | current | peak | t2 | t2_gate | t2_current | t2_peak |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 20260923T073346Z | philippines | 4 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
| 20260923T073346Z | philippines | 8 | 3 | 0 | 0 | 2 | 2 | 2 | 2 | 2 | 2 |
| 20260923T074315Z | philippines | 7 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| 20260923T074315Z | philippines | 8 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| 20260923T080847Z | philippines | 7 | 8 | 0 | 0 | 2 | 2 | 4 | 4 | 4 | 4 |
| 20260923T080847Z | taiwan | 7 | 8 | 8 | 8 | 8 | 8 | 8 | 8 | 8 | 8 |
| 20260923T083413Z | philippines | 7 | 16 | 12 | 12 | 12 | 12 | 13 | 13 | 13 | 13 |
| 20260923T084053Z | philippines | 7 | 16 | 6 | 6 | 9 | 9 | 11 | 11 | 11 | 11 |
| 20260923T084053Z | philippines | 8 | 16 | 0 | **3** | 0 | **7** | 0 | **9** | 0 | **11** |
| 20260923T084053Z | taiwan | 7 | 16 | 0 | **14** | 0 | **14** | 0 | **14** | 0 | **14** |
| 20260923T084053Z | taiwan2 | 7 | 16 | 0 | **14** | 0 | **14** | 0 | **14** | 0 | **14** |
| 20260923T084435Z | philippines | 7 | 16 | 0 | 0 | 1 | 1 | 1 | 1 | 1 | 1 |
| 20260927T022520Z | taiwan | 8 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 | 4 |
| 20260927T023235Z | taiwan | 8 | 8 | 1 | 1 | 7 | 7 | 4 | 4 | 6 | 6 |
| 20260927T024318Z_b | philippines | 8 | 8 | 2 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| 20260927T024318Z_b | taiwan | 8 | 8 | 1 | 1 | 6 | 6 | 5 | 5 | 6 | 6 |

The mechanism is the one part B of the chain doc named, on a real path: `084053Z` rung 7 at
`taiwan` and `taiwan2` (two independent receivers, +6.6 dB@4k in-burst, 16-frame bursts) went
**0/16 → 14/16** on the gate alone — the legacy bar had zeroed the preamble and the whole burst
was lost; with the preamble kept, 14 of 16 frames decode with no alignment needed. `084053Z`
`philippines` rung 8, 0/16 on every legacy-gate arm, reads 3/7/9/11 across the four
candidate arms. Where the legacy gate acquired, the candidate is bit-identical.

**So V6 is the case FOR the candidate, and it does not override the rule.** The corpus has
no short-frame block at ≥ +18 dB@4k (rungs 0–3 decoded nowhere on air), which is exactly where
the three ladder losses live, so the real captures cannot see the residual that fired V1/V2.
The gate stays as the owner set it; the next gate has this table.

## The regenerated chain column (`arq/fer_surface_chain.py`, `passband-sim`, 256 blocks/cell)

The receiver that shipped is the fallback alignment on the legacy gate, i.e. exactly the
chain doc's arm F, so its `moderate` rows and the three complete AWGN rows are that document's
(re-run L reproduced every one of them to the digit, V0); the rows it never ran — `good` for
rungs 1–8 and AWGN for rungs 4–8 — were run tonight on the shipped receiver, paired with the
legacy column already on file. `FER_SURFACE_CHAIN` is now the shipped receiver;
`FER_SURFACE_CHAIN_LEGACY` keeps the pre-gate column beside it, cell for cell identical to the
one published 2026-09-26. First grid SNR at FER ≤ 0.10, legacy → shipped, and the pooled
+18…+26 dB FER on the two fading channels:

| rung | moderate: first ≤ 0.10 | good | awgn | moderate pooled +18…+26, legacy → shipped | good pooled |
|---|---|---|---|---|---|
| 0 `16qam-r34` | never → **+20** | never → **+22** | +8 | 0.471 → 0.081 | 0.482 → 0.085 |
| 1 `16qam-r35` | never → **+16** | never → **+18** | +8 | 0.446 → 0.045 | 0.415 → 0.052 |
| 2 `16qam` | never → **+14** | never → **+14** | +4 | 0.359 → 0.037 | 0.320 → 0.016 |
| 3 `8psk` | never → **+10** | never → **+10** | +2 | 0.325 → 0.066 | 0.186 → 0.002 |
| 4 `qpsk` | never → **+6** | +12 → **+6** | 0 | 0.329 → 0.163 | 0.090 → 0.002 |
| 5 `safe-16qam` | never → **+14** | never → **+14** | +4 | 0.404 → 0.094 | 0.339 → 0.007 |
| 6 `safe-8psk` | never → **+10** | never → **+12** | +2 | 0.355 → 0.140 | 0.177 → 0.005 |
| 7 `safe-qpsk` | never → **+6** | +12 → **+6** | 0 | 0.386 → 0.227 | 0.074 → 0.012 |
| 8 `bpsk` (anchor) | never → **+4** | +4 → +4 | −2 | 0.458 → 0.342 | 0.084 → 0.069 |

Paired over the whole grid the shipped receiver loses **0 blocks** to the legacy one on any of
the 27 rows (wins 146–867 per fading row, p ≤ 2e−44; on AWGN the two are block-identical
above the knee and the fallback recovers 5/0 near rung 4's). Every coherent rung now reaches
FER ≤ 0.10 through the station chain on both fading channels, where none did on `moderate`
before; `docs/reference/ladder_scorecard.md` is regenerated on this column and the RRL basis
now reads "chain FER≤0.10 with the 2026-09-27 receiver (fallback alignment); never with the
pre-gate one" on all nine.

What the column still carries, unchanged by tonight: the anchor and the QPSK rungs keep the
rise with SNR on `moderate` (rung 8 F 0.00 at +8 → 0.34–0.36 at +20…+26; rung 7 0.02 → 0.25;
rung 4 0.02 → 0.18), which is the gate defect of the chain doc's part B and which the
candidate removes (ladder leg: C 0.000 at every point from +10 on both). That is the price of
the falsifier rule tonight, and it is what the next gate buys.

**What this implies for `arq/fer_surface.py` (the shipped selector surface — NOT replaced, a
separate owner gate).** The selector still prices every coherent rung on the genie-timed
baseband rows, which read 0.00–0.02 at +18…+26 dB where the shipped receiver through the chain
reads 0.04–0.34. With the alignment on, the two now disagree by 0.04–0.09 on rungs 0/1/2/3/5
(where before it was 0.33–0.47) and by 0.14–0.34 on the anchor and the QPSK rungs. So the
argument for repricing on the chain column has narrowed on the short frames and is unchanged
on rungs 4/7/8, and the anchor — the rung every session opens on, priced on a cliff because
it has no `fer_key` — is where the column and the surface still differ most. Replacing the
surface with `FER_SURFACE_CHAIN` (or pricing the anchor alone on its chain row, which
`protosim`'s `chain` source already does) is the WS-C decision this column was regenerated
for; nothing here takes it.
