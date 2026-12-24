# Wiring rungs 19/20/21 onto measured curves — SHIPPED, and rung 16 was not swallowed

**Status: GATE TAKEN AND SHIPPED 2026-09-26.** The title's claim — that wiring these rungs
swallows rung 16 — is **false and was the reason this was held back for two days.** A selection
table sampled at 1 dB had stepped over rung 16's window; at 1 dB resolution it still owns
**−14.1…−13.4 dB**, now on its own measured curve rather than on rung 19's inability to be
priced. Holding back was not the neutral option it looked like: an unpriced rung wins on floor
alone, which cost 0…−10 dB up to 3.5× the delivered rate and made the session key a 25.56 s
frame the receiver's capture span could not hold. Wiring took the +2 dB cliff from **25× to 7×**
without touching a waveform. `docs/bench_results/crawl_fer_mid_rungs_2026-09-25.md`.

The text below is the 2026-09-24 assessment, kept for its reasoning and for the measurement that
overturned its headline.

**Superseded status line: measured, reverted, NOT shipped. Owner gate.** 2026-09-24.
Raw data kept in `results/crawl_surface_mid/` (6 rungs × 5 channels, 30 block files).

## What was attempted and why

Rungs 19/20/21 carry `fer_key=None`, so with no row in `arq/fer_surface_crawl.py` their
**floor is their only selection mechanism**. That is what made rung 19's re-declared −10.0 sit
one dB from rung 16's −11.0 and drive `run_station_sim`'s derived deep-band SNR tolerance to
0.5 dB — tighter than the mid band, inverting the invariant that a tolerance never tightens as
the channel worsens. Measuring the rows was supposed to dissolve that: selection would move onto
measured curves instead of a one-dB floor difference.

The rows were measured (all five channels, 128 blocks/point, current receiver). **Wiring them
was then reverted**, because it trips three deliberate guards and the middle one is right.

## Why it was reverted

`test_rung_16_still_owns_a_window_under_the_shipped_criterion` goes red, and its docstring
states the stake plainly:

> If this test goes red, rung 19 has swallowed the only crawl rung that has ever crossed the
> ionosphere, and the ladder lost its deepest measured coverage.

Its premise is exactly what wiring removes: rung 16 survived *"only because the SHIPPED criterion
is goodput, where rung 16 carries a MEASURED curve while rung 19 prices on its floor."* Give rung
19 a curve and the asymmetry is gone. Measured: rung 16 becomes unreachable at every SNR.

Also red: `test_curve_priced_rung_below_grid_bottom_never_beats_its_error_free_floor`, and
`test_every_crawl_rung_has_a_curve_on_every_channel_and_nothing_else_does` (the surface set
changed, which is mechanical).

## The evidence, and it points both ways

**Simulation says rung 19 should win.** Delivered bps charging FULL retransmission airtime
(`k × (1 − FER) / key_down`, so every failure pays a whole key-down):

| SNR@4k | | rung 16 | rung 17 | rung 19 |
|---|---|---|---|---|
| −11 | `moderate` | 6.5 | 3.5 | **35.4** |
| −13 | `moderate` | 5.8 | 3.5 | **11.3** |
| −14 | `moderate` | **4.2** | 3.5 | 1.5 |
| −11 | `good` | 5.3 | 3.5 | **27.6** |
| −13 | `good` | 4.2 | 3.5 | **15.4** |
| −14 | `good` | 3.7 | 3.4 | **8.3** |

Rung 19 leads by 2.5–6× on both channels. The mechanism is amortisation: **972-bit block against
rung 16's 96**, so it tolerates a far higher FER per key-down. This is not the
`rate × (1 − FER)` trap — the trap is charging no retransmission, and this charges all of it.

**The air says the opposite.** Paired per (session, receiver) across 63 sessions, rung 16
decoded where rung 19 failed **9 times and the reverse 0 times**, McNemar exact p = 0.0039.

## A reconciliation, offered as a hypothesis and not a finding

The on-air corpus is dominated by paths **deeper than both floors** — pooled decode rates are 24%
(rung 16) and 14% (rung 19), i.e. mostly failing conditions. In that regime rung 16's broad
shallow ramp yields occasional successes where rung 19's steeper curve yields none, which is
exactly a 9:0. In the regime a link would actually *operate* (FER ≲ 0.1), rung 19 wins on the
numbers above.

If that is right, both results are true and about different SNR regimes, and the guard is
protecting coverage in a band no ARQ link should be operating in. **It was formed after seeing
the result**, which is why it is labelled a hypothesis. It is testable: the paired on-air
comparison restricted to sessions where rung 16's own in-burst SNR was at or above its floor.
That subset may be too small to be conclusive.

## The options

1. **Leave as-is (reverted).** Rungs 19/20/21 keep pricing on floors; rung 16 keeps its window;
   the 0.5 dB deep-band tolerance problem stays, mitigated by the narrowed guard.
2. **Wire the curves and accept that rung 16 becomes unreachable**, on the argument that the
   simulation charges retransmission honestly and rung 19 genuinely delivers more. Costs the
   ladder its only rung with deep real-path evidence.
3. **Wire the curves and keep rung 16 reachable** by a floor on coverage rather than throughput
   — e.g. never let the family's deepest curve-priced rung displace the rung with real-path
   evidence below some SNR. This is new selection policy, not a parameter.
4. **Test the hypothesis first** — the regime-restricted paired comparison, plus T6 under a
   drifting path, before choosing between 2 and 3.

**Recommendation: 4, then 2 or 3.** The simulation is clean and the reconciliation is plausible,
but "the sim says swallow the only rung that has crossed the ionosphere" is the kind of claim
this project has been wrong about before, and the check is cheap.
