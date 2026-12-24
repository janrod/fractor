# PRD — the channel estimate's tap window, and whether it should hold negative lags

**Status:** **Gate TAKEN 2026-09-22 — option A approved and BUILT (receiver-only, default
OFF); the §3 measurement programme has run.** Result: it passes the merge criterion
(+133/−2 paired, zero AWGN regressions) and does **not** support moving the default, which
is a separate gate and remains untaken. §5 carries the decision and the numbers.
Owner: approved 2026-09-22. Evidence class throughout: `passband-sim`.

**What this decides.** `TurboLink._dd_channel` and the QAM equivalent fit channel taps
`0 … n_taps−1` — strictly causal. This PRD asks whether they should instead fit
`−P … L−1−P` for some lead `P`. It is a **receiver-only** change, it touches **every
coherent rung**, and by `CLAUDE.md`'s design discipline it is a design change, not a defect
fix: a strictly causal fit is correct given its input, and widening the window adds
capability rather than restoring intent.

---

## 1. Research — what is measured, and what it costs today

### 1.1 The shipped ladder carries a fading error floor that no SNR clears

Residual FER on `ccir_moderate`, pooled over each rung's top SNR points, through
`arq.phy.RungLink`, against an AWGN control:

| rung | band | shipped | + true frame start | AWGN control | McNemar |
|---|---|---|---|---|---|
| 8 BPSK r1/2 | +8…+16 dB@4k | **0.238** | 0.056 | 0.000 | 0/29, p = 3.7e-09 |
| 4 QPSK r1/2 | +10…+18 | **0.219** | **0.000** | 0.000 | 0/35, p = 5.8e-11 |
| 0 16-QAM r3/4 | +28…+36 | **0.425** | **0.000** | 0.006 | 0/68, p = 6.8e-21 |

160 paired frames per arm. **Not one frame anywhere decodes for the shipped receiver and
fails for the genie** — a strict dominance, not a distributional shift.
`docs/bench_results/shipped_rung_genie_ladder_2026-09-22.md`.

**This was recorded in `CLAUDE.md` as physics** — the Rayleigh outage probability, "at
0.1 Hz a frame spans ~0.12 of a fade, so there is no time diversity within it". That
explanation is falsified: the loss is **absent at flat Rayleigh** (zero delay spread) and
**arrives at exactly one symbol** of it. Outage would appear in both.

### 1.2 The mechanism

Every CCIR profile in `channel_sim` is **two equal-power taps**. `OTALink._fine_timing`
takes the PN-correlation argmax, which lands on the *second* path about half the time and
anchors the frame **late**. The measured late anchor is the delay spread exactly:

| profile | second tap | symbols at 2000 Bd | measured median |
|---|---|---|---|
| `good` | 0.5 ms | 1.00 | 1.00–1.04 |
| `moderate` | 1.0 ms | 2.00 | 2.00 |
| `poor` | 2.0 ms | 4.00 | 4.00 |

The fit is causal, so an early anchor costs a tap while a late one asks for a negative lag
no tap represents. The tolerance is correspondingly one-sided, and measured:
**−4…−1 symbols is 32/32 at every rung; +1 symbol is 0/32 at every rung.**
The receiver is systematically biased into the one direction its own estimator cannot hold.

### 1.3 Two candidate fixes are already measured and **rejected**

* **A fixed 2-chip anchor lead.** Buys +0.55 dB at R=8 on `ccir_moderate`, then loses on the
  shipped ladder: rungs 0/4/8, both channels, dial 0 and +37 Hz, 36 points / 1152 paired
  frames — **2 identical, 111 won, 222 lost, net −111**, zero wins on any AWGN row, rung 0
  going 32/32 → 5/32 at +10 dB. It is a gain at a delay spread the receiver does not know it
  has. `docs/bench_results/timing_under_fading_2026-09-22.md`.
* **First-arrival anchoring** (α 0.5 / 0.7 / 0.85): buys nothing.

### 1.4 Resolution and span are *not* the lever — checked, because they were the obvious escape

The station has flown `--t2` (fractionally spaced) and `--taps 12` by owner gate since
2026-09-13, while the measurements above used `RungLink`'s symbol-spaced 6-tap defaults.
A T/2 equalizer is the textbook cure for a timing offset, so this had to be ruled out.
Re-measured independently, 32 paired frames/point, AWGN sanity 32/32 on every arm:

| rung | shipped defaults | **station `--t2 --taps 12`** | T/2 only | 12 taps only |
|---|---|---|---|---|
| 8 | 0.234 | **0.281** | 0.242 | 0.258 |
| 0 | 0.422 | **0.438** | 0.438 | 0.430 |

**The receiver the station actually flies has the floor too**, marginally worse. T/2 buys
sub-symbol resolution against a whole-symbol error, and both arms still fit `0 … n_taps−1`.
**Neither finer spacing nor more span helps when the window cannot go negative** — which is
what points at the window itself rather than at its resolution.

(These figures also reproduce §1.1's independently, from a separate implementation: 0.234
against 0.238 at rung 8, 0.422 against 0.425 at rung 0.)

### 1.5 Prior art — the baseline this would copy

A **centre-tapped** (or centre-referenced) equalizer is the settled answer in exactly this
family of modems: the reference tap sits inside the span so the equalizer can express both
pre-cursor and post-cursor energy, and acquisition is not required to find the first
arrival. MIL-STD-188-110 and STANAG 4285 single-carrier HF modems are built this way, and
`docs/reference/prior_art_arq.md` is the place to record the citation before this is gated.
PACTOR-4 states only "adaptive equalizer" (SCS manual §3.3) and publishes no structure.
VARA sidesteps it entirely — its 2.6 ms cyclic prefix absorbs any delay inside the guard,
which is OFDM's structural advantage here and one `design.md` §4 knowingly declined.

**So this is not an invention.** It is the standard structure, and we shipped the
non-standard one. That is the strongest argument for the change and it should be weighed
as such: the improvement over the baseline is *none* — we would be adopting the baseline.

---

## 2. Solution, on paper

Fit taps over `−P … L−1−P` instead of `0 … L−1`, for a lead `P` and total span `L`
unchanged, so the estimator can represent a channel whose energy arrives before the anchor.
Equivalently: keep the causal fit and move the *reference* tap `P` samples into the span.

**Three sub-options, in increasing order of what they disturb:**

* **A — fixed `P`, receiver-only, default off.** One new field with the same shape as
  `frac_spaced`/`excise`/`n_taps`: a switch the operator can set at one end, safe because
  it changes no transmitted signal. Cheapest to gate, and it gives an A/B on real hardware.
* **B — fixed `P`, receiver-only, default on.** Same code, a default change, which is a
  second and separate gate — and the one that moves every published fading number.
* **C — `P` chosen per frame** from the acquisition's own correlation profile. Strictly
  better in principle and strictly harder to review; it makes the receiver's behaviour
  data-dependent in a way the current failure mode is not.

**Recommendation: A first**, because it is the only one that can be measured on the bench
pair against the shipped receiver without committing anything, and because §1.3 shows this
family of change can look good in sim and lose through the chain.

### 2.1 Cost side

* **It spends span.** `n_taps` is 6 on the shipped rungs; a lead of `P` leaves `L−P` taps
  for post-cursor energy, and a real 8.8 ms delay spread wants those. `--taps 12` exists and
  is the station default, which softens this but does not remove it — and the ladder's own
  `n_taps=6` is unchanged, so sims and the published corpus would diverge from the station
  unless that moves too (it is a separate gate, untaken since 2026-09-13).
* **It touches every coherent rung**, so every fading FER number in the corpus is affected.
* **No wire change, no new failure mode on the air** — a receiver-only change interoperates
  with an unchanged far end by construction, which is what makes A cheap.

### 2.2 What it forecloses

Little structurally. But note that a *correct* estimator removes the pressure to fix
acquisition, and §1.2's late anchor is itself a defect — resolving the argmax onto the
first arrival would remain worth doing, and this change would make it invisible rather than
unnecessary.

---

## 3. Review, adversarially — the measurements that would prove this wrong

1. **The shipped-ladder A/B, and it is the one that killed the fixed lead.** Rungs 0/4/8
   through `RungLink`, `awgn` and `ccir_moderate`, dial 0 and +37 Hz, ≥32 paired frames per
   point. **A net win requires zero AWGN regressions** — the fixed lead failed exactly here
   (0 wins on any AWGN row), and any change that pays only when a second tap exists will
   fail the same way.
2. **The delay-spread sweep.** 0 (flat Rayleigh), 0.25, 0.5, 1, 2 ms. The change must not
   lose at zero delay spread, where there is no pre-cursor energy to catch and the lead is
   pure cost.
3. **Span interaction.** At `n_taps` 6 and 12. If the gain exists only at 12, the honest
   statement is that this is a span change wearing an alignment change's clothes.
4. **Real captures.** `docs/bench_results/two_station_bench/` and the SDR captures of the
   IC-7300's own transmission already exist, and they are the only arm here that is not
   Watterson. A sim-only win on a two-equal-tap model is weak evidence precisely because
   §1.2 shows the defect is *about* that model's structure.
5. **The corpus re-measure.** If A is adopted and later defaulted on, the FER surface,
   `expected_fer` and the OLLA clamp all move (§4) and must be regenerated in one run, not
   patched.

**If it does not win item 1 with zero AWGN regressions, it should not merge**, on the same
evidence standard that rejected the fixed lead.

---

## 4. What is downstream, and why this blocks WS-C

The surface's fading columns, `arq.fer_surface.expected_fer`, the OLLA 0.0703 clamp, and
rung 0's `goodput_only` "no error-free floor at any SNR measured" are **all measured on the
receiver characterised in §1.1**. They are describing this defect, not the ionosphere.

**Consequence for sequencing: do not regenerate the FER surface before this gate is
decided.** A regeneration now re-measures the defect at higher fidelity and bakes it into
the table rate control selects on for another cycle. `CLAUDE.md` MASTER PLAN item 3 says the
surface is regenerated **once**; this decides what receiver it is regenerated against.

---

## 5. The decision — TAKEN 2026-09-22

**GO on option A: build it receiver-only, DEFAULT OFF, then run the §3 measurement
programme.** Owner decision, 2026-09-22. Options B (default on) and C (per-frame `P`) were
not taken and are not foreclosed.

Built on branch `ws-p/tap-lead-option-a`: a `tap_lead` field on both turbo config families,
plumbed exactly like `frac_spaced`/`excise`/`n_taps` (`AdaptiveLink(tap_lead=)` →
`RungLink(tap_lead=)` → `replace(cfg, tap_lead=…)`), `station_v0_03 --tap-lead P` at the end
of it, a `reachability.py` row (`opt_in`), and `modem/tests/test_tap_lead.py` pinning that
lead 0 is byte-identical. `DEFAULT_LADDER` is still 19 rungs, every `turbo_config.tap_lead`
is 0, and `AdaptiveLink`'s constructor default is `None`. Two lines are the change: the
estimator's regressor runs over `range(-P, L-P)`, and the equalizer's desired-symbol column
moves from `nw` to `nw + P` with its soft-IC reconstruction shifted by `P`. The estimators
that do not implement it (Wiener/BEM/Kalman, and `auto_taps`) **refuse** a lead rather than
half-applying the indexing contract.

### The measured outcome

Full detail, every leg and every threat to validity:
[`../bench_results/tap_lead_option_a_2026-09-22.md`](../bench_results/tap_lead_option_a_2026-09-22.md).

| §3 item | result |
|---|---|
| 1. shipped-ladder A/B | **PASSES.** P = 2: **+133 / −2 paired, net +131** (p = 4.2e-37) over 36 points / 1152 paired frames, and **+0 / −0 on all 18 AWGN points**. At the station's `--taps 12`, +107 / −4 (p = 4.8e-27), AWGN again 0/0. On `ccir_moderate`: rung 8 103→151/192, rung 4 106→141/192, rung 0 68→116/192. The fixed anchor lead scored −111 on this grid with zero AWGN wins. |
| 1b. AWGN cost, re-measured off the ceiling | The item-1 AWGN rows sit at 32/32, so AWGN was re-run in half-dB steps across each rung's knee: **+16 / −13 (p = 0.71)** over 480 paired frames — knife-edge churn, **no measurable AWGN cost.** That is the substantive difference from the anchor lead. |
| 2. delay-spread sweep | **Free at zero delay spread** (0/0 at all three rungs for P = 1 and P = 2 — the requirement, met; P = 3 loses 2). The gain tracks the delay spread in symbols: P = 1 collects 0.5 ms, P = 2 is needed at 1 ms (rung 0: 10→27/32). **At 2 ms it LOSES** (−11 / −6 / −10 at `n_taps` 6). |
| 3. span interaction | **The gain is not span in disguise** — present at both 6 and 12 taps, every rung, on the 1 ms path. **The 2 ms loss is entirely span**: taps 6 + P = 2 is −7/−11/−12 and taps 12 + P = 2 is 0/0, 0/0, 0/1. A lead is safe iff `n_taps − P` still covers the post-cursor energy. |
| 4. sweep `P` | Swept 0…3 on every leg. P = 1 is worth nothing on the ladder (+6/−4, p = 0.75) because `ccir_moderate`'s echo is 2 symbols; P = 3 ≈ P = 2 and is the only arm that loses at zero delay spread. **P = 2 is the argmax, and it is the delay spread it was measured on.** |
| 5. real captures | **No regression, no gain, n = 3.** All three surviving two-radio captures (`rust/captures/`, `SSB-pair`) decode bit-exact at P = 0…3 on both front ends — they were already saturated at P = 0. Reaching them needed the **retired 2400 Bd** geometry: the captures predate the 2026-09-21 narrowing, and the shipped receiver decodes 0 of 3. Side effect for someone else: `rust/tools/dump_vectors.py` can no longer regenerate `rust/vectors/` for the same reason. |

### What is NOT decided, and the recommendation

**The default should not move on this evidence**, and that gate is not taken here. Three
reasons, each backed above: the win is measured on the very two-equal-tap model whose
structure created the defect, with P = 2 being exactly `ccir_moderate`'s echo; a real 8.8 ms
delay spread is 17.6 symbols against a 6–12 tap span, and 2 ms already loses at 6; and the
lead **hides** the late anchor rather than fixing it (§2.2, and the numbers agree — P = 2
recovers 48 of the 89 frames rung 8 loses, not all of them).

What the evidence does justify, in order: **option C or the anchor fix** (choose `P` per
frame from the acquisition correlation profile, or anchor on first arrival — either removes
the delay-spread bet, and the mechanism and plumbing now exist); **a delay-spread measurement
on a real path** before any fixed `P` is defaulted; and, if a fixed default is wanted anyway,
**P = 2 only with `n_taps ≥ 12`** — the one pairing measured free at every delay spread
tested — with the FER surface, `expected_fer` and the OLLA clamp regenerated against it in
one run (§4).

## Sources

`docs/bench_results/shipped_rung_genie_ladder_2026-09-22.md` (§1.1, §1.2),
`docs/bench_results/timing_under_fading_2026-09-22.md` (§1.2, §1.3),
`docs/bench_results/sync_loss_under_fading_2026-09-22.md` (the decomposition that started
it), `docs/reference/frac_spaced_station.md` and the 2026-09-13 `--t2` / `--taps` owner
gates (§1.4), `docs/reference/prior_art_arq.md` (§1.5, citation owed),
`docs/bench_results/tap_lead_option_a_2026-09-22.md` (§5, the measurement programme).
