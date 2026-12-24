# The coarse-acquisition energy gate, second validation: ε = 0.05 clears the falsifiers that 0.02 fired

**Evidence class:** `passband-sim` for every sweep here; the real-capture leg (V6) is `real-HF`.
**Date:** 2026-09-28. **Harnesses:** `scripts/run_acq_gate_validation.py` (legs `ladder`, `qrn`,
`silence`, `f0`, with `--eps` / `--gate` re-pointing the candidate arms),
`scripts/redecode_coherent_captures.py --eps 0.05` (V6), `scripts/run_surface_through_chain.py`
(the regenerated chain column). **Data:** `results/acq_gate_validation_eps05.jsonl`,
`results/acq_gate_validation_cs.jsonl`, `results/redecode_coherent_captures_gate_eps05.json`,
`results/surface_through_chain.jsonl` (gitignored). **Predecessor:**
`acq_gate_validation_2026-09-27.md`, whose falsifiers, grids and seeds this re-run keeps unchanged.

**Outcome: the gate fix LANDED at ε = 0.05.** The three blocks the 0.02 bar lost are the
keying-edge cell at 2.0 / 2.5 / 3.4% of the window's peak energy — just over the bar — and at
0.05 every falsifier V0–V6 holds on the unchanged grids and seeds: block-identical to the
legacy gate on `good` and AWGN, 665 won / 14 lost over the ladder (every loss on `flutter` or
one rung-4 `moderate` block, none significant), 0 of 1437 real frames lost. The default is
now `acq_gate="peak"` at `ENERGY_GATE_FLOOR_FRAC = 0.05` (`legacy` and `cs` stay selectable),
the chain column is regenerated on it (the anchor's `moderate` plateau 0.342 → 0.010 pooled
+18…+26; every coherent rung ≤ 0.044 there; 1979 blocks won / 4 lost against the receiver
that shipped yesterday), and the scorecard is on that column. The Cauchy–Schwarz metric was
built, measured on the twelve cells around the lost blocks, and not taken further: it trades
blocks on `good` fading where the 0.05 bar is exactly the legacy receiver.

## The gate and its condition

The owner's gate (2026-09-27, `docs/devlog.md` "Owner gates taken 2026-09-27") is conditional:
the energy-gate fix lands once validated across the ladder, and any falsifier firing blocks it.
Last night's candidate — `gate="peak"` at `ENERGY_GATE_FLOOR_FRAC = 0.02` — passed V0, V3, V4,
V5 and V6 (0 frames lost on 1437 real slots) and fired V1/V2 on three blocks of ~23 000. The
predecessor named two re-runs: ε = 0.05 (clean on every eps-leg and silence-leg cell it had
measured) and a Cauchy–Schwarz-bounded metric. Both were built; ε = 0.05 was run through the
whole set first, as the named first re-run, and the CS metric was run on the cells around the
three lost blocks.

## (1) The three lost blocks, reproduced seed for seed

`chain_audio(link, channel, snr, block)` rebuilds each block's audio from the campaign seed
`20260826 + 100003·round(10·snr) + block`; the four arms (L legacy, G peak gate alone, F
fallback alignment on the legacy gate = the shipped receiver, C gate + alignment) were decoded
on that audio and the coarse-then-fine frame start read back against the genie start:

| rung | chan | SNR | block | L | G ε 0.02 | F | C ε 0.02 | G ε 0.05 | C ε 0.05 |
|---|---|---|---|---|---|---|---|---|---|
| 0 | good | +18 | 38 | ok, +0.0 sym | **lost, +609.1** | ok, +0.0 | **lost, +609.1** | ok, +0.0 | ok, +0.0 |
| 1 | awgn | +22 | 35 | ok, +0.0 | **lost, +512.3** | ok, +0.0 | **lost, +512.3** | ok, +0.0 | ok, +0.0 |
| 1 | good | +22 | 35 | lost, +1.0 | **lost, +512.0** | ok, +1.0 (lead 1, fallback) | **lost, +512.0** | lost, +1.0 | ok, +1.0 (lead 1, fallback) |

All three reproduce exactly (the doc's +609.1 / +512.3 / +512.0). Reading the detector's own
traces (`|P|²/R₂²` with `R₂` the second block's sliding energy, at the audio rate: `ls = 384`
samples, `span = 5760`):

| block | winning cell at ε 0.02 | its `R₂/max(R)` | its `R₁/max(R)` | its metric | plateau's metric | CS metric `|P|²/(R₁R₂)` at that cell |
|---|---|---|---|---|---|---|
| rung 0 good +18 #38 | second block ends 226 sym past the burst end (≈14 sym of signal inside) | **0.0202** | 0.099 | **1.110** | 0.992 | 0.226 |
| rung 1 awgn +22 #35 | 224 sym past the end (≈16 sym inside) | **0.0249** | 0.102 | **1.058** | 0.991 | 0.259 |
| rung 1 good +22 #35 | 223 sym past the end (≈17 sym inside) | **0.0344** | 0.106 | **1.053** | 0.990 | 0.340 |

So it is the keying-edge cell the 2026-09-27 doc named, at 2.0 / 2.5 / 3.4% of the window's
peak energy — just over the 2% bar — with the first block still inside the payload (`R₁` five
times `R₂`) so the cross term over the ~15 overlapping symbols, divided by the small `R₂²`,
reads 1.05–1.11 against a plateau the noise holds at 0.99. Short frames are where it lives
because a 0.44 s frame has ~15 dB less energy in a full block than the noise-free plateau needs
to dominate a tail cell; on the anchor's 3179-symbol frame the same cell sits at < 0.5% of the
peak. The Cauchy–Schwarz normalisation reads 0.23–0.34 on the same cells, i.e. below the
plateau by construction, which is what made it the second candidate.

## The two candidates, as built

* **ε = 0.05** — `ENERGY_GATE_FLOOR_FRAC = 0.05` (−13 dB): the same peak-relative rule, gating a
  preamble more than 13 dB under its own frame's energy peak instead of 17. The cost side the
  chain doc bounded on the CCIR two-tap profiles was 0.07·max costing 0/48 preambles at
  +20 dB, so 0.05 sits inside the measured-free range. Below ~+10 dB@4k the bar is under the
  noise floor and inert.
* **`gate="cs"`** — the metric `|P|²/(R₁·R₂)` with `R₁` the FIRST block's sliding energy and
  no bar at all (`energy_gate_bar` returns 0). Cauchy–Schwarz bounds it at 1 everywhere; the
  edge cell reads `≤ E_overlap/R₁`, a small fraction of the plateau, and the plateau is the
  same `(S/(S+N))²`. Built in `modem.acquisition` (`ACQ_GATES = ("legacy", "peak", "cs")`)
  and selectable per link like the other two.

## Falsifiers — unchanged from 2026-09-27, re-run on the same grids and seeds

Written before the sweep, and any one firing means the candidate does not land:

* **V0 reproduction.** L at 256 blocks reproduces `FER_SURFACE_CHAIN_LEGACY` on every F0
  cell to 4 decimals; F reproduces `FER_SURFACE_CHAIN_ALIGNED`.
* **V1 fading, no loss.** Rungs 0–8 × {good, moderate, poor, flutter} × −2…+26 in 4 dB steps,
  64 blocks/cell: G never loses to L in any cell at exact McNemar p < 0.05, pooled per (rung,
  channel) losses ≤ wins; the same for C against F.
* **V2 AWGN untouched.** Zero blocks lost at any SNR ≥ +8 dB on every rung, no cell lost at
  p < 0.05 below it; G vs L and C vs F.
* **V3 the gain is there.** C on rung 8 `moderate` ≤ 0.10 at every grid SNR from +10 up, and
  on every rung C's pooled +18…+26 `moderate` FER ≤ F's.
* **V4 impulsive noise.** QRN crashes (5 ms, 3/s, +30 dB over the floor; +40 dB at rung 8) on
  {awgn, moderate}: no cell where G loses to L at p < 0.05, pooled losses ≤ wins.
* **V5 near-silent windows.** Rungs 0/8, floors −40/−60/−80 dB and digital silence: G's
  coarse start on the plateau wherever L's is, and decodes wherever L decodes.
* **V6 real captures.** Zero frames lost by G against L and by C against F over every coherent
  block in the sounding corpus.

The reference arms L and F do not depend on the candidate, so their 2026-09-27 records were
reused for the ladder, qrn and silence legs and the candidate arms G/C re-run on the same
seeds (`--arms G,C --eps 0.05`). That reuse was checked, not assumed: L and F were re-run on
the twelve fast-kill cells (rungs 0/1 × good/awgn × +18/+22/+26, 64 blocks each) and on the
eight F0 cells at 256 blocks, and every `ok` array and every frame-start error is identical to
the stored record (24/24 ladder cells and 16/16 F0 cells, `ok` and `err_sym` alike).

## Fast kill first: the twelve cells around the lost blocks

Rungs 0/1 × {good, awgn} × {+18, +22, +26}, 64 blocks each, the cells V1/V2 fired in:

| candidate | G vs L (won/lost over the 12 cells) | C vs F | verdict on these cells |
|---|---|---|---|
| ε = 0.05 | **0/0 in every cell** — block-identical to the legacy gate | **0/0 in every cell** | V1, V2 hold |
| `cs` | 2/2 (rung 0 good +26 1/0; rung 1 good +18 1/1, +22 0/1) | 1/3 (rung 0 good +18 0/1, +26 0/1; rung 1 good +22 1/0, +26 0/1) | **V1 fires** (pooled rung 1 `good` 1/2 for G, rung 0 `good` 0/2 for C); AWGN 0/0 |

So the CS metric is not a free replacement: with no bar and a plateau that is one fine-timing
pass wide, it trades single blocks either way on `good` fading where the peak rule at 0.05 is
exactly the legacy receiver. It is kept selectable and was not run further; ε = 0.05 went
through the whole set.

## Results for ε = 0.05

### V0 — reproduction (256 blocks, re-run on this tree)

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

**Holds**, every cell to the digit, and every `ok` array is identical to the 2026-09-27 record.

### V1 / V2 / V3 — the ladder (rungs 0–8 × five channels × 8 SNRs, 64 blocks/cell)

L legacy, G peak gate (ε 0.05) alone, F the shipped receiver (fallback alignment, legacy
gate), C the candidate (peak gate ε 0.05 + fallback alignment). FER pooled over +18…+26 dB,
paired win/lose over the whole −2…+26 grid with exact McNemar:

| rung | chan | L | G | F | C | G vs L w/l (p) | C vs F w/l (p) |
|---|---|---|---|---|---|---|---|
| 0 | moderate | 0.469 | 0.453 | 0.073 | 0.042 | 3/0 (0.25) | 6/0 (0.031) |
| 1 | moderate | 0.422 | 0.380 | 0.089 | 0.036 | 8/0 (0.0078) | 10/0 (0.002) |
| 2 | moderate | 0.370 | 0.344 | 0.031 | 0.000 | 5/0 (0.062) | 6/0 (0.031) |
| 3 | moderate | 0.286 | 0.229 | 0.078 | 0.005 | 11/0 (0.00098) | 15/0 (6.1e−5) |
| 4 | moderate | 0.365 | 0.224 | 0.161 | 0.000 | 32/1 (7.9e−9) | 36/0 (2.9e−11) |
| 5 | moderate | 0.359 | 0.328 | 0.073 | 0.005 | 9/0 (0.0039) | 16/0 (3.1e−5) |
| 6 | moderate | 0.385 | 0.271 | 0.135 | 0.000 | 24/0 (1.2e−7) | 28/0 (7.5e−9) |
| 7 | moderate | 0.432 | 0.214 | 0.250 | 0.005 | 44/0 (1.1e−13) | 52/0 (4.4e−16) |
| 8 | moderate | 0.495 | 0.208 | 0.370 | 0.000 | 65/0 (5.4e−20) | 83/0 (2.1e−25) |
| 0 | good | 0.500 | 0.500 | 0.078 | 0.078 | 0/0 | 0/0 |
| 1 | good | 0.432 | 0.432 | 0.068 | 0.068 | 0/0 | 0/0 |
| 2 | good | 0.312 | 0.312 | 0.016 | 0.016 | 0/0 | 0/0 |
| 3 | good | 0.193 | 0.193 | 0.000 | 0.000 | 0/0 | 0/0 |
| 4 | good | 0.099 | 0.099 | 0.000 | 0.000 | 0/0 | 0/0 |
| 5 | good | 0.401 | 0.401 | 0.016 | 0.016 | 0/0 | 0/0 |
| 6 | good | 0.172 | 0.161 | 0.021 | 0.005 | 2/0 (0.5) | 3/0 (0.25) |
| 7 | good | 0.078 | 0.068 | 0.016 | 0.000 | 2/0 (0.5) | 3/0 (0.25) |
| 8 | good | 0.062 | 0.016 | 0.047 | 0.000 | 10/0 (0.002) | 10/0 (0.002) |
| 0 | poor | 0.490 | 0.438 | 0.130 | 0.047 | 13/0 (0.00024) | 19/0 (3.8e−6) |
| 1 | poor | 0.417 | 0.370 | 0.094 | 0.026 | 12/0 (0.00049) | 16/0 (3.1e−5) |
| 2 | poor | 0.406 | 0.344 | 0.099 | 0.021 | 15/0 (6.1e−5) | 19/0 (3.8e−6) |
| 3 | poor | 0.448 | 0.307 | 0.177 | 0.010 | 30/0 (1.9e−9) | 36/0 (2.9e−11) |
| 4 | poor | 0.490 | 0.297 | 0.266 | 0.021 | 42/0 (4.5e−13) | 55/0 (5.6e−17) |
| 5 | poor | 0.490 | 0.323 | 0.203 | 0.010 | 35/0 (5.8e−11) | 41/0 (9.1e−13) |
| 6 | poor | 0.505 | 0.318 | 0.255 | 0.021 | 37/0 (1.5e−11) | 51/0 (8.9e−16) |
| 7 | poor | 0.510 | 0.286 | 0.302 | 0.010 | 51/0 (8.9e−16) | 67/0 (1.4e−20) |
| 8 | poor | 0.594 | 0.286 | 0.396 | 0.005 | 80/0 (1.7e−24) | 97/0 (1.3e−29) |
| 0 | flutter | 1.000 | 1.000 | 1.000 | 1.000 | 0/0 | 0/0 |
| 1 | flutter | 1.000 | 0.995 | 0.995 | 0.995 | 1/0 (1) | 1/1 (1) |
| 2 | flutter | 0.969 | 0.969 | 0.927 | 0.922 | 0/0 | 3/1 (0.62) |
| 3 | flutter | 0.911 | 0.901 | 0.792 | 0.745 | 7/5 (0.77) | 16/6 (0.052) |
| 4 | flutter | 0.766 | 0.719 | 0.464 | 0.359 | 13/2 (0.0074) | 35/5 (1.4e−6) |
| 5 | flutter | 0.839 | 0.797 | 0.609 | 0.536 | 12/2 (0.013) | 24/7 (0.0033) |
| 6 | flutter | 0.745 | 0.698 | 0.406 | 0.307 | 14/1 (0.00098) | 31/2 (1.3e−7) |
| 7 | flutter | 0.714 | 0.568 | 0.328 | 0.104 | 36/0 (2.9e−11) | 57/2 (6.1e−15) |
| 8 | flutter | 0.625 | 0.422 | 0.385 | 0.062 | 52/3 (1.5e−12) | 84/4 (1.6e−20) |
| 0–8 | awgn | 0.000 | 0.000 | 0.000 | 0.000 | 0/0 on every rung | 0/0 on every rung |

Pooled over the whole leg: G vs L **665 won / 14 lost** (p = 3.6e−176), C vs F **920 / 28**
(p = 4.3e−232); against 2026-09-27's 667/22 and 922/40 at ε 0.02 the candidate gives up two
wins and loses 8–12 fewer blocks. **Every block lost anywhere is on `flutter` (10 Hz Doppler)
or `moderate` rung 4 (1 of 33), at p ≥ 0.05 in every cell and pooled ≤ wins in every (rung,
channel)** — the three 2026-09-27 losses on `good` and `awgn` are gone, and on `good` the
candidate is block-identical to the reference on rungs 0–5 (0/0), where the short frames
live. The anchor's `moderate` row, −2…+26 in 4 dB steps: L 0.625 0.453 0.328 0.188 0.328
0.484 0.484 0.516 · F 0.422 0.125 0.016 0.016 0.172 0.312 0.391 0.406 · **C 0.422 0.125 0.016
0.000 0.000 0.000 0.000 0.000**; rung 4 (F 0.016/0.062/0.250/0.125/0.109 from +10 up, C 0.000
throughout) and rung 7 (F 0.031/0.078/0.281/0.234/0.234, C 0.016/0.016/0.000/0.016/0.000) read
the same shape: the rise with SNR the chain doc named is gone. First validation-grid SNR at
FER ≤ 0.10 on `moderate`, F → C: rung 0 +22 → **+18**, the rest unchanged (1 +18, 2 +14, 3 +10,
4 +6, 5 +14, 6 +10, 7 +6, 8 +6); on `poor`: 0 +26 → **+18**, 1 +26 → **+18**, 2 +22 → **+14**,
5 never → **+18**, the rest equal; on `flutter` rung 7 never → **+18**, rung 8 +2 → +2; `good`
and `awgn` identical at every rung.

**V1 holds** (no fading cell lost at p < 0.05; no (rung, channel) with losses > wins).
**V2 holds** (0 AWGN blocks lost at ≥ +8 dB, both pairs; every AWGN cell 0/0). **V3 holds**
(rung 8 `moderate` C = 0.000 at every point from +10; C ≤ F pooled +18…+26 on all nine rungs).

### V4 — impulsive noise (64 blocks/cell)

Every cell where either pair differs (all others 0/0 in both):

| rung | chan | SNR | crash | L | G | G w/l (p) | F | C | C w/l (p) |
|---|---|---|---|---|---|---|---|---|---|
| 0 | moderate | +26 | +30 | 0.531 | 0.516 | 1/0 (1) | 0.125 | 0.109 | 1/0 (1) |
| 4 | moderate | +20 | +30 | 0.344 | 0.297 | 3/0 (0.25) | 0.125 | 0.031 | 6/0 (0.031) |
| 4 | moderate | +26 | +30 | 0.344 | 0.266 | 5/0 (0.062) | 0.109 | 0.000 | 7/0 (0.016) |
| 8 | awgn | +6 | +40 | 0.969 | 0.953 | 2/1 (1) | 0.969 | 0.953 | 2/1 (1) |
| 8 | awgn | +12 | +40 | 0.719 | 0.656 | 7/3 (0.34) | 0.719 | 0.656 | 7/3 (0.34) |
| 8 | awgn | +20 | +40 | 0.203 | 0.203 | 1/1 (1) | 0.203 | 0.203 | 1/1 (1) |
| 8 | moderate | +6 | +30 | 0.547 | 0.562 | 0/1 (1) | 0.391 | 0.406 | 0/1 (1) |
| 8 | moderate | +12 | +30 | 0.375 | 0.344 | 3/1 (0.62) | 0.234 | 0.203 | 3/1 (0.62) |
| 8 | moderate | +20 | +30 | 0.406 | 0.266 | 9/0 (0.0039) | 0.219 | 0.031 | 12/0 (0.00049) |
| 8 | moderate | +26 | +30 | 0.531 | 0.203 | 21/0 (9.5e−7) | 0.406 | 0.000 | 26/0 (3e−8) |
| 8 | moderate | +6 | +40 | 0.969 | 0.938 | 3/1 (0.62) | 0.969 | 0.938 | 3/1 (0.62) |
| 8 | moderate | +12 | +40 | 0.812 | 0.781 | 3/1 (0.62) | 0.766 | 0.688 | 7/2 (0.18) |
| 8 | moderate | +20 | +40 | 0.516 | 0.469 | 5/2 (0.45) | 0.406 | 0.250 | 12/2 (0.013) |
| 8 | moderate | +26 | +40 | 0.438 | 0.281 | 12/2 (0.013) | 0.312 | 0.125 | 14/2 (0.0042) |

Pooled per (rung, channel), G vs L: rung 0 0/0 awgn and 1/0 moderate; rung 4 0/0 and 8/0;
rung 8 awgn 10/5, moderate 56/8. C vs F: 1/0, 13/0, 10/5, 77/9. **Holds** — no cell lost at
p < 0.05, no pooled losses > wins; the +40 dB crash rows trade single blocks with no direction
exactly as at ε 0.02, and the static-crash unit tests pass with the bar at 0.05.

### V5 — near-silent windows (48 blocks/cell)

Rungs 0, 4 and 8 × floors −40 / −60 / −80 dB and digital silence: L, G and C decode **48/48**
with the coarse start on the ls-symbol plateau on every block of every cell (median error
+0.0 sym). **Holds.**

### V6 — the real captures (`real-HF`; `redecode_coherent_captures.py --eps 0.05`, every coherent block in the corpus)

The same 87 (session, receiver) captures, 291 attempted blocks and 1437 frame slots as the
2026-09-27 run, ten arms on identical audio; the reproduction gate reads **290/291** with the
same single miss (`084053Z philippines` rung 7, the scorer-generation case that document
explains — same direction on every arm). Per-frame pairing:

| arm | frames bit-exact (of 1437) | blocks ≥ 1 | vs `shipped` w/l | vs own-span reference |
|---|---|---|---|---|
| shipped (sym, 6, causal, legacy gate) | 42 | 9 | — | — |
| gate (peak ε 0.05 alone) | 78 | 13 | **36/0** (p = 2.9e−11) | — |
| fallback = current-before-landing (alignment, legacy gate) | 61 | 12 | 19/0 | — |
| peak (ε 0.05 + alignment: the candidate, now the bare `RungLink`) | **97** | 16 | 55/0 | **36/0 vs fallback** (2.9e−11) |
| t2 (T/2, legacy) | 62 | 12 | 20/0 | — |
| t2_gate | 98 | 16 | 56/0 | **36/0 vs t2** |
| t2_fallback | 66 | 13 | 24/0 | — |
| t2_peak | **102** | 17 | 60/0 | **36/0 vs t2_fallback** |

**V6 holds**: zero frames lost by the gate against the legacy gate at either span, with or
without the alignment, over 1437 real slots. Against last night's ε = 0.02 run the two bars
are a wash on air — gate 8/3, peak 8/7, t2_gate 8/9, t2_peak 8/11 (p ≥ 0.23) — and the
difference is two blocks: `074315Z taiwan` rungs 7 and 8 (4-frame bursts, unrecorded SNR)
go **0/4 → 4/4 on both** at 0.05 where 0.02 read 0/4 in every arm, and `084053Z philippines`
rung 8 (16 frames, the block 0.02 took from 0 to 3/7/9/11 across its four arms) reads 0 at
0.05. So 0.05 gives back one deeply faded block to gain a cleaner one; neither is a loss
against the receiver that shipped, which is the falsifier.

## Verdict

All seven falsifiers hold at ε = 0.05: V0 (8/8 cells to the digit), V1 (no fading cell lost,
no pooled (rung, channel) with losses > wins), V2 (0 AWGN blocks lost, every AWGN cell 0/0),
V3 (anchor 0.000 from +10 on `moderate`), V4 (no QRN cell lost), V5 (48/48 on all twelve
near-silent cells, rung 4 included), V6 (0 of 1437 real frames lost). The 2026-09-27 owner
condition — land once validated, any falsifier blocks — is met, and the peak-relative gate
at 0.05 is the default (`modem.acquisition.DEFAULT_ACQ_GATE = "peak"`,
`ENERGY_GATE_FLOOR_FRAC = 0.05`); `"legacy"` and `"cs"` stay selectable per link.

What changed with it, so the record stays reproducible: the reference arms of every
harness that was measured on the legacy gate name it explicitly (`run_surface_through_chain`
L/T/A/F, `redecode_coherent_captures` shipped/select/fallback/t2_*,
`run_adaptive_alignment`, `run_acq_gate_validation` L/F); `decode_sounding_session.RECEIVER_ARM`
is `shipped@2026-09-28`, and the 2026-09-27 stamp maps to the `fallback` arm so those
decodes.json still reproduce; the test that pinned the legacy defect stays, parametrised
over `legacy` (loses the faded preamble), `peak` and the default (keep it).

## The regenerated chain column (`arq/fer_surface_chain.py`, `passband-sim`, 256 blocks/cell)

`FER_SURFACE_CHAIN` is now the bare `RungLink(rung)` of today — peak gate at 0.05 plus the
fallback alignment — re-run on every coherent rung × {moderate, good, awgn} × the 15-point
grid (405 cells, 103 680 blocks, arm C only; the L, B, S, A, F and T records are the
2026-09-27 ones, same seeds, so every cell is paired block for block).
`FER_SURFACE_CHAIN_LEGACY` is unchanged. First grid SNR at FER ≤ 0.10 and the pooled
+18…+26 dB FER, legacy → the receiver shipped between the gates → shipped now:

| rung | channel | legacy first / pooled | 2026-09-27 shipped first / pooled | shipped now first / pooled |
|---|---|---|---|---|
| 0 `16qam-r34` | moderate | never / 0.471 | +20 / 0.081 | **+20** / **0.044** |
| 0 | good | never / 0.482 | +22 / 0.085 | +22 / 0.085 |
| 1 `16qam-r35` | moderate | never / 0.446 | +16 / 0.045 | **+16** / **0.023** |
| 1 | good | never / 0.415 | +18 / 0.052 | +18 / 0.052 |
| 2 `16qam` | moderate | never / 0.359 | +14 / 0.037 | **+14** / **0.004** |
| 2 | good | never / 0.320 | +14 / 0.016 | +14 / 0.016 |
| 3 `8psk` | moderate | never / 0.325 | +10 / 0.066 | **+10** / **0.003** |
| 3 | good | never / 0.186 | +10 / 0.002 | +10 / 0.002 |
| 4 `qpsk` | moderate | never / 0.329 | +6 / 0.163 | **+6** / **0.002** |
| 4 | good | +12 / 0.090 | +6 / 0.002 | +6 / 0.000 |
| 5 `safe-16qam` | moderate | never / 0.404 | +14 / 0.094 | **+12** / **0.002** |
| 5 | good | never / 0.339 | +14 / 0.007 | +14 / 0.007 |
| 6 `safe-8psk` | moderate | never / 0.355 | +10 / 0.140 | **+10** / **0.004** |
| 6 | good | never / 0.177 | +12 / 0.005 | +12 / 0.002 |
| 7 `safe-qpsk` | moderate | never / 0.386 | +6 / 0.227 | **+6** / **0.003** |
| 7 | good | +12 / 0.074 | +6 / 0.012 | +6 / 0.000 |
| 8 `bpsk` (anchor) | moderate | never / 0.458 | +4 / 0.342 | **+4** / **0.010** |
| 8 | good | +4 / 0.084 | +4 / 0.069 | +4 / 0.000 |
| 0–8 | awgn | identical in all three columns (first ≤ 0.10: 0 +8, 1 +8, 2 +4, 3 +2, 4 0, 5 +4, 6 +2, 7 0, 8 −2; 0.000 pooled) | | |

Paired against the 2026-09-27 shipped column the new receiver wins **1979 blocks and loses
4** (rung 3 `moderate` 104/2, rung 8 `moderate` 612/2, every other (rung, channel) 0 lost;
`good` 0/0 on rungs 0–3 and 5, 3/0, 4/0, 15/0, 101/0 on 4/6/7/8; AWGN block-identical on
every rung). The crossings move on one cell (rung 5 `moderate` +14 → +12); what moves is
the plateau above them. The anchor's `moderate` row, −2…+26 in 2 dB steps: 2026-09-27
0.383 0.191 0.102 0.039 0.023 0.004 0.031 0.199 0.234 0.309 0.320 0.344 0.344 0.348 0.355
→ now **0.383 0.191 0.102 0.039 0.023 0.004 0.012 0.012 0.020 0.008 0.004 0.008 0.016
0.008 0.016** — the rise with SNR from +10 that `chain_surface_aligned_2026-09-27.md` part
B named and last night's column still carried (rung 8 0.34, rung 7 0.23, rung 4 0.16 pooled
at +18…+26) is gone from all three, and every coherent rung now sits at ≤ 0.044 pooled
+18…+26 on `moderate` and ≤ 0.085 on `good`. `docs/reference/ladder_scorecard.md` is
regenerated on this column: no RRL moves (the chain crossings that set level 4 are the same
SNRs), and the basis reads the 2026-09-28 receiver.

What the column implies for the WS-C pricing question is now sharper than the 2026-09-27
doc could put it: the shipped selector surface (`arq/fer_surface.py`, genie-timed) reads
0.00–0.02 at +18…+26 dB, and the receiver the station actually runs now reads 0.00–0.04 on
`moderate` through its own acquisition — the two agree to within a few blocks in 256 above
the knee on every rung, including the anchor and the QPSK rungs where they disagreed by
0.14–0.34 yesterday. Replacing the surface with the chain column, or pricing the anchor on
its chain row, remains the WS-C owner decision; the chain column is no longer the argument
for doing it on the coherent band's plateau, only on its knee (the crossings still differ
from the genie rows by 2–6 dB, which is the acquisition + timing cost the surface never
charges).

## Status

* **Landed**: `modem.acquisition.DEFAULT_ACQ_GATE = "peak"`, `ENERGY_GATE_FLOOR_FRAC = 0.05`;
  `OTALinkConfig.acq_gate` and `RungLink(acq_gate=None)` follow it; `"legacy"` and `"cs"`
  selectable; `arq/fer_surface_chain.py` regenerated; `docs/reference/ladder_scorecard.md`
  regenerated; every legacy-gate harness arm and stamp named explicitly (listed under the
  verdict); the two tests that pinned legacy-gate behaviour re-pinned with the reason in
  each (`test_residual_cfo_stage_does_not_fit_the_fade`: its six-frame median ratio rested
  on one legacy mis-acquisition; the 2400 Bd max-CFAR onset trap: rebuilt on the legacy
  detector it was traced with, and the shipped detector's onset on that scenario asserted
  within 20 ms).
* **Not landed, selectable**: `gate="cs"`, the bounded metric — bounded by construction and
  a wash-to-loss on `good` fading over the twelve cells measured; a full falsifier run
  would be the same command with `--gate cs`.
* **Not measured**: the presence gate's CFAR ROC (`run_acq_gate_roc.py`, k = 25/30) was
  calibrated on the legacy bar; the peak bar changes which cells survive into the
  OS-CFAR median on quiet windows, so `cfar_ratio`'s noise distribution can shift. The
  presence gate is opt-in (`--acq-gate K`, default off in the station), so nothing shipped
  reads it; re-running the ROC before anyone turns it on is the recorded follow-up.
