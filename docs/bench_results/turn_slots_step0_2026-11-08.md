# W-slot Step 0: filling a robust frame to a fixed slot does not move its floor, and the rungs sort into FST4's shape (2026-11-08)

Dated record; not edited after the fact. Evidence class `passband-sim` (leg 1) and `sim` (leg 2). The
[W-slot PRD](../reference/prd_turn_slots_2026-11-08.md) §3, falsifiers written there before either leg ran.

## Leg 1: the floor shift

`scripts/run_turn_slots_step0.py`: each robust rung at today's block and at the block that fills each 15 / 30 / 60 s
slot it fits (the largest k whose frame keys no longer than the slot), rungs 7/8/9 at L96 in every arm (P11), the
others at their shipped preamble. `ccir_moderate`, one realisation per frame, 8 Hz dial, the station's receiver
(`RungLink.receive_burst`: timing and decision-directed retries), own acquisition, 256 paired seeds per point over
the declared floor +2 … −3.5 dB in 0.5 dB steps. Sanity first: every arm decodes +10 dB@4k (25/25). Rows
`results/turn_slots_step0/rung<N>.json`. A slot arm **fires** if its FER ≤ 0.10 crossing is more than 1.5 dB
shallower than today's, or if it carries fewer bytes per keyed second.

| rung | today: key-down, bytes, B per keyed s, crossing | 15 s slot | 30 s slot | 60 s slot |
|---|---|---|---|---|
| 4 | 8.56 s, 1 B, 0.12, −14.18 | 14 B, **0.93**, −14.22 | 45 B, **1.50**, −14.36 | 108 B, **1.80**, −13.88 |
| 5 | 17.72 s, 1 B, 0.06, −18.19 | — | 18 B, **0.60**, −18.21 | 59 B, **0.98**, −18.23 |
| 6 | 45.76 s, 1 B, 0.02, −22.55 | — | — | 7 B, **0.12**, −22.76 |
| 7 | 21.53 s, 110 B, 5.11, −12.47 | 63 B, 4.21, −12.34: fires (bytes) | 170 B, **5.68**, −12.53 | 382 B, **6.40**, −12.58 |
| 8 | 9.23 s, 110 B, 11.92, −5.93 | 253 B, **16.92**, −5.82 | 625 B, **20.95**, −6.14 | 1023 B (Length cap, 45.7 s), **22.37**, −6.29 |
| 9 | 14.13 s, 110 B, 7.78, −9.93 | 121 B, **8.07**, −9.92 | 307 B, **10.28**, −9.93 | 679 B, **11.39**, −9.83 |
| 14 | 42.76 s, 110 B, 2.57, −15.46 | 11 B, 0.73, −14.68: fires (both) | 64 B, 2.14, −15.38: fires (bytes) | 171 B, **2.85**, −15.55 |

* **No passing arm moves a floor more than 0.30 dB.** The convolutional code's frame error rate rises with k, as
  the PRD expected, but on `moderate` the longer frame's time diversity offsets it: rung 8 crosses 0.36 dB
  *deeper* at 8272 bits than at 972.
* **Every rung has a passing slot, and the rungs sort into the slot their rate needs:** 4, 8 and 9 into 15 s;
  7 and 5 into 30 s; 14 and 6 into 60 s. A slot shorter than today's frame carries less and fires (7 and 14 at
  15 s), as it must.
* **The gain is largest where the preamble dominated:** rung 4 7.5× at 15 s, rung 5 10× at 30 s, rung 6 6× at
  60 s, rung 8 1.4× at 15 s. These are bytes per keyed second at equal floor; session goodput is Step 1's.
* The arms are approximate fills where the rate formula misses (the 96-bit rungs' tail and symbol packing): a
  search on k fixed it before rungs 7, 14, 4, 5 and 6 ran; rungs 8 and 9 ran on the formula's k, within 0.4 s
  under each slot.

## Leg 2: how many key-down lengths a session reaches today

`scripts/run_turn_slots_geometries.py`: protosim's standing matrix (7 scenarios × 4 seeds, the station's ACK model;
32 of 32 sessions delivered bit-exact), every emission's key-down length at 10 ms. **620 key-downs, 24 distinct
lengths (0.54–42.76 s), 29 distinct (rung, length) pairs.** Candidate A has about 5 by construction (three robust
slots, two coherent key-downs), so it meets the "at most half" bar. That is structural, not evidence of fewer
timing defects; Step 1 on stack-sim measures that.

## What this decides

Nothing yet: the PRD's gate is the owner's. Step 0 does not fire candidate A on any rung with the assignment
above.
