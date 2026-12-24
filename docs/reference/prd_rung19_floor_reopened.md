# Rung 19's floor: the −10.0 gate is REVERTED, and the reason is new evidence

**Status: gate reopened 2026-09-24.** Rung 19 is back at **−11.0**. This is not a reversal of
the owner's decision on its merits — the on-air evidence behind it is unchanged and still
stands. It is a revert because the decision's *consequence* turned out to be undeliverable, and
that was not visible when the gate was taken.

## What was decided and why

Rungs 16 and 19 declare the same −11.0 dB@4k floor, and rung 19 shipped on exactly that claim.
Paired per (session, receiver) across 63 sessions, **rung 16 decoded where rung 19 failed 9
times and the reverse 0 times** (McNemar exact p = 0.0039), and rung 19 is the only robust rung
never to decode beneath its own floor. The gate re-declared it **−10.0**, reconciling the bench
(−11.0, FER 0.076) with A4's measured ~1 dB transmit deficit on this station.

**None of that has changed.** The claim rung 19 shipped on is still not supported on air.

## What the change did that nobody saw

`_gaps()` in `run_station_sim.py` filters `b > a`, so while rungs 16 and 19 **tied** at −11.0
the pair contributed no gap at all and the deep-band minimum fell through to the 3 dB
rung 17 → 16 step. Moving rung 19 to −10.0 created a real **1 dB pair**, and the derived
deep-band SNR tolerance collapsed **2.0 → 0.5 dB** (half the gap).

That was recorded at the time as a consequence to watch. What was *not* known is whether the
station can actually report SNR that accurately down there. The full suite answered it:

```
arq/tests/test_link_inburst_snr.py
    assert 0.709 <= 0.5    where 0.5 = snr_tolerance_db(-17.0)
```

**The station's own in-burst SNR estimator measures 0.709 dB of error at −17 dB@4k.** Five
tests across `modem/tests/test_snr_deep_precision.py`, `modem/tests/test_snr_short_gap.py` and
`arq/tests/test_link_inburst_snr.py` assert the estimator against this tolerance, and all five
went red. They are not stale pins — they are the estimator's measured capability meeting a
requirement it cannot satisfy.

**So a 1 dB rung pair in the deep band is not selectable.** Choosing correctly between rung 16
at −11.0 and rung 19 at −10.0 requires better than 0.5 dB; the estimator delivers 0.7.

## The options, now that the constraint is known

| | floor | crawl gap | derived tolerance | estimator can meet it? |
|---|---|---|---|---|
| **A** | **−11.0** (reverted to this) | tie → 3.0 | 2.0 dB | yes (0.709) |
| **B** | **−9.0** | 2.0 | 1.0 dB | yes (0.709) |
| C | −10.0 | 1.0 | 0.5 dB | **no** |
| D | −10.0, tolerance floored by estimator capability | 1.0 | forced ≥ 0.75 | yes, but the pair is still unresolvable — the schedule would be hiding it |

**B is the only option that both acts on the on-air evidence and stays resolvable.** It costs
1 dB against where the evidence points (deepest on-air decode −10.2, plus ~1 dB transmit
deficit), and it buys a rung pair the station can actually tell apart. D is rejected as fitting:
loosening the tolerance would make the tests pass while leaving the selection ambiguous.

**A is what is committed**, because it is the last state known green and main must not sit red.
**The gate is reopened, not closed.**

## The process failure worth recording

The blast-radius selector (`scripts/select_tests.py`) did **not** select these five tests when
the floor changed. The coupling is two hops — `arq/rate_control.py` → the floor → the derived
constant in `run_station_sim.py` → tests that import `snr_tolerance_db` — and the selector
follows one. Its own docstring names this limitation (*"it cannot see runtime coupling"*) and
points at CI as the backstop; the limitation was real within hours of being written.

The practical rule: **a change to a ladder value is not blast-radius-selectable**, because
ladder values are consumed through derived constants all over the tree. Those changes need the
full suite, which is exactly what found this.
