# The tap lead wins the shipped-ladder A/B — and it is a bet on delay spread

**Evidence class:** `passband-sim` for every leg but the real-capture arm, which is
`SSB-pair`. Nothing here has been on the air.
**Date:** 2026-09-22. **Harness:** `scripts/run_tap_lead_ab.py`.
**Data:** `results/tap_lead_{rung,rung_t12,deep,delay,span,real}.json` (gitignored, as this
repo does for results).
**Gate:** option A of [`../reference/prd_tap_alignment_2026-09-22.md`](../reference/prd_tap_alignment_2026-09-22.md)
— receiver-only, default OFF, owner-approved 2026-09-22. **The default did not move and
moving it is a separate gate.**

## Verdict, in four lines

**Yes: it wins item 1 with zero AWGN regressions.** Rungs 0/4/8 through
`arq.phy.RungLink`, `awgn` and `ccir_moderate`, dial 0 and +37 Hz, 36 operating points,
32 paired frames each, every arm decoding the *same* audio array: at lead **P = 2**,
**133 frames won, 2 lost, net +131** (McNemar p = 4.2e-37), and **all 18 AWGN points are
0 won / 0 lost**. The fixed 2-chip anchor lead this replaces scored −111 on the identical
grid with zero wins on any AWGN row.

**And the reason it wins is the reason not to default it on.** The gain peaks exactly where
`P` equals the profile's delay spread in symbols — 0.5 ms wants P = 1, 1 ms wants P = 2 —
and at **2 ms it loses hard at the ladder's 6 taps** (rung 8: 19/32 → 8/32). A fixed lead is
a bet on the delay spread, which is the overfitting failure mode this project has a standing
rule about.

**The 2 ms loss is span exhaustion, not misalignment**, and it disappears at the span the
station actually flies: taps 6 + P = 2 is −7/−11/−12 at 2 ms, taps 12 + P = 2 is
**0/0, 0/0, 0/1**.

**Recommendation: leave it off; do not take the default gate on this evidence.** What it
justifies is the *next* measurement, not a default. See "Recommendation" below.

## Sanity, read first

Every rung, every arm, **+24 dB@4k on AWGN: 32/32** (`--leg sanity`, and again inside
`--selftest`). The selftest also asserts the two things that license every paired count
below:

* **receiver-only** — `RungLink(r, tap_lead=P).transmit_burst` is bit-identical to
  `RungLink(r).transmit_burst` for P = 1, 2, 3 at all three rungs, so the arms differ in the
  receiver and in nothing else;
* **default off** — no `DEFAULT_LADDER` rung carries a lead, and an unset override
  reproduces `turbo_config.tap_lead = 0`.

`modem/tests/test_tap_lead.py` pins the rest of the contract numerically: `lead = 0` is
byte-identical in the LS fit and in both equalizers, a led fit recovers a pre-cursor channel
to 1e-6 where the causal fit's residual stays above 0.3, and a lead applied to one half of
the estimate/equalizer pair but not the other is *wrong rather than loud* — which is why it
is threaded from one config field.

## What was built

A receiver-only `tap_lead` `P`: the channel estimate fits lags **`−P … L−1−P`** instead of
`0 … L−1`. Plumbed exactly like `frac_spaced` / `excise` / `n_taps` — a config field on both
turbo config families, threaded `AdaptiveLink(tap_lead=)` → `RungLink(tap_lead=)` →
`replace(cfg, tap_lead=…)`, with `station_v0_03 --tap-lead P` at the end of it and a
`reachability.py` row (`opt_in`). `DEFAULT_LADDER`, every `turbo_config` default and
`AdaptiveLink`'s constructor default are untouched.

Two lines of maths are the whole change, and they are the indexing contract:

* the **estimator** builds its regressor over `range(-P, L-P)` instead of `range(L)`
  (`modem/channel_est.py`, `turbo_qam._dd_channel`, `turbo_link._dd_channel`,
  `turbo_qam_fs._dd_channel_fs`);
* the **equalizer**'s desired-symbol column moves from `nw` to `nw + P` and its soft-IC
  reconstruction shifts by `P` (`modem/turbo_eq.py`, `modem/turbo_eq_fs.py`). The channel
  matrix itself is unchanged: a led equalizer is not a new equalizer, it is the same one
  reading a different column.

The estimators that do **not** implement it — Wiener, BEM, Kalman, and `auto_taps`' causal
prefix rule — **refuse** a lead rather than half-applying it. They would keep fitting lags
`0 … L−1` while the equalizer read them as `−P … L−1−P`, which mis-equalizes silently.

## Item 1 — the shipped-ladder A/B (the decider)

36 points, 32 paired frames each, 1152 paired frames per arm. `n_taps` = 6 (the ladder's
own), symbol-spaced, dial 0 and +37 Hz, each rung at its declared `snr_floor_db` +4 / 0 / −2.

| arm | pooled paired | net | McNemar p | AWGN rows only |
|---|---|---|---|---|
| P = 1 | +6 / −4 | +2 | 0.75 | +0 / −0 |
| **P = 2** | **+133 / −2** | **+131** | **4.2e-37** | **+0 / −0** |
| P = 3 | +130 / −3 | +127 | 7.2e-35 | +0 / −0 |

Delivery on `ccir_moderate`, 192 frames per rung (both dials, three SNRs pooled):

| rung | P = 0 (shipped) | P = 2 | paired | p |
|---|---|---|---|---|
| 8 BPSK r1/2, 0…+4 dB@4k | 103/192 | **151/192** | +48 / −0 | 7.1e-15 |
| 4 QPSK r1/2, +1…+7 | 106/192 | **141/192** | +35 / −0 | 5.8e-11 |
| 0 16-QAM r3/4, +10…+16 | 68/192 | **116/192** | +50 / −2 | 6.1e-13 |

AWGN, same grid, 576 frames per rung-arm: **identical on every point**, P = 0 delivering
575/576. The single miss (rung 8, dial 0, −2 dB@4k) misses on every arm too.

**Repeat at the station's span (`--n-taps 12`), same grid:** P = 2 is **+107 / −4, net
+103** (p = 4.8e-27), AWGN again +0/−0 on all 18 points. The win is not an artefact of the
ladder's 6 taps.

### The AWGN rows are at the ceiling — so they were re-measured at the waterfall

"Zero AWGN regressions" at 32/32 is a weaker statement than it looks: a ceiling cannot show
a cost. (It is not blind — this is the grid on which the fixed anchor lead took rung 0 from
32/32 to 5/32 — but it deserved a real test.) `--leg deep` re-runs AWGN only, in **half-dB
steps** across each rung's own knee, because the coherent waterfall here is 2 dB wide:

| rung | SNR@4k | P=0 | P=1 | P=2 | P=3 |
|---|---|---|---|---|---|
| 8 | −4.0 / −4.5 / −5.0 | 32 / 14 / 0 | 32 / 14 / 0 | 31 / 14 / 0 | 31 / 13 / 0 |
| 4 | −1.0 / −1.5 / −2.0 | 29 / 26 / 5 | 30 / 24 / 1 | 31 / 23 / 4 | 30 / 23 / 4 |
| 0 | +8.0 / +7.5 / +7.0 | 26 / 16 / 3 | 31 / 17 / 3 | 31 / 17 / 3 | 29 / 20 / 3 |

Pooled over 480 paired frames, **P = 2 is +16 / −13 (net +3, p = 0.71)** — wins and losses
on both sides of a knife edge, i.e. churn, not a price. **The lead costs no measurable AWGN
sensitivity**, which is the single biggest difference from the anchor lead it replaces.

## Item 2 — the delay-spread sweep, and where the cost lives

Delay spread 0 (flat Rayleigh, both taps co-located) → 2 ms at 0.5 Hz Doppler, each rung at
its floor + 4 dB, `n_taps` = 6, 32 paired frames. One symbol is 0.5 ms at 2000 Bd, so this
crosses the whole-symbol boundaries deliberately.

| rung | 0 ms | 0.25 ms | 0.5 ms (1 sym) | 1 ms (2 sym) | 2 ms (4 sym) |
|---|---|---|---|---|---|
| 8 — P=0 → P=2 | 27 → 27 | 27 → 28 | 24 → **30** | 24 → **29** | 19 → **8** |
| 4 — P=0 → P=2 | 29 → 29 | 29 → **32** | 22 → **29** | 23 → **27** | 18 → **12** |
| 0 — P=0 → P=2 | 26 → 26 | 21 → **27** | 17 → **26** | 10 → **27** | 13 → **4** |

Three things fall out, and they are the whole mechanism.

**At zero delay spread the lead is free, not costly.** 0 won / 0 lost at all three rungs for
both P = 1 and P = 2 — the PRD's item-2 requirement, met. (P = 3 loses 2 frames at rung 4,
the only sign of the estimation-noise cost anywhere in this leg.) A pure Rayleigh fade has no
pre-cursor energy to catch *and* no second path to anchor on, so there is nothing to win and
nothing to lose. That is exactly what a correct implementation should do here.

**The gain tracks the delay spread in symbols.** P = 1 collects the full 0.5 ms gain
(+6/+7/+9) and most of nothing else; P = 2 is needed at 1 ms (rung 0: 10/32 → 27/32). That is
the defect named in the PRD, measured from the other side: the receiver anchors on the second
of two equal-power taps, and a lead of exactly that many symbols undoes it.

**At 2 ms the lead loses**, and by more than it wins anywhere: 0/−11, 0/−6, 1/−10. At
`n_taps` = 6 a lead of 2 covers lags −2…3, so a real ray at +4 symbols falls **outside** the
window the causal fit had. The lead spends precisely the span that profile needs.

## Item 3 — span interaction: the 2 ms loss is span, the gain is not

`n_taps` 6 (ladder) vs 12 (station default since the 2026-09-13 owner gate) × P 0 vs 2, at
floor + 4 dB, 32 paired frames:

| rung | chan | taps 6: P0 → P2 | paired | taps 12: P0 → P2 | paired |
|---|---|---|---|---|---|
| 8 | awgn | 32 → 32 | 0/0 | 32 → 32 | 0/0 |
| 8 | 1 ms | 23 → **29** | +6/−0 | 21 → **29** | +8/−0 |
| 8 | 2 ms | 22 → **17** | +2/−7 | 24 → 24 | **0/0** |
| 4 | awgn | 32 → 32 | 0/0 | 32 → 32 | 0/0 |
| 4 | 1 ms | 24 → **32** | +8/−0 | 24 → **27** | +4/−1 |
| 4 | 2 ms | 27 → **17** | +1/−11 | 22 → 22 | **0/0** |
| 0 | awgn | 32 → 32 | 0/0 | 32 → 32 | 0/0 |
| 0 | 1 ms | 16 → **29** | +13/−0 | 5 → **20** | +15/−0 |
| 0 | 2 ms | 17 → **5** | +0/−12 | 12 → 11 | +0/−1 |

**The gain is not a span change wearing an alignment change's clothes** — it is present at
both spans, at every rung, on the 1 ms path, and the pooled 12-tap ladder A/B above
(+107/−4) says the same thing at scale. **The loss is entirely a span question**: every 2 ms
regression vanishes at 12 taps. Read together: a lead of `P` is safe iff the span left over,
`n_taps − P`, still covers the path's post-cursor energy.

Incidental, and consistent with the PRD §1.4: at 1 ms / rung 0 the **12-tap** receiver is
*worse* than the 6-tap one at P = 0 (5/32 against 16/32). Wider is not better here either.

## Item 4 — `P` was swept, not picked

P ∈ {0, 1, 2, 3} on every leg. P = 1 is worth nothing on the shipped ladder (+6/−4,
p = 0.75) because `ccir_moderate`'s echo is 2 symbols; P = 3 is indistinguishable from P = 2
on the ladder (+130/−3 vs +133/−2) and is the only arm that loses at zero delay spread. **P =
2 is the argmax on this channel set and it is the delay spread of the channel it was measured
on** — which is the finding, not a recommendation.

## Item 5 — the real-capture arm

The repo holds **three** real two-radio captures with known payloads (`rust/captures/`, the
2026-09-13 SSB bench: IC-7300 → TX-500 at rung 8, TX-500 → IC-7300 at rungs 0 and 2). Both
front ends, all four leads:

| capture | rung | front end | P=0 | P=1 | P=2 | P=3 |
|---|---|---|---|---|---|---|
| ic7300_to_tx500 | 8 | n6 / t2n12 | 1 / 1 | 1 / 1 | 1 / 1 | 1 / 1 |
| tx500_to_ic7300 | 0 | n6 / t2n12 | 1 / 1 | 1 / 1 | 1 / 1 | 1 / 1 |
| tx500_to_ic7300 | 2 | n6 / t2n12 | 1 / 1 | 1 / 1 | 1 / 1 | 1 / 1 |

**No regression on real hardware, and no evidence of gain**: all three already decode
bit-exact at P = 0, so there is no headroom for a lead to win in. n = 3. This arm rules out a
gross real-path defect and nothing more — the sim-only weakness the PRD flags stands.

**And reaching them took a retired receiver, which is a finding of its own.** The captures
were recorded at **2400 Bd**, before the 2026-09-21 narrowing to 2000 (`cf05673`). The
shipped `RungLink` receiver decodes **0 of 3 at every lead and both front ends** — measured,
before it was diagnosed — so this leg rebuilds the 2026-09-13 passband geometry
(`PassbandModem(symbol_rate=2400)`) with every other parameter taken from the rung's own
ladder entry. Consequence for someone else: `rust/tools/dump_vectors.py` verifies its
captures through `RungLink(rung)` at the current baud and refuses to emit vectors from an
unverified decode, so **it can no longer regenerate `rust/vectors/`** until it pins the
capture baud. Flagged, not fixed — out of this gate's scope.

## Recommendation — leave it off, and do not take the default gate on this

The switch is built, default off, measured, and it passes the PRD's own merge criterion. It
should **not** be defaulted on, for three reasons that the measurements above are the
evidence for.

1. **The win is measured on the model whose structure created the defect.** Every CCIR
   profile is two equal-power taps and `ccir_moderate`'s are exactly 2 symbols apart at
   2000 Bd; P = 2 is that number. The delay-spread sweep shows the gain is *indexed to the
   delay spread*, so a fixed P is a bet on it — the same criticism that killed the fixed
   anchor lead, arriving at a different place.
2. **A real HF path is longer than the span.** The project's own target is 8.8 ms of delay
   spread, 17.6 symbols at 2000 Bd, against `n_taps` 6 (ladder) or 12 (station). At 2 ms —
   4 symbols — the lead already loses at 6 taps. Whatever P is defaulted to has to be
   defended against a delay spread nobody has measured on a Fractor path yet
   (`prd_channel_sounding.md` §7.3 is still blocked on tooling).
3. **The defect it hides is still there.** The lead makes a late anchor survivable; it does
   not stop `_fine_timing` anchoring late. The PRD says this in §2.2 and the numbers agree:
   P = 2 recovers 48 of the 89 frames rung 8 loses on `ccir_moderate` and not the rest.

What this evidence does justify, in order:

* **Option C, or the anchor fix, or both** — choose `P` per frame from the acquisition's own
  correlation profile (the information is already computed), or resolve the argmax onto the
  first arrival so nothing needs to lead. Either removes the delay-spread bet. Option C is
  now cheap: the mechanism is proven and the plumbing exists.
* **A delay-spread measurement on a real path** before any fixed P is defaulted.
* **If the owner does want a fixed default anyway**: P = 2 with `n_taps ≥ 12` and not with 6
  — that pairing is the only one measured free at every delay spread tested — and the FER
  surface, `expected_fer` and the OLLA clamp must then be regenerated against it in one run
  (PRD §4, §5 item 5), because they currently describe the P = 0 receiver.

## Threats to validity

* **32 frames per point.** The pooled paired counts (1152 frames per arm on item 1) are
  strong; single rows are ±0.088 on a delivery fraction and should be read as a direction.
* **One Doppler (0.5 Hz) on the `delay` and `span` legs**, and dial 0 there. The `rung` leg
  carries both dials. Nothing here touches fast fading, where the estimator's window is
  fighting a different problem.
* **No floor of the lead's own estimation noise at deep SNR on a fading path.** The `deep`
  leg is AWGN only; a led estimate holds P extra noisy taps, and on a fading path that cost
  is bundled into the same rows as the gain.
* **The 2 ms rows are a two-equal-tap profile at 4 symbols**, not a measured ionospheric
  PDP. They price *span exhaustion* correctly and say nothing about what a real 8.8 ms path
  does.
* **The real arm is n = 3, at a retired symbol rate, and saturated** (everything decodes at
  P = 0). It is a regression check.
* **`half_window` unchanged** (20 on rungs 0–4, 10 on 5–8). The desired column moves to
  `nw + P` inside a window of `2·nw+1`, so a large P against a small `half_window` is
  untested territory; P ≤ 3 against nw ≥ 10 is nowhere near it.
