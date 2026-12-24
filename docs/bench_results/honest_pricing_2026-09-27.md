# Is the rate controller priced on what the station experiences? (backlog P1, review #2)

**Evidence class:** `passband-sim` for every chain number, `sim` for the baseband and
protosim numbers. Nothing here was measured on a radio. Harnesses:
`scripts/run_surface_through_chain.py`, `scripts/run_honest_pricing_protosim.py`.
Data: `arq/fer_surface_chain.py` (generated; the shipped `arq/fer_surface.py` is untouched).

## The question

Every controller decision — rung selection, S2, short control, protosim's verdicts — rests
on `arq/fer_surface.py`. The 2026-09-26 review charged three things, none measured:

1. the coherent surface is generated at symbol-rate baseband with the transmitter's frame
   metadata, so it is **optimistic** relative to the station chain — while CLAUDE.md's
   health warning says the fading columns "measure the two-symbol timing defect", i.e. are
   **pessimistic**;
2. protosim reports true SNR + N(0, 1 dB) and prices rung 8 as a 0.5 dB cliff, against a
   measured 9.5–15 dB FER 0.9→0.1 transition and a measured in-burst estimator bias;
3. rung 8, the cold-start anchor, has no FER row at all (`fer_key=None`).

## What the code says before any sweep (read, not measured)

* `scripts/run_goodput_selection_campaign.py::_measure` calls `link.demodulate(y, meta, ...)`
  with the **transmitter's** `meta` (`known`, `data_pos`, `n`): the frame position is given,
  there is no acquisition, no timing search and no carrier offset. `OTALink._fine_timing`, the
  site of the two-symbol defect, is never on this path. So the shipped surface is the
  **genie-timed** receiver, not the defective one — the health warning names a mechanism that
  cannot act on the surface.
* Rungs 0–4 point at the `wide-*` rows, measured at the campaign's `LEAN` geometry with
  `n_turbo=10`; the ladder's `_turbo_good` flies **`n_turbo=8`**. Rungs 5–8 match their
  campaign configs exactly (rung 8 ≡ `safe-bpsk-r12`, which the campaign defines and has
  never emitted).
* The chain adds, over the surface: `RungLink` with its 0.4 s keying bracket, passband at
  48 kHz, the Watterson fade applied to the analytic passband signal, an 8 Hz dial offset, the
  frame at a random offset inside a listen window 3× its key-down so acquisition must find it,
  noise referenced to `tx_power` (active samples only, the surface's own convention — the
  bracketed mean is 1.3 dB lower on rung 8 and would set the noise 1.3 dB too low).
  There is no 4k↔48k resample on a coherent rung: its own `fs` is the card's 48 kHz.

## Falsifiers, written before the sweeps ran

* **F0 (harness, abort if it fires).** Arm S-repro — the campaign's own `_measure` with the
  campaign's config and seed base — must reproduce rung 4's shipped `moderate` row
  **bit-identically** (same seeds ⇒ same FER at every grid point). And arm C (chain) on AWGN at
  +20 dB must decode ≥ 62/64 on rungs 0/4/8 (C2b measured 16/16 through acquisition + 8 Hz).
* **F1 (the sign).** Charge 1 predicts chain FER > surface FER on the fading columns.
  Written expectation, from `shipped_rung_genie_ladder_2026-09-22.md` (genie vs shipped
  receiver, pooled top-5 SNR points, `moderate`): rung 8 ≈ 0.06 → ≈ 0.24, rung 4 ≈ 0.00 →
  ≈ 0.22, rung 0 ≈ 0.00 → ≈ 0.42, and ≈ 0 on AWGN. If the chain reads **equal or better** than
  the surface at the top five points (paired-cell 95% CI of the delta including or below 0),
  charge 1 is falsified and the health warning's sign stands.
* **F1b (attribution).** Arm B (baseband, deployed `n_turbo=8`) separates the iteration count
  from the chain. If S→B moves FER by more than B→C, the "chain" gap is really a config gap.
* **F2 (protosim, anchor pricing).** Replacing rung 8's 0.5 dB cliff by its measured row must
  change at least one standing-matrix verdict (delivery, key-downs or goodput ratio outside
  0.9–1.1 on some scenario). If every scenario stays within ±10% on goodput and no
  completion flips, the cliff simplification is harmless and charge 2's first half closes.
* **F3 (protosim, estimator).** The measured split-baud estimator ceiling (signal-to-
  (noise+ISI), `estimator_bias_2026-09-23.md`) applied to the report must delay the climb out
  of the crawl family (more key-downs / lower goodput on `fade+6-to--6@10s` and the drift arm)
  or it is inert. Inert ⇒ the N(0, 1 dB) report is an adequate model for the matrix.
* **F4 (protosim, chain surface).** Running the matrix on the chain-regenerated coherent rows
  in place of the shipped ones must move the coherent-band verdicts (`static+12`, `static+4`,
  `static+12-loss0.2`) in the direction F1 measured. If F1 fires (chain pessimistic) and F4
  moves nothing, the controller is insensitive to the pricing and the whole question is moot.

## Results

### F0 — the harness reproduces the surface, and decodes a known-good input

Arm S (campaign config, campaign seeds, 256 blocks) reproduces the shipped `moderate` rows of
rung 0 (`wide-16qam-r34`) and rung 4 (`wide-qpsk-r12`) at **all 12 grid points, identically to
the emitter's 4-decimal rounding** (e.g. 0.98828125 → 0.9883). Rung 8's S and B arms are the
same config and agree at every point. Arm C on AWGN at +20 dB: see the AWGN table below
(≥ 62/64 required).

### F1 — the sign: the chain is far WORSE than the surface, and the surface is optimistic

`ccir_moderate`, 256 blocks/cell, chain (arm C) against the shipped surface (S). FER, with the
chain − surface delta and its 95% CI. `passband-sim` for C, `sim` for S/B.

| SNR@4k | rung 0: S | B | **C** | Δ C−S | rung 4: S | B | **C** | Δ C−S | rung 8: S | B | **C** | Δ C−B |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| −2 | — | 1.000 | 1.000 | — | — | 0.824 | 0.855 | — | — | 0.398 | 0.625 | +0.23 [+0.14,+0.31] |
| 0 | — | 1.000 | 1.000 | — | — | 0.547 | 0.664 | — | — | 0.105 | 0.461 | +0.36 [+0.28,+0.43] |
| +2 | — | 1.000 | 1.000 | — | — | 0.309 | 0.586 | — | — | 0.047 | 0.398 | +0.35 [+0.29,+0.42] |
| +4 | 0.988 | 0.988 | 0.992 | +0.00 [−0.01,+0.02] | 0.133 | 0.137 | 0.387 | +0.25 [+0.18,+0.33] | — | 0.004 | 0.254 | +0.25 [+0.20,+0.30] |
| +6 | 0.934 | 0.938 | 0.949 | +0.02 [−0.03,+0.06] | 0.047 | 0.055 | 0.344 | +0.30 [+0.23,+0.36] | — | 0.004 | 0.262 | +0.26 [+0.20,+0.31] |
| +8 | 0.836 | 0.848 | 0.906 | +0.07 [+0.01,+0.13] | 0.023 | 0.023 | 0.266 | +0.24 [+0.19,+0.30] | — | 0.000 | 0.219 | +0.22 [+0.17,+0.27] |
| +10 | 0.555 | 0.574 | 0.773 | +0.22 [+0.14,+0.30] | 0.008 | 0.008 | 0.293 | +0.29 [+0.23,+0.34] | — | 0.000 | 0.199 | +0.20 [+0.15,+0.25] |
| +12 | 0.379 | 0.410 | 0.688 | +0.31 [+0.23,+0.39] | 0.000 | 0.000 | 0.254 | +0.25 [+0.20,+0.31] | — | 0.000 | 0.324 | +0.32 [+0.27,+0.38] |
| +14 | 0.258 | 0.270 | 0.535 | +0.28 [+0.20,+0.36] | 0.000 | 0.000 | 0.289 | +0.29 [+0.23,+0.35] | — | 0.000 | 0.363 | +0.36 [+0.30,+0.42] |
| +16 | 0.148 | 0.156 | 0.527 | +0.38 [+0.30,+0.45] | 0.000 | 0.000 | 0.273 | +0.27 [+0.22,+0.33] | — | 0.000 | 0.418 | +0.42 [+0.36,+0.48] |
| +18 | 0.074 | 0.086 | 0.539 | +0.47 [+0.40,+0.53] | 0.000 | 0.000 | 0.355 | +0.36 [+0.30,+0.41] | — | 0.000 | 0.465 | +0.47 [+0.40,+0.53] |
| +20 | 0.016 | 0.020 | 0.473 | +0.46 [+0.39,+0.52] | 0.000 | 0.000 | 0.316 | +0.32 [+0.26,+0.37] | — | 0.000 | 0.488 | +0.49 [+0.43,+0.55] |
| +22 | 0.008 | 0.008 | 0.461 | +0.45 [+0.39,+0.52] | 0.000 | 0.000 | 0.328 | +0.33 [+0.27,+0.39] | — | 0.000 | 0.422 | +0.42 [+0.36,+0.48] |
| +24 | 0.004 | 0.004 | 0.414 | +0.41 [+0.35,+0.47] | 0.000 | 0.000 | 0.301 | +0.30 [+0.25,+0.36] | — | 0.000 | 0.449 | +0.45 [+0.39,+0.51] |
| +26 | 0.004 | 0.008 | 0.469 | +0.47 [+0.40,+0.53] | 0.000 | 0.000 | 0.344 | +0.34 [+0.29,+0.40] | — | 0.000 | 0.465 | +0.47 [+0.40,+0.53] |

Pooled over the top five shipped grid points (+18…+26, 1280 frames per arm):

| rung | chain | shipped | Fisher p |
|---|---|---|---|
| 0 (`wide-16qam-r34`) | 603/1280 = **0.471** | 27/1280 = 0.021 | 1.4e−180 |
| 4 (`wide-qpsk-r12`) | 421/1280 = **0.329** | 0/1280 = 0.000 | 3.2e−145 |
| 8 (`safe-bpsk-r12`, B arm as the surface convention) | 587/1280 = **0.459** | 0/1280 = 0.000 | — |

**F1 fires in the review's direction, and by more than the written expectation.** The chain
is worse at every SNR from +8 dB up on all three rungs, with a **flat error floor of ~0.30
(rung 4) to ~0.47 (rungs 0 and 8) that no SNR clears** — the surface reads 0.000–0.02 at the
same points. The genie doc's shipped-receiver figures (0.238 / 0.219 / 0.425 pooled) are
reproduced end to end. Two consequences, both of which the shipped surface cannot show:

* **Rung 8 never reaches FER ≤ 0.10 through the chain** at any SNR (best 0.199 at +10 dB) —
  and its chain FER *rises* with SNR from +10 dB (0.199 → 0.488 at +20). That is the signature
  of the two-symbol timing defect: `OTALink._fine_timing`'s argmax lands on the second of two
  equal-power taps about half the time, and a late anchor is fatal at every rung
  (`timing_under_fading_2026-09-22.md`, "+1 symbol is 0/32"); as noise falls the pick stops
  being randomised and the late-anchor fraction settles near its 50% ceiling.
* **F1b: the config gap is negligible.** S→B (`n_turbo` 10 → 8) moves FER by ≤ 0.03 at every
  point on rungs 0 and 4; B→C is the whole gap. The review's "generated at baseband with the
  transmitter's metadata" is the mechanism, not the iteration count.

The health warning in CLAUDE.md has the sign backwards for the surface. Its fading columns
are the **genie-timed** receiver (`demodulate(y, meta)` is handed the frame position); the
defect it names lives in the chain the surface never runs. The surface is not "contaminated by
the defect" — it is blind to it.

### The whole coherent family, `ccir_moderate` — chain / shipped

Every coherent rung, 256 blocks/cell. Each cell is **chain FER / shipped-surface FER** (for
rungs 5–7 below +4 dB and rung 8 everywhere, the second number is the baseband arm B, the
surface's own convention). Arm S reproduced the shipped `moderate` row of **all eight**
`fer_key` rungs identically to the emitter's rounding, so every left-hand number is measured
against a right-hand number the harness itself reproduces.

| SNR@4k | r0 | r1 | r2 | r3 | r4 | r5 | r6 | r7 | r8 |
|---|---|---|---|---|---|---|---|---|---|
| −2 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 | 0.97 / 0.97 | 0.86 / 0.82 | 0.99 / — | 0.98 / — | 0.82 / — | 0.62 / 0.40 |
| +0 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 0.98 | 0.92 / 0.91 | 0.66 / 0.55 | 0.99 / — | 0.93 / — | 0.64 / — | 0.46 / 0.11 |
| +2 | 1.00 / 1.00 | 1.00 / 0.98 | 0.96 / 0.92 | 0.79 / 0.75 | 0.59 / 0.31 | 0.94 / — | 0.83 / — | 0.55 / — | 0.40 / 0.05 |
| +4 | 0.99 / 0.99 | 0.97 / 0.96 | 0.88 / 0.79 | 0.66 / 0.52 | 0.39 / 0.13 | 0.85 / 0.73 | 0.68 / 0.47 | 0.37 / 0.13 | 0.25 / 0.00 |
| +6 | 0.95 / 0.93 | 0.89 / 0.80 | 0.73 / 0.60 | 0.51 / 0.30 | 0.34 / 0.05 | 0.70 / 0.55 | 0.51 / 0.27 | 0.33 / 0.05 | 0.26 / 0.00 |
| +8 | 0.91 / 0.84 | 0.83 / 0.64 | 0.61 / 0.34 | 0.45 / 0.13 | 0.27 / 0.02 | 0.57 / 0.32 | 0.40 / 0.09 | 0.24 / 0.02 | 0.22 / 0.00 |
| +10 | 0.77 / 0.55 | 0.70 / 0.52 | 0.48 / 0.17 | 0.34 / 0.06 | 0.29 / 0.01 | 0.49 / 0.14 | 0.40 / 0.06 | 0.24 / 0.00 | 0.20 / 0.00 |
| +12 | 0.69 / 0.38 | 0.57 / 0.33 | 0.41 / 0.11 | 0.34 / 0.02 | 0.25 / 0.00 | 0.45 / 0.12 | 0.31 / 0.02 | 0.24 / 0.00 | 0.32 / 0.00 |
| +14 | 0.54 / 0.26 | 0.48 / 0.18 | 0.36 / 0.04 | 0.36 / 0.01 | 0.29 / 0.00 | 0.41 / 0.04 | 0.34 / 0.01 | 0.32 / 0.00 | 0.36 / 0.00 |
| +16 | 0.53 / 0.15 | 0.50 / 0.06 | 0.41 / 0.02 | 0.38 / 0.00 | 0.27 / 0.00 | 0.36 / 0.01 | 0.28 / 0.00 | 0.31 / 0.00 | 0.42 / 0.00 |
| +18 | 0.54 / 0.07 | 0.52 / 0.04 | 0.40 / 0.01 | 0.34 / 0.00 | 0.36 / 0.00 | 0.41 / 0.00 | 0.37 / 0.00 | 0.38 / 0.00 | 0.46 / 0.00 |
| +20 | 0.47 / 0.02 | 0.45 / 0.04 | 0.38 / 0.00 | 0.35 / 0.00 | 0.32 / 0.00 | 0.44 / 0.00 | 0.35 / 0.00 | 0.36 / 0.00 | 0.49 / 0.00 |
| +22 | 0.46 / 0.01 | 0.45 / 0.00 | 0.34 / 0.00 | 0.29 / 0.00 | 0.33 / 0.00 | 0.42 / 0.00 | 0.38 / 0.00 | 0.40 / 0.00 | 0.42 / 0.00 |
| +24 | 0.41 / 0.00 | 0.42 / 0.00 | 0.32 / 0.00 | 0.34 / 0.00 | 0.30 / 0.00 | 0.37 / 0.00 | 0.32 / 0.00 | 0.37 / 0.00 | 0.45 / 0.00 |
| +26 | 0.47 / 0.00 | 0.39 / 0.00 | 0.35 / 0.00 | 0.31 / 0.00 | 0.34 / 0.00 | 0.38 / 0.00 | 0.36 / 0.00 | 0.43 / 0.00 | 0.46 / 0.00 |

Pooled +18…+26 (1280 frames/arm), chain against shipped: rung 0 0.471 vs 0.021, rung 1 0.446
vs 0.014, rung 2 0.359 vs 0.002, rung 3 0.325 vs 0.000, rung 4 0.329 vs 0.000, rung 5 0.404 vs
0.001, rung 6 0.355 vs 0.001, rung 7 0.386 vs 0.000, rung 8 0.459 vs 0.000; every Fisher p
below 1e−140.

**Through the chain, on the ladder's own declaration channel, no coherent rung reaches
FER ≤ 0.10 at any SNR in −2…+26 dB — single-frame key-downs.** The best cells are rung 8 at
0.199 (+10 dB), rung 7 at 0.238 (+10), rung 4 at 0.254 (+12). C2b (b) had already measured
"on `moderate` fading none [of the candidates] reaches FER ≤ 0.10, BPSK's 0.219"; this is the
same finding on the whole shipped ladder at every grid point, with the shipped surface
reproduced beside it. The floor is not the waveform: it is the receiver's timing anchor, and
it is what a rung's declared floor, the OLLA clamp, the shape table's coherent band (21–25% of
Shannon) and every protosim verdict on a coherent rung have been priced without.

Read the qualification with the number: the chain keys ONE frame per key-down, so the floor is
measured once per acquisition. The station amortises one acquisition over up to 64 frames, so
whether the deployable sees a per-frame FER of 0.3–0.47 or a per-burst erasure of that
probability is a separate measurement (`scripts/run_chain_burst_structure.py`, below).

### Rung 8 priced (charge 3)

Baseband, surface convention (`safe-bpsk-r12` ≡ rung 8's `turbo_config`, verified equal),
256 blocks, `ccir_moderate`: FER **0.398 / 0.105 / 0.047 / 0.004 / 0.004 / 0.000 …** at
−2 / 0 / +2 / +4 / +6 / +8 dB and 0.000 from +8 to +26. It crosses FER 0.10 at **+0.0 dB**,
which is its declared `snr_floor_db` — the anchor's floor was right on the convention the
ladder uses. The row is in `arq/fer_surface_chain.py` (`FER_SURFACE_BASEBAND`) and would be
one `fer_key="safe-bpsk-r12"` entry away from pricing rung 8 like its neighbours, on an owner
gate. Through the chain the same rung reads 0.20–0.49 everywhere (table above).

### F2 / F3 — protosim: the anchor cliff and the estimator noise (charge 2)

`scripts/run_honest_pricing_protosim.py`, `default_scenarios() + deep_fade_scenarios()`,
24 seeds paired, `sim`. Each arm changes one thing against `base` (shipped surface, rung 8 on
the 0.5 dB cliff, true SNR + N(0, 1 dB)). Goodput ratio of means, completions, mean key-downs.

| scenario | anchor: rung 8 on its measured row | width 2.5 dB (the family's measured 0.9→0.1 width) | estimator: measured split-baud ceiling |
|---|---|---|---|
| static+12 | 1.000, 24/24, 8.5→8.5 | 1.000 | 1.000 |
| static+4 | 0.994, 24/24, 8.9→8.9 | 0.983 | 1.000 |
| static+12-loss0.2 | 1.000 | 1.000 | 1.000 |
| drift+10 at −6 dB/h | 1.000 | 1.000 | 1.000 |
| fade+6→−6@10s | 0.997, 24/24, 17.8→17.8 | **2.044**, W/L 16/8, 17.8→18.4 | 1.014, W/L 1/0 |
| fade+6→0@8s | 0.953, 24/24, 16.8→18.0 | **2.487**, W/L 23/0, 16.8→10.8 | 1.000 |
| fade+6→−13@10s | 1.008, 21/22 | 0.975, 21/19 | 1.000, 21/21 |
| fade+6→−18@10s | 0/0 either way | 0/0 | 0/0 |
| h6-static0 | 1.000 | 1.000 | 1.002, W/L 10/0 |
| static−15-robust | 1.000, 24/24, 95.8→95.8 | 0.960, 24/23 | 1.000 |

Invariant violations: 0 in every arm.

* **F2 does not fire for the anchor row: the 0.5 dB cliff is a good model of rung 8 on the
  surface convention.** Its measured baseband row (0.398 / 0.105 / 0.047 / 0.004 at −2 / 0 /
  +2 / +4 dB) crosses 0.10 exactly where the cliff puts it and falls almost as fast; the two
  differ only in the −2…+2 dB shoulder, and the matrix moves by ≤ 5% (`fade+6→0@8s`,
  0.953) with no completion change. The review's "0.5 dB cliff against a 9.5–15 dB transition"
  conflated the family median with rung 8: rung 8's dense-pilot BPSK geometry is the sharpest
  coherent rung, and the 9.5–15 dB figure is the *fading-surface* width of the 16-QAM/8-PSK
  rows, which the cliff never prices.
* **Widening the cliff to 2.5 dB would have been the wrong correction**, and the matrix says
  so loudly: it doubles goodput on both shallow fades (2.04×, 2.49×) and cuts key-downs
  16.8 → 10.8, because a 2.5 dB logistic is *optimistic below the floor* — 0.55 at −6 dB and
  0.20 at −2 dB where the measured row reads ~1.0 and 0.40. A wider cliff hands the anchor
  frames it does not decode. Recorded as a warning against "fixing" the model by a literature
  width.
* **F3 does not fire: the estimator ceiling is inert on this matrix** (every ratio 1.000–1.014,
  no completion moves). Mechanism, not luck: the ceiling only bends the report within ~6 dB of
  itself (rung 20: 6.7 dB@4k), and no standing scenario holds a split-baud rung above ~+3 dB
  true SNR — the fades sit at −6 dB and below while on rungs 19–21, and recovery to +6 dB
  lands after delivery. The report noise model is adequate for what the matrix asks; a
  scenario that parks a session on rung 20 at +6…+10 dB (the climb-out case the C3 doc
  describes) is where it would show, and none exists yet.

### F4 — protosim on the chain-regenerated surface: every coherent-band verdict moves

Same matrix and seeds; `fer_source="chain"` prices rungs 0–8 on the chain `moderate` rows
(everything else shipped), `"baseband"` on the deployed-config baseband rows.

| scenario | baseband (n_turbo 8 rows) | **chain** goodput ratio | compl b/r | key-downs b/r | rungs used (chain) |
|---|---|---|---|---|---|
| static+12 | 1.000 | **0.513** (W/L 2/21) | 24/23 | 8.5 → 15.7 | 5, 6, 7, 8, **19, 20** |
| static+4 | 0.994 | **0.547** (0/22) | 24/24 | 8.9 → 16.1 | 7, 8, 19, 20 |
| static+12-loss0.2 | 1.000 | **0.410** (1/23) | 24/22 | 12.0 → 22.3 | 5, 6, 7, 8, 19, 20 |
| drift+10 at −6 dB/h | 1.000 | **0.536** (0/23) | 24/24 | 8.5 → 15.0 | 6, 7, 8, 19, 20 |
| fade+6→−6@10s | 0.997 | **0.492** (0/20) | 24/21 | 17.8 → 23.1 | 7, 8, 19, 20 |
| fade+6→0@8s | 0.953 | 0.670 (8/16) | 24/23 | 16.8 → 21.5 | 7, 8, 19, 20, 21 |
| fade+6→−13@10s | 1.008 | **0.330** (0/17) | 21/14 | 35.9 → 45.6 | 7, 8, 18–21 |
| fade+6→−18@10s | — | — (0/0) | 0/0 | 51.9 → 49.4 | — |
| h6-static0 | 1.000 | 0.684 (5/6) | 24/22 | 11.2 → 13.5 | 8, 19, 20 |
| static−15-robust | 1.000 | 1.000 | 24/24 | 95.8 → 95.8 | 8, 17, 18, 19 |

`honest` (chain + estimator ceiling) is within 0.01 of `chain` on every row. Invariant
violations: 0 in every arm. The `baseband` arm is numerically identical to the `anchor` arm
(rungs 0–4's deployed-config rows sit within 0.03 of the shipped ones, so no selection moves).

**F4 fires.** Priced on what the chain measures, the standing matrix's coherent band delivers
**0.41–0.55× the goodput protosim has been reporting**, at 1.8–1.9× the key-downs, and — the
part that changes what the controller *does* rather than how fast — **a +12 dB session no
longer stays coherent**: with every coherent rung at FER ≥ 0.25, `select` descends into rungs
19/20 (198 bps) at an SNR where the shipped surface has it on rung 5 at 2298 bps. Fade
completions fall (21 → 14 on `fade+6→−13`), because the descent that S2 was gated on now
starts from a coherent link that was never delivering cleanly. Every WS-C verdict measured on
protosim — S2's N=3 / extra=4, the anchor-pin cap, the short-control win — was priced on a
coherent band that the deployable's own receiver does not reach.

**What this arm does not settle**, and it is the next measurement rather than a caveat: the
chain rows are single-frame key-downs, and protosim draws each frame of a burst independently
from them. If the floor is per-acquisition (one late anchor, the whole burst lost), the true
per-frame FER inside an acquired burst is nearer the surface's and the right price is a
per-burst erasure of 0.3–0.47 — a different controller world from a per-frame 0.4, though
the same 0.4 in delivered frames for a single-frame key-down (every ACK, every control burst,
every H6 re-cut).

### The floor is per-ACQUISITION, and it gets worse with SNR

`scripts/run_chain_burst_structure.py`, 8 frames per key-down through the same chain,
48 bursts/point, `ccir_moderate`, `passband-sim`. Falsifier written first: ≥ 80% of bursts at
0/8 or 8/8 ⇒ per-acquisition; a binomial-shaped histogram ⇒ per-frame.

| rung | SNR | per-frame FER | P(0 of 8) | P(8 of 8) | FER of frames 2–8 given frame 1 decoded | histogram 0…8 |
|---|---|---|---|---|---|---|
| 8 | +10 | 0.477 | **0.38** | 0.38 | 0.173 | 18, 0, 1, 2, 0, 6, 2, 1, 18 |
| 8 | +20 | 0.727 | **0.65** | 0.19 | 0.219 | 31, 0, 2, 1, 2, 1, 1, 1, 9 |
| 4 | +10 | 0.443 | 0.21 | 0.40 | 0.240 | 10, 2, 6, 4, 3, 1, 2, 1, 19 |
| 4 | +20 | 0.716 | **0.52** | 0.19 | 0.365 | 25, 3, 3, 5, 2, 1, 0, 0, 9 |

The falsifier's per-acquisition branch fires: 75% (rung 8, +10) to 83% (+20) of bursts are
all-or-nothing, and the "nothing" half grows with SNR — at +20 dB **two thirds of rung 8's
bursts lose every frame**, against a single-frame chain FER of 0.49 and a surface FER of 0.000.
Frames inside an acquired burst are not clean either: 0.17–0.37 of the later frames fail
(the slow-fading positional decay H5 measured, ρ = −0.60 on `moderate`), so even the
conditional per-frame FER is an order of magnitude above the surface.

So the honest price of a coherent rung on this channel is two numbers, not one: a
per-acquisition erasure `p_burst(SNR)` that is 0.2–0.65 and non-monotonic in SNR, and a
conditional per-frame FER of ~0.2–0.4 behind it. The shipped surface carries neither; the
chain surface carries their single-frame product. protosim's independent per-frame draw is
the wrong shape for the first term — a `burst_erasure` option fed from this measurement is
the next instrument, and it is what an honest S2 / anchor-pin / short-control re-run needs.

### The other columns, and what the floor is

Rungs 0/4/8, 256 blocks/cell, chain / shipped (B where the surface has no row). Arm S again
reproduced the shipped `good` rows of rungs 0 and 4 identically at all 12 points.

| SNR@4k | `good` r0 | `good` r4 | `good` r8 | AWGN r0 | AWGN r4 | AWGN r8 |
|---|---|---|---|---|---|---|
| −2 | 1.00 / 1.00 | 0.85 / 0.75 | 0.46 / 0.35 | 1.00 / 1.00 | 0.88 / 0.85 | 0.02 / 0.00 |
| +0 | 1.00 / 1.00 | 0.66 / 0.54 | 0.32 / 0.17 | 1.00 / 1.00 | 0.00 / 0.00 | 0.01 / 0.00 |
| +2 | 1.00 / 1.00 | 0.43 / 0.34 | 0.19 / 0.10 | 1.00 / 1.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| +4 | 0.99 / 1.00 | 0.31 / 0.14 | 0.09 / 0.03 | 1.00 / 1.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| +6 | 0.98 / 0.92 | 0.22 / 0.10 | 0.04 / 0.02 | 1.00 / 1.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| +8 | 0.91 / 0.81 | 0.18 / 0.04 | 0.04 / 0.00 | 0.09 / 0.04 | 0.00 / 0.00 | 0.00 / 0.00 |
| +10 | 0.83 / 0.59 | 0.13 / 0.02 | 0.04 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| +12 | 0.76 / 0.41 | 0.09 / 0.00 | 0.01 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| +14 | 0.65 / 0.29 | 0.10 / 0.00 | 0.02 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| +16 | 0.56 / 0.11 | 0.11 / 0.00 | 0.07 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| +18 | 0.53 / 0.10 | 0.11 / 0.00 | 0.08 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| +20 | 0.44 / 0.04 | 0.06 / 0.00 | 0.10 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| +22 | 0.48 / 0.01 | 0.10 / 0.00 | 0.07 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| +24 | 0.46 / 0.00 | 0.09 / 0.00 | 0.12 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |
| +26 | 0.49 / 0.00 | 0.09 / 0.00 | 0.06 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 | 0.00 / 0.00 |

* **F0b passes: on AWGN the chain and the surface agree to within one grid step** (rungs
  0/4/8 all 256/256 at +20 dB; the only differences are rung 0's +8 dB waterfall point, 0.09
  vs 0.04, and rung 8 at −2 dB, 0.02 vs 0.00). Acquisition, the 8 Hz dial, the keying bracket
  and the passband cost nothing measurable. **The floor is the two-path channel meeting the
  receiver's timing anchor, and nothing else in the chain.**
* **The floor scales with delay spread for the dense-pilot rungs and not for 16-QAM r3/4.**
  On `good` (0.5 ms, one symbol at 2000 Bd) rung 8 sits at 0.04–0.12 and rung 4 at 0.06–0.11
  from +12 dB up — a tenth of their `moderate` (1 ms, two symbols) floors of ~0.45 / ~0.30 —
  while rung 0 is at 0.44–0.49 on both. A one-symbol late anchor is survivable for
  BPSK/QPSK r1/2 and fatal for 16-QAM r3/4; two symbols is fatal for all. This is the
  asymmetry the genie doc measured directly ("−4…−1 symbols 32/32, +1 symbol 0/32") seen
  through its consequence for the surface.
* Even on `good`, rung 8 only *touches* FER ≤ 0.10 (0.09 at +4, 0.04–0.08 at +6…+18, back to
  0.10–0.12 at +20/+24): its declared 0.0 dB floor is a `moderate`-channel claim the chain
  does not honour on either channel.

The whole family on the other two columns, pooled +18…+26 dB (1280 frames/arm), chain vs
shipped, with the SNR at which the chain first reads FER ≤ 0.10 on `good`. Arm S reproduced
every shipped `good` row identically; AWGN has no shipped row (B/S is the surface convention).

| rung | `good` chain | `good` shipped | `good` FER ≤ 0.10 through the chain | AWGN chain | AWGN baseband |
|---|---|---|---|---|---|
| 0 | 0.482 | 0.030 | never | 0.000 | 0.000 |
| 1 | 0.415 | 0.017 | never | 0.000 | 0.000 |
| 2 | 0.320 | 0.002 | never | 0.000 | 0.000 |
| 3 | 0.186 | 0.001 | never | 0.000 | 0.000 |
| 4 | 0.090 | 0.000 | +12 | 0.000 | 0.000 |
| 5 | 0.339 | 0.001 | never | 0.000 | 0.000 |
| 6 | 0.177 | 0.002 | never | 0.000 | 0.000 |
| 7 | 0.074 | 0.000 | +12 | 0.000 | 0.000 |
| 8 | 0.084 | 0.000 | +4 | 0.000 | 0.000 |

On AWGN every rung's pooled top-5 FER is 0.000 through the chain — the chain costs nothing
where there is no echo. On `good` the floor orders by constellation: BPSK/QPSK 0.07–0.09,
8-PSK 0.18–0.19, 16-QAM 0.32–0.48. On `moderate` (table above) it is 0.33–0.47 for all.

### The tap-lead diagnostic: most of the floor is the known timing defect, not all of it

Arm T = the chain with `RungLink(rung, tap_lead=2)`, the receiver-only lead C2b measured
(`tap_lead_column_2026-09-23.md`) — a diagnostic, not the deployable (a fixed lead loses on
`poor`). `ccir_moderate`, 256 blocks/cell, chain / **lead 2** / shipped.

| rung | +4 | +8 | +12 | +16 | +20 | +26 | pooled +18…+26: chain | lead 2 | shipped |
|---|---|---|---|---|---|---|---|---|---|
| 0 | 0.99 / **0.99** / 0.99 | 0.91 / **0.84** / 0.84 | 0.69 / **0.43** / 0.38 | 0.53 / **0.14** / 0.15 | 0.47 / **0.06** / 0.02 | 0.47 / **0.05** / 0.00 | 0.471 | **0.075** | 0.021 |
| 4 | 0.39 / **0.16** / 0.13 | 0.27 / **0.04** / 0.02 | 0.25 / **0.06** / 0.00 | 0.27 / **0.09** / 0.00 | 0.32 / **0.16** / 0.00 | 0.34 / **0.13** / 0.00 | 0.329 | **0.162** | 0.000 |
| 8 | 0.25 / **0.02** / 0.00 | 0.22 / **0.00** / 0.00 | 0.32 / **0.19** / 0.00 | 0.42 / **0.30** / 0.00 | 0.49 / **0.34** / 0.00 | 0.46 / **0.35** / 0.00 | 0.458 | **0.339** | 0.000 |

Two symbols of lead put **rung 0 back on its shipped curve** (0.075 pooled against 0.021,
and 0.14 / 0.15 at +16) and recover half of rung 4's floor. It recovers rung 8 only up to
+8 dB (0.00 / 0.02) — above that rung 8 climbs back to 0.19–0.35, so **the rising-with-SNR
component on the anchor is a second mechanism the lead does not touch**, unidentified here
(candidates: the CFAR/acquisition gate at high input level, the SNR-gap estimator feeding the
equalizer a wrong noise variance, the `dd_window` decision-directed tracker). It is the
anchor, so it is the rung every session opens on. C2b's "0.219 → 0.047" was measured at one
point on a harness without a listen window; this is the same lever on the shipped ladder
across the grid.

## What this means, and the recommendation for the owner gate

**Charge 1 is true and understated.** The shipped coherent surface is the genie-timed
receiver: it is reproduced bit-for-bit by a baseband demodulate that is handed the frame
position, and it prices rungs 0–7 at FER 0.000–0.02 where the station's own receiver, on the
same channel realisations' statistics, sits on a 0.25–0.49 floor that no SNR clears. The
health warning in CLAUDE.md ("the surface's fading columns measure the two-symbol timing
defect") has the mechanism on the wrong side of the boundary: the defect is in
`OTALink._fine_timing`, which the surface never runs and the station always does. The table
CLAUDE.md prints as "the shape" — 21–25% of Shannon across +4…+26 dB — is the genie
receiver's shape.

**Charge 2 splits.** The rung 8 cliff is fine (≤ 5% on the matrix; the measured row crosses
0.10 exactly at the declared floor). The N(0, 1 dB) report is fine for this matrix (inert).
The 9.5–15 dB transition the review cited is the *fading surface's* width on the QAM rows
and is not what the cliff models. Widening the cliff would have been a 2× optimistic error.

**Charge 3 is done, twice.** Rung 8's row on the surface convention crosses 0.10 at +0.0 dB
(its declared floor, so the anchor's number was right); through the chain it never does.

**What protosim has been measuring.** Every WS-C verdict — S2 at N=3/extra=4, the anchor-pin
cap, the short-control win, H6's 16/16 — was measured against a coherent band delivering
~2× what the station's receiver delivers on the same channel, on sessions that stay coherent
at +12 dB where the chain-priced session descends to rung 19/20. Those verdicts are not
necessarily wrong, but they were priced on a link the deployable does not have. The gaps are
in the direction that makes fades *more* frequent and shallower than modelled: the anchor's
"floor" of 0.0 dB is a point where 46% of its single frames fail.

**Recommendation.** Do not replace `arq/fer_surface.py` with the chain rows as they stand —
three reasons, each measured here:

1. The chain rows are single-frame prices and the mechanism is per-acquisition; priced
   per-frame in the controller they would double-count the loss inside an acquired burst
   (0.17–0.37 conditional, not 0.3–0.49). A surface that carries `p_burst(SNR)` beside a
   conditional per-frame FER is the honest shape, and the controller's `expected_fer` does
   not have a slot for it yet.
2. The floor is a **receiver defect with a known lever**, not the channel: the genie receiver
   clears it, `tap_lead=2` cleared rung 8's geometry 0.219 → 0.047 in C2b (the T arm below
   measures it on the shipped ladder), and a fixed lead loses on `poor`. A surface regenerated
   today would be regenerated again the day the tap-alignment gate lands; the regeneration
   harness is the durable deliverable, the rows are a snapshot.
3. The rows are `passband-sim` on two CCIR profiles. The one on-air datum that bears on them —
   rung 7's 12/16 and 8/8 bursts at ≈+1.4 dB, rung 8 at 4/466 frames (all from one 4/4 burst; 1/84 blocks, `corpus_redecode_per_frame_2026-09-27.md`) across the
   corpus — is consistent with a per-acquisition floor and inconsistent with the surface's
   0.000, but is not a measurement of either.

What to take instead, in order: (a) **adopt the chain harness as the surface's second
column** — `arq/fer_surface_chain.py` stays generated, versioned beside the shipped module,
and every % of Shannon / delivered figure quotes which receiver priced it; (b) **re-run the
WS-C gates on `fer_source="chain"`** (one flag, no code) before any of them is relied on
further, and read the deltas in this doc as the size of the correction to expect; (c) put the
**tap-alignment design gate** back at the top of WS-P — it is the single lever that moves the
whole coherent band by 0.3–0.47 FER at every SNR, larger than every waveform item on the
list combined; (d) build the `burst_erasure` protosim option from `run_chain_burst_structure.py`
so the S2 / anchor-pin / short-control matrix can be priced on the per-acquisition shape.

**Evidence classes, restated:** chain and burst rows `passband-sim`; baseband rows and
protosim `sim`. Nothing here touched the shipped surface, the ladder, any default or CLAUDE.md.
