# The chain surface with the alignment on — and the anchor's second mechanism, named

**Evidence class:** `passband-sim` for every number here; nothing has been on the air.
**Date:** 2026-09-27. **Harnesses:** `scripts/run_surface_through_chain.py` (arms `A`/`F`,
`--aligned`, `--emit-aligned`), `scripts/run_anchor_rising_floor.py` (legs `main` and `gate`),
`scripts/run_chain_burst_structure.py --arms`. **Data:** `arq/fer_surface_chain_aligned.py`
(generated), `results/*.jsonl` (gitignored). **Tests:** `scripts/tests/test_chain_surface_aligned.py`.
**Nothing shipped moves:** no default, no ladder entry, no wire byte, no CLAUDE.md line.

> **Superseded on two points, 2026-09-27 evening (owner gates):** (1) the alignment default is
> taken, so `RungLink(rung)` now carries the `fallback` arm and the receiver this document calls
> `shipped`/arm C is `RungLink(rung, tap_lead_max=0)` — arm **L** in the harness, and
> `FER_SURFACE_CHAIN_LEGACY` in `arq/fer_surface_chain.py`; the F column here IS the shipped
> chain column now. (2) The gate defect of part B was taken to validation and the fix **did not
> land**. Not with the `k·median(R)` bar this document proposed — measured beyond this
> document's one rung and 3× window, a median-relative bar zeros the whole trace on a window cut
> tightly around a burst and gates the anchor's own preamble at its 0 dB@4k floor — and not with
> the peak-relative `0.02·max(R)` that replaced it either: that one cleared reproduction, the
> anchor, impulsive noise and near-silent windows, then lost 3 short-frame blocks of ~23 000 on
> `good`/AWGN at ≥ +18 dB, which fired the pre-written "no loss" falsifiers. It stays
> selectable (`RungLink(acq_gate="peak")`) for the next gate; `acq_gate_validation_2026-09-27.md`.
> Every number below stands as measured.

## The question

`honest_pricing_2026-09-27.md` measured the coherent ladder through the station chain and found
every rung on a flat 0.33–0.47 FER floor at +18…+26 dB on `ccir_moderate`, none reaching
FER ≤ 0.10 at any SNR, with the floor per-acquisition and *rising* with SNR on the anchor. The
same day `adaptive_alignment_2026-09-27.md` merged a receiver-only per-frame channel-estimate
lead (`RungLink(tap_lead_max=4[, tap_lead_fallback=True])`), default off, that recovers 74% of
rung 8's genie gap at +8/+12 dB in its own harness. Three questions follow, and they are the
three parts of this document:

* **A.** What does the chain column read with the alignment on — per rung, per channel, paired
  block for block with the chain column already published?
* **B.** What is the second, SNR-rising mechanism on rung 8 that a fixed lead of 2 does not
  touch, and which receiver stage removes it?
* **C.** Does the per-acquisition burst shape change with the alignment on?

## Falsifiers, written before each run

**A — the aligned column** (in the harness docstring before it ran):

* **F0.** A re-run chain cell must reproduce `arq/fer_surface_chain.py`'s emitted FER exactly
  (same seeds ⇒ same audio ⇒ same decode); the fallback arm must be byte-identical to the chain
  arm on every AWGN block above the waterfall.
* **F1.** The fallback arm never loses to the chain arm: no cell with lose > win at McNemar
  p < 0.05.
* **F2.** On `moderate`, pooled +18…+26, the fallback closes ≥ 50% of the chain → genie gap on
  rungs 0 and 4, and rung 8 recovers to ≤ 0.15 at +8/+12.
* **F3.** The rung-8 rise with SNR survives alignment: F's rung-8 `moderate` FER at +20…+26 is
  > 2× its +8 value. *If F is flat, the "second mechanism" was the fixed lead's own span cost.*

**B — the anchor mechanism** (in `run_anchor_rising_floor.py` before it ran). Define an arm's
*rise* as FER pooled over +20/+26 minus FER at +8. The mechanism is the first cumulative genie
arm whose rise falls below 0.05 while its predecessor's is above 0.10, cross-checked by the
single-stage arm for that stage. Five hypotheses, each with the observable that would confirm
it: H-timing (late anchor grows with SNR or exceeds the lead window; `genie_timing` flat),
H-cfo (fine-CFO error grows with SNR; `cfo_only` flat), H-noise-var (the gap-SNR variance
shrinks while the un-modelled ISI does not; `noise_var` flat), H-tracker (`_track_timing`
slides the grid; `no_tracker` flat), H-channel (decision-directed estimate diverges; only
`genie_channel` flat). **Written prediction: H-noise-var, H-tracker second.**

**B′ — the energy gate** (written after the main leg and before the gate leg ran, in the
harness): (1) every grossly mis-acquired frame is one where the coarse detector took the
max-relative energy bar *and* the preamble's sliding energy fell below it; (2) no frame on the
median branch is grossly mis-acquired; (3) holding the bar median-relative removes the gross
errors and takes +20/+26 down to the +8 level, and with the fallback on top rung 8 reads
≤ 0.05 from +8 up; (4) AWGN is untouched.

**C — the burst shape** (in `run_chain_burst_structure.py` before it ran): with the fallback
on, (a) P(0 of 8) on rung 8 at +10 falls below half its shipped value, and (b) the floor stays
per-acquisition (≥ 80% of bursts at 0/8 or 8/8). The `shipped` arm must reproduce the
honest-pricing histograms exactly.

## A. The aligned chain column

**Coverage — the sweep was stopped for a sitrep, and this is what it holds.** All nine coherent
rungs on **`ccir_moderate` at every one of the 15 grid points, 256 blocks/cell, three arms on
shared audio** (C re-run, A = select, F = fallback: 135 cells × 3 arms); AWGN complete for rungs
0/1/2 (rung 3 at −2…+6 only; rungs 4–8 not run); **`good` not run** (one cell). The emitted
module `arq/fer_surface_chain_aligned.py` carries the 9 `moderate` rows and the 3 complete AWGN
rows; a row with a missing cell is not emitted. The `good` column and the rest of AWGN are the
same command re-run (`--rungs coherent --channels good,awgn --arms C,A,F`; every cell already in
`results/surface_through_chain.jsonl` is skipped).

**F0 holds everywhere it can be checked.** Every re-run chain cell — all 135 on `moderate`, all
50 on AWGN — reproduces `arq/fer_surface_chain.py`'s emitted FER to the digit, so the paired
statistics below are against the published chain column itself. On AWGN, F is byte-identical
to C on every block from +8 dB up on rungs 0/1/2 (F0's second half); the selector picks lead 0
on 95–96% of AWGN blocks and its leads cost nothing (A ≡ C ≡ F at 0.000 pooled).

### Per rung, `ccir_moderate`, pooled +18…+26 dB (1280 blocks/arm) against the genie reference

`genie` is the shipped surface row where the rung has one, the baseband arm B for rung 8. `gap
closed` = (C − F) / (C − genie). `first ≤ 0.10` is the lowest grid SNR at which the arm reads
FER ≤ 0.10. `F vs C` is paired over the whole 15-point row, exact McNemar.

| rung | chain C | select A | **fallback F** | genie | gap closed | first ≤ 0.10: C / F | F vs C win/lose | p | cells F loses |
|---|---|---|---|---|---|---|---|---|---|
| 0 `turbo-good-16qam-r34` | 0.471 | 0.081 | **0.081** | 0.021 | **87%** | never / **+20** | 796/0 | 5e−240 | 0 |
| 1 `turbo-good-16qam-r35` | 0.446 | 0.045 | **0.045** | 0.014 | **93%** | never / **+16** | 867/0 | 2e−261 | 0 |
| 2 `turbo-good-16qam` | 0.359 | 0.037 | **0.037** | 0.002 | **90%** | never / **+14** | 867/0 | 2e−261 | 0 |
| 3 `turbo-good-8psk` | 0.325 | 0.066 | **0.066** | 0.000 | **80%** | never / **+10** | 829/0 | 6e−250 | 0 |
| 4 `turbo-good-qpsk` | 0.329 | 0.163 | **0.163** | 0.000 | 50% | never / **+6** | 716/0 | 6e−216 | 0 |
| 5 `turbo-16qam` | 0.404 | 0.094 | **0.094** | 0.001 | **77%** | never / **+14** | 848/0 | 1e−255 | 0 |
| 6 `turbo-8psk` | 0.355 | 0.140 | **0.140** | 0.001 | 61% | never / **+10** | 768/0 | 1e−231 | 0 |
| 7 `turbo-qpsk` | 0.386 | 0.227 | **0.227** | 0.000 | 41% | never / **+6** | 674/0 | 3e−203 | 0 |
| 8 `turbo-bpsk` (anchor) | 0.458 | 0.342 | **0.342** | 0.000 | 25% | never / **+4** | 662/0 | 1e−199 | 0 |

**F1 does not fire: across 135 cells and 34 560 paired blocks the fallback loses 0 blocks and
wins 7 027.** `select` and `fallback` are indistinguishable at 256 blocks (the same FER on every
row to four decimals). **F2 holds on rungs 0 and 4 for the gap** (87%, 50% — the 160-frame
harness read 55% and 64%; the pooled band differs) **and holds on rung 8 at +8/+12** (0.00 and
0.20 against the ≤ 0.15 bar pooled: 0.10 — met). **F3 fires as written**: rung 8's F row is
0.00 at +8 and 0.34–0.36 at +20…+26, so the second mechanism is real and is part B.

The full rows, F over C, `moderate`, −2…+26 in 2 dB steps:

| rung | F (fallback) | C (chain) |
|---|---|---|
| 0 | 1.00 1.00 1.00 0.99 0.92 0.85 0.60 0.44 0.27 0.15 0.16 0.06 0.07 0.08 0.04 | 1.00 1.00 1.00 0.99 0.95 0.91 0.77 0.69 0.54 0.53 0.54 0.47 0.46 0.41 0.47 |
| 1 | 1.00 1.00 1.00 0.95 0.82 0.71 0.51 0.30 0.16 0.09 0.09 0.05 0.05 0.02 0.02 | 1.00 1.00 1.00 0.97 0.89 0.83 0.70 0.57 0.48 0.50 0.52 0.45 0.45 0.42 0.39 |
| 2 | 1.00 0.99 0.94 0.82 0.54 0.42 0.20 0.11 0.03 0.03 0.04 0.02 0.04 0.05 0.03 | 1.00 1.00 0.96 0.88 0.73 0.61 0.48 0.41 0.36 0.41 0.40 0.38 0.34 0.32 0.35 |
| 3 | 0.96 0.90 0.72 0.55 0.27 0.14 0.06 0.05 0.05 0.06 0.04 0.05 0.07 0.07 0.11 | 0.97 0.92 0.79 0.66 0.51 0.45 0.34 0.34 0.36 0.38 0.34 0.35 0.29 0.34 0.31 |
| 4 | 0.79 0.56 0.35 0.17 0.07 0.04 0.02 0.07 0.08 0.09 0.18 0.16 0.16 0.18 0.14 | 0.86 0.66 0.59 0.39 0.34 0.27 0.29 0.25 0.29 0.27 0.36 0.32 0.33 0.30 0.34 |
| 5 | 0.99 0.98 0.93 0.76 0.57 0.32 0.18 0.10 0.08 0.07 0.09 0.14 0.06 0.09 0.09 | 0.99 0.99 0.94 0.85 0.70 0.57 0.49 0.45 0.41 0.36 0.41 0.44 0.42 0.37 0.38 |
| 6 | 0.97 0.89 0.73 0.51 0.23 0.14 0.06 0.07 0.05 0.08 0.15 0.13 0.14 0.16 0.12 | 0.98 0.93 0.83 0.68 0.51 0.40 0.40 0.31 0.34 0.28 0.37 0.35 0.38 0.32 0.36 |
| 7 | 0.76 0.53 0.28 0.15 0.07 0.03 0.02 0.10 0.11 0.18 0.21 0.20 0.25 0.24 0.23 | 0.82 0.64 0.55 0.37 0.33 0.24 0.24 0.24 0.32 0.31 0.38 0.36 0.40 0.37 0.43 |
| 8 | 0.38 0.19 0.10 0.04 0.02 0.00 0.03 0.20 0.23 0.31 0.32 0.34 0.34 0.35 0.36 | 0.62 0.46 0.40 0.25 0.26 0.22 0.20 0.32 0.36 0.42 0.46 0.49 0.42 0.45 0.46 |

Two shapes, and they sort by frame length rather than by constellation. The 16-QAM / 8-PSK rungs
(0/1/2/3/5/6, the short frames) come down to 0.02–0.12 and stay there; the BPSK / QPSK rungs
(4/7/8, frames of 1.2–2.0 s) reach 0.00–0.02 near +6…+10 and **climb back** to 0.14 / 0.23 /
0.36 by +26 dB. That climb is the gate defect of part B — a longer key-down gives a 0.5 Hz fade
more time to put the preamble 3 dB under the frame's energy peak — and it is why the gap-closed
column runs from 93% on rung 1 down to 25% on the anchor. Selector leads on `moderate`, all
rungs: lead 0 on 47–50% of blocks, lead 2 on 42–45%, the rest 1/3/4 — the late-anchor fraction
the genie ladder measured, read off the channel estimate.

**What this column does not carry:** `good` (not run) and AWGN for rungs 3–8 (not run); the
per-acquisition shape (part C: a single-frame FER on this channel is now almost entirely a burst
erasure probability); and any real-path evidence — the KiwiSDR corpus holds no coherent decode
to re-run through the switch, which the alignment doc already lists as the default gate's
missing half.

## B. The anchor's rising floor is a mis-acquisition, not a late anchor

`run_anchor_rising_floor.py --leg main`: rung 8, `ccir_moderate`, the chain's own frames
(same seeds, same 3× window, same 8 Hz dial), 96 frames per SNR, every arm on one received
array. FER (fails), the rise, and the paired count against `shipped`:

| arm | +4 | +8 | +12 | +16 | +20 | +26 | rise | vs shipped w/l |
|---|---|---|---|---|---|---|---|---|
| shipped (`RungLink(8)`) | 0.188 | 0.323 | 0.354 | 0.417 | 0.427 | 0.479 | **+0.130** | — |
| mirror (reconstruction, nothing changed) | 0.188 | 0.323 | 0.354 | 0.417 | 0.427 | 0.479 | +0.130 | 0/0 |
| + true noise variance | 0.177 | 0.312 | 0.354 | 0.417 | 0.427 | 0.479 | +0.141 | 2/0 |
| + tracker off | 0.177 | 0.323 | 0.365 | 0.427 | 0.427 | 0.490 | +0.135 | 1/3 |
| + true frame start (`genie_timing`) | 0.031 | 0.000 | 0.125 | 0.177 | 0.156 | 0.208 | **+0.182** | 143/0 |
| + true CFO (`genie_cfo`) | 0.010 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | **+0.000** | 209/0 |
| + genie channel taps | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | +0.000 | 210/0 |
| `cfo_only` (shipped timing, true CFO) | 0.177 | 0.312 | 0.354 | 0.417 | 0.427 | 0.479 | +0.141 | 2/0 |
| `timing_only` (true start, shipped variance) | 0.031 | 0.000 | 0.125 | 0.177 | 0.156 | 0.208 | +0.182 | 143/0 |
| `fixed2` (`tap_lead=2`) | 0.031 | 0.000 | 0.198 | 0.302 | 0.281 | 0.396 | +0.339 | 94/0 |
| `select4` / `fallback4` | 0.042 | 0.000 | 0.219 | 0.302 | 0.281 | 0.406 | +0.344 | 90/0 |
| `select5` / `fallback5` (the largest lead 6 taps allow) | 0.052 | 0.000 | 0.219 | 0.302 | 0.281 | 0.406 | +0.344 | 89/0 |

**The written prediction was wrong.** The true noise variance moves two frames of 576; the
tracker moves nothing (1/3 discordant, p = 0.62); the decision-directed channel estimate adds
nothing over the true CFO. The rise is removed only when **both the frame start and the CFO are
handed in** — `genie_timing` alone still climbs 0.000 → 0.208, `cfo_only` alone does nothing —
and every adaptive-lead arm, at 4 or at the maximum 5, reads the same 0.28–0.41 above +12 dB.
So the mechanism lives in the acquisition front end, before any equalizer or lead can act.

What the acquisition did on those frames says which stage. Timing error of the shipped
acquisition against the true frame start, in symbols (2000 Bd), by SNR — the +2 column is the
known late anchor on the echo; the last column is something else:

| SNR@4k | 0 | +2 (the echo) | **gross: 372…2792 symbols late** | shipped fails at 0 / +2 / gross |
|---|---|---|---|---|
| +4 | 44 | 49 | 3 (one early by 109) | 0 / 15 / 3 |
| +8 | 42 | 54 | **0** | 0 / 31 / 0 |
| +12 | 34 | 43 | **19** | 0 / 15 / 19 |
| +16 | 38 | 29 | **29** | 0 / 11 / 29 |
| +20 | 37 | 32 | **27** | 0 / 14 / 27 |
| +26 | 28 | 30 | **38** | 0 / 8 / 38 |

Every grossly mis-acquired frame fails in every arm that shares the shipped front end (100%:
shipped, `fixed2`, `select4`, `select5`), and every one of them decodes under `genie_cfo`. Their
fine-CFO estimate is off by a median 1.9–6.2 Hz (against 0.07–0.13 Hz on the correctly anchored
frames, and 0 of 264 well-anchored frames off by more than 1 Hz), which is why `genie_timing`
alone does not rescue them: the fine CFO is refined *at* the recovered frame start
(`_gate_and_acquire` runs `_complete_acquire` and then `_refine_cfo`), so a start hundreds of
symbols into the payload hands the refinement wrong known symbols and the CFO it returns is
garbage. Timing first, CFO as its consequence. The +2 frames, by contrast, are exactly what the
alignment was built for: `select4` decodes 48/49, 54/54, 41/43, 29/29, 32/32 and 29/30 of them
where shipped decodes 34, 23, 28, 18, 18 and 22.

The fraction of frames the coarse stage mis-places is **0/96 at +8 dB and 20–40% from +12 dB
up**, and it never happens on AWGN (the chain's AWGN column is 0.000 at every SNR). An
SNR-rising, fade-requiring failure of the coarse Schmidl-Cox stage points at one line of
`modem.acquisition.estimate_cfo_timing`: the energy gate zeros the timing metric wherever the
sliding energy `R` is below `bar`, and `bar = 0.5·median(R)` **unless** `median(R) < 0.02·max(R)`,
when it becomes `0.5·max(R)`. That branch is written for a digitally silent recording (its own
comment: "median ≈ 0"). A listen window that is two-thirds noise floor at +15 dB@4k also
satisfies it — `median(R)` *is* the floor, and the floor is below 2% of the frame's peak energy
(measured: median(R)/max(R) = 0.0048 at +20 dB). Once on that branch a fading preamble only has
to sit more than 3 dB below its own frame's energy peak to be zeroed, and the argmax lands in
the payload. AWGN has no dip, so it is never gated; +8 dB keeps the median branch, so it is
never gated; from +12 up the branch flips on more frames and the fade supplies the dip.

### The counterfactual: hold the bar median-relative (`--leg gate`)

Same frames, five arms; `gate_med` is the shipped receiver with the coarse detector's bar held
at `0.5·median(R)` (a harness-local copy of `estimate_cfo_timing`, one line different — no
modem default was touched), `gate_med_fb4` is that plus the fallback alignment. Per SNR: FER
(fails), how many frames took the max-relative branch, how many had their preamble gated, how
many were grossly mis-acquired (> 10 symbols), and the overlap the prediction rests on.

| chan | SNR | shipped | gate_med | fallback4 | **gate_med + fb4** | genie_cfo | max branch | preamble gated | gross | gross ∧ gated | gross ∧ ¬gated | gated ∧ ¬gross | gross under median bar |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| moderate | +8 | 0.323 (31) | 0.323 (31) | 0.000 | **0.000** | 0.000 | 1/96 | 0 | 0 | 0 | 0 | 0 | 0 |
| moderate | +12 | 0.354 (34) | 0.198 (19) | 0.219 | **0.021 (2)** | 0.000 | 41/96 | 20 | 19 | 19 | 0 | 1 | 0 |
| moderate | +16 | 0.417 (40) | 0.167 (16) | 0.302 | **0.010 (1)** | 0.000 | 90/96 | 35 | 29 | 29 | 0 | 6 | 0 |
| moderate | +20 | 0.427 (41) | 0.177 (17) | 0.281 | **0.000 (0)** | 0.000 | 96/96 | 31 | 27 | 27 | 0 | 4 | 0 |
| moderate | +26 | 0.479 (46) | 0.396 (38) | 0.406 | **0.281 (27)** | 0.000 | 96/96 | 42 | 38 | 38 | 0 | 4 | **26** |
| good | +20 | 0.104 (5) | 0.021 (1) | 0.104 | 0.021 (1) | 0.000 | 45/48 | 5 | 5 | 5 | 0 | 0 | 1 |
| awgn | +20 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 48/48 | 0 | 0 | 0 | 0 | 0 | 0 |
| awgn | +26 | 0.000 | **0.458 (22)** | 0.000 | **0.458 (22)** | 0.000 | 48/48 | 0 | 0 | 0 | 0 | 0 | **22** |

median(R)/max(R), median over frames, `moderate`: 0.057 at +8, 0.021 at +12, 0.010 at +16,
0.0043 at +20, 0.0010 at +26 — it crosses the 0.02 switch between +8 and +16, which is exactly
where the gross errors switch on.

**Predictions (1) and (2) hold without exception: 113 of 113 grossly mis-acquired frames on
`moderate` are frames whose preamble the max-relative bar zeroed, 0 are not, and 0 frames on
the median branch are gross.** The 4–6 gated-but-not-gross frames per SNR are the ones where
the fine-timing window around a mis-placed coarse estimate happened to still cover the
preamble. (4) holds at +20. (3) holds at +12…+20 — the gross errors go to 0 and `gate_med +
fallback4` reads 0.021 / 0.010 / 0.000, below the ≤ 0.05 bar — **and fails at +26 dB, on both
channels**: the median-relative bar itself mis-acquires 26/96 frames on `moderate` and
**22/48 on AWGN where the shipped bar is clean**. Where those land tells what they are: every
one is at **+2888 symbols**, the burst's own end (n = 2904 turbo symbols, one `ls` lag before
it) — the 0/0 self-correlation peak of the keying edge, the case the max-relative branch was
written for. The shipped bar's errors, by contrast, are spread through the payload (interior
quartiles 1210–2531 symbols): a gated preamble and an argmax on random data.

So one line carries two opposite failures. `0.5·max(R)` gates any preamble more than 3 dB below
its own frame's energy peak, which a fade supplies on 20–40% of frames from +12 dB up;
`0.5·median(R)` is below the keying edge's partial-window energy once the floor is ~30 dB
down and admits the edge peak. The shipped branch condition (`median < 0.02·max`) does not
separate a digitally silent recording from a clean high-SNR window — both have a median far
below the peak — so it picks the wrong bar for exactly the windows a strong signal produces.

### Is there a single bar that clears both? (`--leg gatek`)

The bar held at `k·median(R)` with the max-relative branch removed, k swept, 48 frames per
cell, the fallback alignment on top of each. Prediction written first: the edge peak needs
k ≳ 4 and a faded preamble survives to k ~ 8–16, so a k in 4…16 should clear both; disjoint
ranges would mean "no single k". Cells are FER, with the count of grossly mis-acquired frames
in brackets for the bare arm.

| chan | SNR | shipped | fallback4 | k=0.5 | +fb4 | k=2 | +fb4 | **k=4** | **+fb4** | **k=8** | **+fb4** | k=16 | +fb4 | k=32 | +fb4 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| moderate | +12 | 0.354 (11) | 0.271 | 0.188 (0) | 0.042 | 0.188 (0) | 0.042 | 0.208 (1) | **0.062** | 0.208 (1) | **0.062** | 0.375 (13) | 0.292 | 0.688 (31) | 0.667 |
| moderate | +20 | 0.479 (14) | 0.292 | 0.208 (0) | 0.000 | 0.208 (0) | 0.000 | 0.208 (0) | **0.000** | 0.208 (0) | **0.000** | 0.208 (0) | 0.000 | 0.271 (3) | 0.062 |
| moderate | +26 | 0.562 (22) | 0.458 | 0.438 (15) | 0.312 | 0.375 (12) | 0.250 | 0.208 (1) | **0.021** | 0.208 (0) | **0.000** | 0.208 (0) | 0.000 | 0.208 (0) | 0.000 |
| awgn | +20 | 0.000 | 0.000 | 0.000 (0) | 0.000 | 0.000 (0) | 0.000 | 0.000 (0) | 0.000 | 0.000 (0) | 0.000 | 0.000 (0) | 0.000 | 0.000 (0) | 0.000 |
| awgn | +26 | 0.000 | 0.000 | 0.458 (22) | 0.458 | 0.438 (21) | 0.438 | 0.000 (0) | **0.000** | 0.000 (0) | **0.000** | 0.000 (0) | 0.000 | 0.000 (0) | 0.000 |

**The ranges overlap, at k = 4…8, and the prediction's shape held** (its upper end was too
generous: 16 already gates 13 of 48 preambles at +12 dB, where the floor is only 12 dB below
the frame). Over the three `moderate` cells the shipped bar mis-acquires 47 of 144 frames,
k = 4 mis-acquires 2 and k = 8 mis-acquires 1, and both are clean on AWGN at +26 where
k ≤ 2 admits the edge peak on ~45% of frames. With the fallback alignment on top, rung 8 at
k = 8 reads **0.062 / 0.000 / 0.000 at +12 / +20 / +26** against the shipped chain's
0.354 / 0.479 / 0.562 and the aligned-only 0.271 / 0.292 / 0.458 — the rise with SNR is gone,
and the residual at +12 is three frames of 48, the two-symbol late anchors the fallback did not
convert plus one preamble more than 6 dB under its frame's floor-relative bar.

**So the anchor's second mechanism is a defect with a one-line fix that this document does
not make.** The line is `bar = 0.5 * rmed if rmed > 0.02 * rmax else 0.5 * rmax` in
`modem.acquisition.estimate_cfo_timing`; a `k·median(R)` bar with k in 4…8, keeping the
max-relative branch only for a genuinely silent window (`median(R) == 0`), clears both failure
modes on every cell measured here. It is not made because (a) the acquisition front end is on
every coherent decode in the 63-session on-air corpus and its current behaviour is what those
decodes were made with, (b) this sweep is one rung, two channels and 48 frames per cell,
(c) the impulsive-noise case the median branch was written for (`"one ~50 ms static crash
vetoed the whole window"`) has not been re-run at k = 4…8, and (d) the fix changes which
frames the station acquires, i.e. what the whole chain surface reads — CLAUDE.md's rule is
that a defect fix restores existing intent without a gate, and the intent here ("kill the 0/0
edge peak, spare a floor-level preamble") is restored by the fix, but the blast radius is the
surface, so it should land with the surface regeneration, not before it.

## C. The burst shape with the alignment on

`run_chain_burst_structure.py --arms shipped,select,fallback`, 8 frames per key-down, 48 bursts
per point, `ccir_moderate`, every arm on the same burst audio. The `shipped` arm reproduces all
four honest-pricing histograms exactly.

| rung | SNR | arm | per-frame FER | P(0/8) | P(8/8) | FER of frames 2–8 given frame 1 | 0/8 + 8/8 | histogram 0…8 |
|---|---|---|---|---|---|---|---|---|
| 8 | +10 | shipped | 0.477 | 0.38 | 0.38 | 0.173 | 0.75 | 18, 0, 1, 2, 0, 6, 2, 1, 18 |
| 8 | +10 | **fallback** | 0.357 | 0.35 | 0.62 | **0.005** | **0.98** | 17, 0, 0, 0, 0, 0, 0, 1, 30 |
| 8 | +20 | shipped | 0.727 | 0.65 | 0.19 | 0.219 | 0.83 | 31, 0, 2, 1, 2, 1, 1, 1, 9 |
| 8 | +20 | **fallback** | 0.646 | 0.65 | 0.35 | **0.000** | **1.00** | 31, 0, 0, 0, 0, 0, 0, 0, 17 |
| 4 | +10 | shipped | 0.443 | 0.21 | 0.40 | 0.240 | 0.60 | 10, 2, 6, 4, 3, 1, 2, 1, 19 |
| 4 | +10 | **fallback** | 0.146 | 0.12 | 0.77 | **0.024** | **0.90** | 6, 0, 0, 0, 0, 1, 1, 3, 37 |
| 4 | +20 | shipped | 0.716 | 0.52 | 0.19 | 0.365 | 0.71 | 25, 3, 3, 5, 2, 1, 0, 0, 9 |
| 4 | +20 | **fallback** | 0.492 | 0.48 | 0.44 | **0.024** | **0.92** | 23, 0, 0, 0, 0, 0, 1, 3, 21 |

`select` and `fallback` are identical on every burst. Paired: frames won 46 / 31 / 114 / 86,
lost 0 / 0 / 0 / 0; whole bursts rescued from 0/8 only 1 / 0 / 4 / 2.

**Falsifier (a) fires and (b) holds, and together they say what B says from the other side.**
The alignment empties the *inside* of the burst — the conditional per-frame FER behind a
decoded first frame goes from 0.17–0.37 to 0.00–0.02, and 90–100% of bursts become
all-or-nothing — while the fraction of bursts that lose every frame barely moves (0.38 → 0.35,
0.65 → 0.65, 0.21 → 0.12, 0.52 → 0.48). The whole-burst losses are the mis-acquired
key-downs of part B; the late-by-an-echo anchor cost frames within acquired bursts, and that
is the part the lead fixes. With the alignment on, a coherent burst on this channel is a clean
per-acquisition erasure: `p_burst(SNR)` of 0.12–0.65 (still rising with SNR, for B's reason) and
essentially nothing behind it. That is a simpler controller world than the two-number price
the honest-pricing doc proposed — but it is a *worse* one for a long burst at high SNR until
the gate is fixed, because a longer key-down gives the fade more time to put the preamble
3 dB below the peak.

## Recommendation

**1. Is the aligned chain column the right pricing for re-running the WS-C gates? Not yet, and
not for the reason the honest-pricing doc gave.** It is the right *receiver* to price on — the
gate that decides the alignment default is the one decision that moves the whole coherent band
by 0.3–0.4 FER at every SNR, and pricing the controller on a receiver the station does not run
would repeat the surface's own error in the other direction. But the column as it stands is
(a) `moderate` only, (b) on the anchor and the QPSK rungs still carrying a 0.14–0.36 floor at
+16…+26 that part B shows is a **defect in the coarse acquisition, not the channel** — one
line in `estimate_cfo_timing`, with a measured one-line fix (k = 4…8) that takes rung 8 to
0.062 / 0.000 / 0.000 at +12 / +20 / +26 with the alignment on — and (c) single-frame; part C
shows that with the alignment on the honest shape is a per-burst erasure `p_burst(SNR)` with
~nothing behind it. The pricing to re-run the WS-C gates on is the chain column with **both**
the alignment and the gate fix, as `p_burst` — regenerated by the same harness once the two
decisions are taken, which is one command. Running the S2 / anchor-pin / short-control matrix on
this column first would price them on a receiver defect that is about to be removed.

**2. Does this make the alignment default gate stronger or weaker? Stronger, on three counts,
and it adds a precondition.** Stronger: the win generalises from three rungs at 160 frames to
all nine at 256 blocks with 0 lost blocks in 34 560 pairs and every rung reaching FER ≤ 0.10
through the chain where none did; the mechanism attribution survives an independent genie
ladder (the +2 frames are exactly the ones `select4` converts, 233 of 237 across the SNRs);
and the CPU objection was already measured away. Weaker on nothing measured here. The
precondition: **the alignment does not fix the anchor's high-SNR floor and was never going
to** — 25% of rung 8's gap and 41% of rung 7's is what it reaches, the rest is the gate
defect. Taking the alignment default alone leaves the cold-start rung on a 0.3 floor above
+12 dB on a fading path; taking it with the gate fix leaves ~0.02–0.06. The two should go
through one gate and one surface regeneration.

**3. The defect fix itself.** `bar = k·median(R)`, k in 4…8, the max-relative branch kept only
for `median(R) == 0`. Measured clean on rung 8 / `moderate` / +12…+26 and AWGN +20/+26 at 48
frames; NOT measured on the other rungs, on `poor`/`flutter`, under impulsive noise (the case
the median branch exists for), or on a real capture. It is filed as a defect with its
counterfactual rather than merged, for the blast-radius reason in part B.

**Evidence classes, restated:** every number `passband-sim`; the on-air corpus was not touched
and holds no coherent-rung capture this can be re-run on. Nothing shipped moved: no default, no
ladder entry, no wire byte, no CLAUDE.md line.
