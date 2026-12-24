# Is the 2026-09-24 campaign poisoned? No — but the bench moved 17.6 dB overnight

**2026-09-25** · `RF-bench` (FTX-1F → IC-7300, dummy loads, 28.580 MHz PKTUSB) ·
`two_station_bench/consistency_slice.sh`, two blocks per rung at each rung's **2026-09-24 drive**

## Why

The 2026-09-24 campaign produced 36 points across 15 rungs, and several of its conclusions are
cross-rung comparisons — rungs 0/2/5 sharing a +12.0 floor and splitting 66/100/100, rung 6
decoding 5.7 dB below its declaration, rung 21 falling 5–9 dB short of its own. Those all assume
the rungs shared one calibration. A **uniform** offset between sessions would leave them intact;
a **differential** one would not.

## Result: every rung reproduces

Fifteen rungs, two blocks each, **all 100%** — including rung 1, which had never decoded on this
bench. The two apparent anomalies of 2026-09-24 both resolve as correct behaviour:

| rung | 2026-09-24 | 2026-09-25 | reading |
|---|---|---|---|
| 0 | 42/64 = **66%** at +10.11 dB (floor +12.0) | 16/16 = 100% at +19.25 | failed *below* its floor, works above it |
| 1 | **0/192** at +5.5 dB (floor +16.0) | 16/16 = 100% at +19.34 | unreachable then, reachable now |

Nothing rung-specific. The campaign's 36 points were taken in one continuous window
(20:03–23:22) whose stability was separately verified — within-point SNR sd **0.08–0.99 dB**,
no session trend.

## What did change: ~17.6 dB of coupling

| rung | peak | 2026-09-24 | 2026-09-25 | delta |
|---|---|---|---|---|
| 16 | 0.012 | −11.48 | +6.05 | **+17.5** |
| 18 | 0.010 | −14.02 | +5.60 | **+19.6** |
| 21 | 0.025 | +1.90 | +11.60 | +9.7 |
| 20 | 0.025 | −5.61 | +8.22 | +13.8 |

The signal rose; **the noise floor did not**. Rung 16's RXpk went 0.0200 → 0.041, which is what
you get if 0.0200 was the noise floor (signal 11.5 dB below it) and the signal is now 6 dB above
it. A receiver *gain* change cannot do that — it scales signal and noise together — and transmit
power accounts for at most 2.2 dB. So it is coupling, and coupling is uniform across rungs by
construction.

The spread in the deltas tracks how close each rung sits to its own documented estimator ceiling
(rung 18 has 10.7 dB of headroom and shows +19.6; rungs 20 and 21 have 2.2–2.5 dB and show the
smallest deltas). That is a post-hoc fit on four points, not a test.

## The second slice failed, and the reason is worth recording

To compare at matched SNR I lowered **transmit drive** by the 17.6 dB instead of attenuating at
the receiver. That put the FTX at peak 0.0092 — below the 0.01 floor of its characterised linear
region — and the result carries a distortion signature rather than rung behaviour:

| rung | constellation | 2026-09-24 @ 0.07 | 2026-09-25 @ 0.0092 |
|---|---|---|---|
| 8 | BPSK | 75% | 50% |
| 7 | QPSK | 75% | 50% |
| 4 | QPSK lean | 83% | **100%** |
| 3 | **8-PSK** | 80% | **0%** |

The densest constellation collapses while the robust ones survive. **Never compensate a hot
bench at the transmitter.** The IC-7300's 20 dB attenuator measures **21.6 dB** here (rung 16 @
0.012: +6.05 dB without, −15.6 dB with) and puts the bench ~4 dB colder than 2026-09-24 with the
transmitter still at a characterised drive. That is the correct lever.

One point from that slice is still sound, because it is a comparison *within* the slice:
**rung 4 at 100% [81–100%] against rungs 7 and 8 at 50% [28–72%]** — non-overlapping intervals
reproducing 2026-09-24's ordering, where the lean `good`-family rung beat the safe-framing rungs
on this zero-Doppler bench.

## Verdict

* **The 2026-09-24 campaign is internally consistent** and its cross-rung comparisons stand.
* **Absolute SNR is not comparable across the two sessions.** Any figure quoted from one must
  carry its date.
* **Still unconfirmed:** the fine ordering at 2026-09-24's peak 0.07, specifically rung 6 at 100%
  against rungs 7/8 at 75% — the evidence behind "rung 6 is 5.7 dB conservative". Rung 6's point
  in the second slice never ran. Redo it with the receiver attenuator, not reduced drive.
