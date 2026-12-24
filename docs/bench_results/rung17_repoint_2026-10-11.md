# Step 5: rung 17 onto the 1/T comb (2026-10-11)

Dated record; not edited after the fact. Evidence class `passband-sim`: `ccir_moderate` + 8 Hz dial,
own acquisition (never genie), the P9 constant-airtime harness (`scripts/run_p9_constant_airtime.py`,
families `cal17` / `r17air` / `t10`), bisection to 0.5 dB at 64 seeds, the decision points confirmed
at 128 paired seeds. Programme: [review](../reference/ladder_review_2026-10-11.md), engineered-ladder
PRD target T10.

## Why

Rung 17 was the one data rung still on the original robust payload: BFSK at 50 baud on 120 Hz
spacing (2.4× orthogonal, phase-stepping at every symbol), R3, 18.72 s for 96 bits (5.13 bps), the
weakest rung against Shannon (5.3%). Rungs 18–21 had already moved to the 1/T phase-continuous comb.

## Falsifier (written in the harness before the run)

Re-point only if a `t10` arm (half rung 17's payload airtime, ~10.2 bps) crosses FER ≤ 0.10 at or
below −17.5 dB@4k, confirmed at 128 paired seeds against `cal-r17`, and its −26 dB width is no wider
than rung 16's 619 Hz (the robust width rule: no wider as it descends).

## Results

Bisection crossings (64 seeds): `cal-r17` (today's rung 17) −17.04; at the same airtime `r17air`
16-FSK R2 −20.1, 32-FSK R4 −20.0, 8-FSK R4 −19.5; at half the airtime `t10` 16-FSK R1 −18.23,
8-FSK R1 −18.07, 32-FSK R2 −17.94.

| arm | rate | −17.5 dB: FER (128) | −18.0 dB: FER (128) | vs `cal-r17` (McNemar) | −26 dB / 99% width |
|---|---|---|---|---|---|
| `cal-r17` | 5.13 bps | 0.156 | 0.227 | — | 600 / 919 Hz |
| `t10-m16-R1` | 10.26 bps | **0.047** | 0.102 | 19:5 p = 0.007; 27:11 p = 0.014 | **619** / 550 Hz |
| `t10-m8-R1` | 10.26 bps | 0.078 | 0.125 | 20:10 p = 0.099; 27:14 p = 0.060 | 643 / 550 Hz |

**The falsifier passes for 16-FSK R1** (FER 0.047 at −17.5, width equal to
rung 16's, where the −26 dB figure is set by the shared L192 preamble). 8-FSK fails the width rule.

## Adopted

Rung 17 is re-pointed at `t10-m16-R1`: 16-FSK at 4000/480 = 8.33 baud, R1, f0 = 36/T = 300 Hz, behind
the same L192 preamble, k9_r13, k = 96; **10.26 bps, 17.72 s key-down** (was 5.13 bps, 27.08 s). The
rung keys the measured arm sample for sample (`test_rung_17_keys_exactly_the_arm_its_falsifier_measured`).
The old geometry decodes the corpus as `17-b50` (all 11 rung-17 blocks flown, 2026-09-28) and stays
flyable for the on-air A/B. On-air readiness restarts at RRL 4 for the new waveform.

## The robust width rule, across the ladder

The rule this step wrote (Mercury's: a robust rung is no wider than the shallower rungs above it),
read off the scorecard's −26 dB widths in floor order: rung 20 1634 Hz → 21 880 → **19 1219** → 16 619
→ 17 619 (re-pointed; 612 before) → **18 643**. Two rungs break it: rung 19, 339 Hz wider than the
faster rung 21 (its 32-FSK comb is 1094 Hz on its own), and rung 18, 24 Hz wider than rungs 16/17
(inside the measurement's spread, the shared preamble sets most of the figure). Recorded, not acted
on: rung 19's 32-FSK carries a measured +1.01 dB M-ary gain at the same rate
([`mary_order_sweep_2026-09-22.md`](mary_order_sweep_2026-09-22.md)), so narrowing it is a trade that
needs its own measurement.

## The crawl-surface row (the floor the selector prices)

Re-measured for the new waveform with `scripts/run_crawl_fer_surface.py --rungs 17` (own acquisition,
400 blocks per point near the crossing, 8 Hz dial) and spliced into `arq/fer_surface_crawl.py`.
FER ≤ 0.10 crossings: static −20.7, `good` −15.1, **`moderate` −18.1** (the rung's floor, was −17.5),
`poor` −18.7, `flutter` −12.8 dB@4k.
