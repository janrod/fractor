# C2b's tap-lead column: transformative on one channel, harmful on another

**Evidence class:** `passband-sim`. `scripts/run_candidate_through_chain.py --tap-lead P`,
64 trials/point, 8 Hz CFO, through `RungLink` (passband modem + own acquisition + CFO).
Arms are **paired**: the RNG is seeded on `(seed, trial, snr)` and not on `tap_lead`, so
every lead sees identical channel and noise realisations.

**No code was written.** `QAMTurboConfig.tap_lead` already exists, defaults to 0 (the
strictly causal fit), and is threaded to both the channel estimate and the equalizer. C2b's
second column was a sweep, not a build — which also means what is measured here is exactly
what would ship.

## On `moderate` (1 ms / 0.5 Hz), tap_lead = 2 removes the fading error floor

Best FER over +6…+26 dB@4k:

| candidate | tl=0 | tl=1 | **tl=2** |
|---|---|---|---|
| `safe-bpsk-r12` (rung 8's own geometry) | 0.219 | 0.219 | **0.047** |
| `lean-16qam-r35` | 0.344 | 0.344 | 0.312 |
| `lean-64qam-r34` | 0.609 | 0.609 | 0.562 |
| `wide-16qam-r78` | 0.469 | 0.422 | **0.016** |

**Rung 8's geometry goes 0.219 → 0.047 and reaches the ladder's FER ≤ 0.10 gate at +6 dB,
which it never does at tap_lead 0.** That essentially reproduces the documented genie-timing
figure: the shipped receiver's rung-8 fading residual is **0.238**, collapsing to **0.056**
when handed the true frame start (`shipped_rung_genie_ladder_2026-09-22.md`). A tap lead of
2 recovers what the genie recovers.

`wide-16qam-r78` — the rung that won the surface and then went **0/6** — reaches the gate at
+22 dB and hits FER 0.016 at +26.

**tap_lead = 1 does almost nothing.** The effect appears at 2, and `moderate`'s 1 ms delay
spread is exactly 2 symbols at 2000 Bd, matching the measured late anchor ("2.00 at 1 ms").

## The obvious explanation was tested and does not hold

**Prediction, written before the run:** if the lead must match the delay spread, then on
`poor` (2 ms = **4 symbols**) `tap_lead=4` should win and `tap_lead=2` should be
insufficient.

`safe-bpsk-r12` on `poor`, best FER:

| tap_lead | best FER |
|---|---|
| 0 | 0.281 |
| **2** | **0.516** |
| 4 | 0.266 |

**`tap_lead=2` is not merely insufficient on `poor` — it is markedly worse than no lead at
all** (0.516 against 0.281). And `tap_lead=4`, the delay-spread-matched value, buys
essentially nothing (0.266 against 0.281, inside the noise at n = 64).

So the rule "lead = delay spread in symbols" is **falsified**: it predicts a rescue on
`poor` that does not occur. What survives is the half that matters for the gate — the lead
is **strongly channel-dependent**, and a wrong lead costs more than no lead.

A control on `good` (0.5 ms = 1 symbol) was **uninformative rather than supportive**: leads
1, 2 and 3 are identical there and even tap_lead 0 is near-clean (0.031–0.062), so there is
no error floor to remove and nothing to discriminate. Recorded as uninformative rather than
counted as agreement.

## What this says to the owner gate

**Do not make a non-zero `tap_lead` the default.** The gain on `moderate` is large and real
— large enough to change how every fading FER in this project should be read — but the same
value is a significant loss on `poor`, and the receiver does not know which channel it is
on. That is precisely the failure the fixed 2-chip anchor lead already demonstrated: *a gain
at a delay spread the receiver does not know it has* (measured 111 won / 222 lost across the
shipped ladder).

Two routes follow, and both are design gates rather than measurements:

1. **Estimate the delay spread and set the lead from it.** The payoff on `moderate` is worth
   a lot, but `poor` shows that even a correct-by-the-rule lead need not pay, so the
   estimator would have to be validated against outcome rather than against delay.
2. **Leave the default at 0 and treat this as a diagnosis rather than a fix** — in which
   case the standing health warning strengthens: the surface's fading columns measure this
   receiver's strictly-causal tap fit as much as they measure the ionosphere, and rung
   comparisons drawn from them inherit that.

## The consequence that reaches other rows

The 2026-09-23 fading comparison of C2b's candidates
(`candidate_chain_2026-09-23.md`) concluded 64-QAM should not ship, while noting the
confound that the timing defect penalises high-constellation rungs disproportionately. That
confound is now **quantified on one channel**: at tap_lead 2 on `moderate`, `wide-16qam-r78`
improves 0.469 → 0.016 while `lean-64qam-r34` moves only 0.609 → 0.562. So the defect was
indeed masking a high-rate rung — but not the 64-QAM one. **The recommendation against
shipping 64-QAM stands, and is now better founded**: it does not recover when the receiver's
known defect is removed.
