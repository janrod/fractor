# PRD — "Speed at the Floor"

**Status:** Proposed (research track). Owner: TBD. Created after the deep-floor
characterization that reached error-free −30 dB @ 4 kHz on 10 Hz flutter
(docs/archive/floor_mode_rethink.md).

**One-line:** Increase the *throughput* of the non-coherent floor mode at a fixed
deep SNR@4kHz — i.e. push the operating point up toward the Shannon frontier —
without giving up the CSI-free robustness that makes the floor reachable at all.

---

## 1. Problem statement

The floor mode reaches remarkable *depth* — error-free −28/−29/−30 dB @ 4 kHz on
fast fading — but only by trading **rate down** (more interleaved repetition). At the
floor it runs ~100× below Shannon capacity:

| SNR@4k | Shannon C (4 kHz AWGN) | floor-mode rate | gap | floor-mode Eb/N0 |
|---|---|---|---|---|
| −20 dB | 57 bps | 3.0 bps | 19× | +11 dB |
| −28 dB | 9.1 bps | 0.15 bps | 61× | +16 dB |
| −30 dB | 5.8 bps | 0.06 bps | ~100× | +18 dB |

Shannon's ultimate limit is Eb/N0 = −1.59 dB; the floor mode operates at +11…+18 dB.
**The question this PRD scopes: how much of that ~20 dB of Eb/N0 headroom can we
convert into throughput at the floor, and how?**

Why it matters: the floor mode is the fallback that keeps a link alive on the worst
HF paths. Every dB of efficiency reclaimed there is either more payload per minute at
the same conditions, or the same payload at a deeper SNR — directly widening the
envelope where the radio is usable. The number that ultimately matters for a
user-facing product is *net delivered bits per minute on a bad path*, and the floor
mode is where that number is smallest today.

## M1 RESULT (measured) — the floor is non-coherent-*modulation*-limited

`scripts/run_floor_diversity_diagnostic.py`, K=15 conv + BFSK + repetition, 8.8 ms,
real dB@4kHz. Three decisive measurements:

1. **Fading costs only ≈2 dB.** Error-free floor: **AWGN −30 dB vs 10 Hz flutter
   −28 dB** (R=40). Fully-interleaved fast fading is nearly free — the long-burst
   interleaving already extracts near-full diversity. **The floor is NOT
   diversity-limited.**
2. **Non-coherent combining loses ≈1 dB per doubling.** AWGN floor vs repetition:
   **R=20 → −28, R=40 → −30, R=80 → −32 = exactly 2 dB/doubling**, against the
   **3 dB/doubling** an ideal (coherent) combiner gives. The 1 dB/doubling shortfall is
   the square-law combining loss of many low-per-symbol-SNR non-coherent looks.
3. **≈16 dB from AWGN capacity.** At 0.15 bps the AWGN Shannon floor is Eb/N0 = −1.59 dB
   → −46 dB SNR@4kHz; our AWGN floor is −30. That 16 dB is the non-coherent BFSK
   waveform + combining — not the code (LDPC-1/2 and K=15 conv are within ~1 dB of each
   other and near the rate-1/2 AWGN capacity).

**Verdict on Approach A (a diversity-efficient low-rate code): limited headroom, ~1–2 dB
— NOT the throughput lever.** A better low-rate code still runs on the same
non-coherent BFSK LLRs, so it inherits both the combining loss and the non-coherent
detection penalty; it can only improve the code's own contribution, which is already
small. Do **not** build a low-rate LDPC/turbo for the floor expecting a big win.

**Redirect.** The dominant loss is the non-coherent modulation + combining, which is
intrinsic to CSI-free operation. The remaining levers, in headroom order:
- **Coherent detection** — recovers the 2-vs-3 dB/doubling combining loss *and* the
  non-coherent detection penalty (several dB, the biggest prize), but needs the CSI
  bootstrap (§6) — the project's known hard wall.
- **Per-symbol-SNR (baud) re-optimization — TESTED, CLOSED: baud≈12 is optimal on the
  real channel.** Lower baud raises per-symbol SNR and wins big on *AWGN* (matched
  0.15 bps: baud 3 floors −32 vs baud 12's −30), but **inverts on flutter** (baud 3 →
  −24, baud 6 → −26, baud 12 → −28): a longer symbol exceeds the ~100 ms flutter
  coherence time and takes an intra-symbol fading loss. The optimum is where symbol
  length ≈ coherence time — exactly baud 12, which mechanistically explains the doc's
  choice. **Lesson: this AWGN result was the opposite of the truth; the flutter test is
  load-bearing.** No baud headroom on the real channel.
- **Iterative non-coherent demod (Approach B)** — still worth its ~1 dB; unchanged.

So the floor mode is close to the practical limit of the CSI-free non-coherent
waveform; the real prize is coherence, and the honest small wins are baud + iteration.

## 2. Background — what is already settled

From docs/archive/floor_mode_rethink.md and this session's measurements (all on the real
passband audio chain, 10 Hz flutter / 8.8 ms, paired-seed N=48, Wilson CIs):

- **The waveform is non-coherent M-FSK** because coherent detection needs a channel
  estimate, and the CSI bootstrap collapses on fast fading at deep SNR
  (docs/archive/fast_fading_analysis.md §9). This is the reason the floor mode exists.
- **Depth comes from time diversity** (interleaved repetition over independent
  fades) plus a graceful-tail base code. The convolutional base code (K=15,
  d_free=18) beats LDPC-1/2 at the floor because its soft-Viterbi tail degrades
  gently where the LDPC waterfall cliffs.
- **Two throughput levers are already closed (negative results):**
  - *Higher-order M-FSK* — re-tested with K=15: M=2 is optimal at the floor; M=4
    needs more redundancy (0.12 vs 0.15 bps at −28), M=8 fails. The deep-SNR
    noise-bin penalty (max/full-log metric over M−1 noise-only bins whose mean grows
    with M) overwhelms the log₂M gain.
  - *Per-symbol frequency hopping / wider tone spacing* — trims the FER tail but does
    not move the error-free floor (the long burst already time-decorrelates).
- **The coherent turbo mode is the high-speed path where CSI is available** — near
  capacity (~700 bps at ~+0.8 dB SNR@4k). It is *not* a floor-mode option on fast
  fading; that is precisely the split the hybrid architecture encodes.

So this PRD is about the **non-coherent, CSI-free** regime specifically. Anything
that silently reintroduces a channel-estimate dependency is out of scope unless it
also solves the bootstrap wall (a separate, larger problem — see §6).

## 3. Goals & success metrics

**Primary metric:** error-free (FER ≤ 0.01, i.e. 0/48 at N=48 or better) **info bps
at a fixed SNR@4kHz on 10 Hz flutter / 8.8 ms**, measured through the real passband
audio chain. Baseline to beat, at −28 dB: **0.15 bps** (K=15, M=2, R=40).

**Success tiers** (at −28 dB, error-free, on the audio chain):
- *Minimum:* ≥ 0.30 bps (2× baseline) — one clear efficiency lever landed.
- *Target:* ≥ 0.6 bps (4× baseline, ~4 dB of the Eb/N0 gap reclaimed).
- *Stretch:* ≥ 1.5 bps (10× baseline) — within ~10 dB of Shannon at the floor.

**Guardrails (must hold while chasing throughput):**
- No regression of the error-free *depth* ladder (−28/−29/−30 at their current rates).
- Verified on the **real passband audio chain**, not just complex-baseband symbol sim
  (this has been the robustness discipline throughout and is non-negotiable here).
- No dependence on genie CSI, genie timing, or a coherent channel estimate on fast
  fading (or, if it uses one, it must carry its own bootstrap and be shown to work
  without a genie — see §6).
- Decoder must stay tractable on a Raspberry Pi 4 (design.md Phase 3 target): bounded,
  predictable compute — a hard constraint on any sequential-decoding approach.

## 4. Non-goals

- Beating PACTOR-4 on *throughput* (that is the coherent mode's job, on good paths).
- Deeper *depth* (−31 and below) — that is the separate "how deep" axis, already
  mapped; this PRD holds depth fixed and moves rate.
- Interoperating with WSPR/JT/PACTOR — clean-sheet, per project charter.
- Real-time / C port — Phase 3; this is offline algorithm work that must merely stay
  *portable* to that target (guardrail above).

## 5. Approaches (ranked by expected value ÷ risk)

Each is a hypothesis with a concrete first experiment on the existing harness
(`scripts/run_conv_floor_sharpen.py` + `modem/conv_floor_link.py`).

### A. A diversity-efficient low-rate code instead of repetition *(DOWNGRADED by M1 — ~1–2 dB, see M1 RESULT above)*
**Hypothesis:** repetition-R is the *worst* rate-1/R code; at the floor we are past
the point where added repetition buys new independent fades, so the surplus is spent
as (inefficient) processing gain. A code that spends the same bandwidth as *coding
gain + diversity jointly* should hold the floor at a higher rate.
**Why it might work:** the K=13→K=15 step already showed the base code, not the
repetition, carries the deep tail. Pushing that idea: replace "conv-1/2 + repeat-R"
with a **native low-rate code** (a well-designed rate-1/8…1/16 LDPC, or a low-rate
convolutional/turbo code) whose Tanner-graph / trellis structure provides the
diversity directly.
**Why it might not:** on a fully-interleaved fading channel the achievable diversity
order is capped by the number of independent fades in the burst; if we are
diversity-limited (not coding-gain-limited), a better code buys little. The earlier
repeat-accumulate result (worse than LDPC+rep) is a caution.
**First experiment:** build a rate-1/8 LDPC (or reuse a punctured/extended structure)
and A/B it against K=15+rep at matched bps at −28. Instrument whether the floor is
diversity- or coding-gain-limited by sweeping burst length at fixed rate (does more
interleaving depth alone move it?).
**Est. upside:** 2–4× throughput if coding-gain-limited; ~0 if diversity-limited.

### B. Iterative (turbo) non-coherent demodulation *(medium value, low risk)*
**Hypothesis:** the current chain demodulates FSK LLRs *once*, then decodes. Feeding
decoder extrinsics back to re-weight the non-coherent energy metric (BICM-ID) can
recover the information lost in the one-shot max/full-log approximation.
**First experiment:** wrap `demodulate_llr` + the Viterbi/BP in an extrinsic loop
(2–4 iterations), measure the −28 dB error-free rate vs one-shot.
**Est. upside:** ~0.5–1.5 dB → ~1.2–1.4× throughput. Bounded, portable compute.

### C. Optimum high-K convolutional generators + sequential decoding *(depth lever,
partial speed)*
The random generator search caps at d_free=18 for K≥17. Optimum-distance-spectrum
tables (or a structured search) give d_free≥19; a K≈24–32 code with a **Fano/stack
sequential decoder** (WSPR's actual approach) reaches larger d_free at *bounded
memory*. Primarily deepens the floor at fixed rate — i.e. same depth at higher rate.
**Risk:** sequential decoding has *variable* complexity that blows up below the
computational cutoff rate — exactly our deep-SNR regime. Violates the Pi-4 bounded-
compute guardrail unless carefully capped (with a give-up → ARQ). Prototype the
complexity distribution before committing.

### D. Non-orthogonal / superposition signaling *(research, low priority)*
Pack more than log₂M bits into the tone burst via superposition or index modulation.
High complexity, uncertain on fading + non-coherent. Park unless A/B stall.

## 6. Key risk / the elephant — MEASURED, and it is a fundamental wall

The single biggest unlock is coherent operation. `scripts/run_coherence_prize_diagnostic.py`
measures its **genie ceiling** for this waveform (uncoded BFSK, R flat-Rayleigh looks/bit,
non-coherent square-law vs genie-coherent MRC, gap at BER 1e-3):

| R (repetition) | 8 | 20 | 40 | 96 |
|---|---|---|---|---|
| coherence prize (genie) | +4.0 dB | +4.8 dB | +6.0 dB | +7.2 dB |

So coherence is worth **~4–7 dB**, growing with R — it is precisely the non-coherent
combining loss (§M1) accumulating over the looks. Real and large.

**But it is fundamentally inaccessible in this regime.** A continuous pilot tone (the
natural per-symbol phase reference) was measured across power splits α: at R=40 it
**never beats non-coherent** until α=0.5, and even then by only +0.6 dB (α=0.1 → −1.5,
α=0.3 → −0.3). The reason is exact: at the deep per-symbol SNR the floor runs at
(~2 dB Es/N0 at the BER-1e-3 point), a *per-symbol* phase estimate is garbage, and
derotating by garbage is worse than not derotating.

The deeper reason it cannot be fixed by cleverness: **the interleaving that provides
the diversity to reach the floor makes the R looks independent fades, so their phases
carry no mutual information** — you cannot filter or predict one look's phase from the
others. **Diversity and coherent combining are in direct opposition for the floor
mode.** A block-coherent scheme (groups of consecutive symbols for a local phase
reference, interleaved across groups for diversity) could claw back maybe 1–2 dB by
trading diversity for local coherence, but it fights this tension and is bounded and
uncertain. This is the same wall as the turbo CSI bootstrap (docs/archive/fast_fading_analysis.md
§9), and it is *why* every deep-SNR HF mode (WSPR, JT, PACTOR-4 at −20) is non-coherent.

**Conclusion.** The non-coherent floor mode is at its **fundamental practical limit**.
The reachable levers (A–D, baud) are exhausted or bounded to ~1 dB; the 4–7 dB
coherence prize is real but gated by an information-theoretic wall, not an engineering
gap. The floor mode is not leaving dB on the table. This PRD's honest outcome (per §8's
second branch): the CSI-free non-coherent regime is within ~1 dB of what it can do, and
the remaining several dB require coherence, which the deep-SNR fading channel forbids
without a foothold no scheme has found.

## 7. Milestones

1. **M1 — Instrumentation:** a diversity-vs-coding-gain diagnostic (sweep burst
   length and interleaver depth at fixed rate) to classify what limits the −28 dB
   floor. One week of sim. *Gate: know whether Approach A can work before building a
   low-rate code.*
2. **M2 — Approach B (iterative demod):** low-risk, reuses everything. Land or refute
   ~1 dB. *Gate: any positive result is shippable throughput.*
3. **M3 — Approach A (low-rate code)** if M1 says coding-gain-limited. Build + audio
   A/B. *Gate: hits Minimum tier (≥0.30 bps @ −28).*
4. **M4 — Decision:** given M1–M3, decide whether Approach C (Fano) or the coherent
   bootstrap epic is worth opening. Explicit go/no-go with the user.

## 8. Definition of done

A configuration that delivers a **measured, audio-chain-verified, error-free ≥2×
throughput improvement at a fixed deep SNR@4kHz** over the K=15/M=2 baseline, with the
guardrails in §3 intact and reproducible from a committed script — or a documented,
evidence-backed finding that the CSI-free regime is within ~X dB of its own
(non-coherent, fading) capacity and the remaining gap requires the coherent bootstrap
epic. Either outcome closes the PRD; both are useful.

## Appendix — reproduce the baseline and the closed levers

```
# baseline error-free floor ladder (K=15, M=2)
python scripts/run_conv_floor_sharpen.py --conv k15_r12 --conv-only \
    --cells 40:-28 64:-29 96:-30
# M-FSK lever (closed: M>2 loses at the floor)
python scripts/run_conv_floor_sharpen.py --conv k15_r12 --conv-only --m 4 \
    --cells 40:-28 64:-28 96:-28
```
