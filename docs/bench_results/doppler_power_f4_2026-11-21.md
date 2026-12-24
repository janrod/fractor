# 2p's power Doppler estimator on the bench: falsifier 4 fires (2026-11-21, evening)

Dated record; not edited after the fact. Evidence class `RF-bench`: IC-7300 (Mac mini) and FTX-1F (bench-b, on
battery) into their dummy loads at 50.535 MHz PKTUSB, IC-7300 at 35 W, FTX-1F at 5 W. Pre-registered falsifier
([PRD](../reference/prd_doppler_drift_2026-11-21.md) §4, item 4): the tracker reads ≤ 0.15 Hz on ≥ 80% of readings,
and rung 0 carries the strong direction for most of a 20 kB session. Earlier records:
[falsifiers 1–3](doppler_power_f3_2026-11-21.md), [the 6 m sweep](bench_power_sweep_6m_2026-11-21.md). Drivers, logs
and dumps: `~/fractor-bench-data/2026-11-21_bench/` (`leg3.sh` adds a station environment to `leg2.sh`; `f4_run.zsh`,
`diag_run.zsh`, `diag2_run.zsh`; scorers `dop_2p/f4_score.py`, `dop_2p/dump_analyse.py`). Two-way tone check first:
36.3 dB forward, 40.1 dB reverse. All nine sessions delivered bit-exact (stream CRC) with 0 retransmits; PTT read back
0 at both ends after each; rigs restored to 28.580 MHz at bench power.

## The pre-registered run (main `bb19294`, shipped flags, 20 kB text)

| session | direction | estimator | reading | DATA frames by rung |
|---|---|---|---|---|
| s222 | FTX 5 W → IC | today's | 0.475 Hz | rung 12: 6 |
| s223 | FTX 5 W → IC | power | **1.069 Hz** | rung 12: 6 |
| s224 | IC 35 W → FTX | today's | 0.576 Hz | rung 13: 5, rung 12: 1 |
| s225 | IC 35 W → FTX | power | 0.000 Hz | rung 13: 5, rung 12: 1 |

Each session gave one independent reading (the log repeats it per window). Falsifier 4 fires on both clauses.

- Tracker: 1 of the 2 power readings is ≤ 0.15 Hz, against a bar of 80%.
- Rung 0: no session used it, in either arm. On this path the first data burst carries nearly all of a 20 kB session
  (rung 12/13 at +14…+19 dB@4k), and it is chosen before any Doppler has been measured (unknown keeps the gated rungs
  locked). So no estimator can meet this clause here; this afternoon's s219, where rung 0 carried 83 frames, ran five
  bursts. The clause was written without checking the session's shape.

## Diagnosis, after the fire (bench branch `59bb33f`, the station dumps the tracker's input)

`59bb33f` adds a station instrument: once per decoded burst fed, the tracker's buffered per-frame channel snapshots,
burst ids and spacing, with both estimators' answers on that same input (at most 8 a session; behaviour unchanged).
Power arm throughout; s226/s227 at 60 kB, s228–s230 repeat s223's condition at 20 kB.

| session | direction | power (logged) | today's, same snapshots | received power CV | main-tap phase over the data burst | DATA frames by rung |
|---|---|---|---|---|---|---|
| s226 | FTX → IC, 60 kB | 0.000 Hz | 0.319 Hz | 0.08 | 12.9 cycles in 13.0 s | rung 12: 9 |
| s227 | IC → FTX, 60 kB | 0.000 Hz | 0.581 Hz | 0.29 | 6.1 cycles in 13.0 s | rung 12: 9 |
| s228 | FTX → IC | 0.000 Hz | 1.005 Hz | 0.08 | 10.7 cycles in 14.1 s | 9: 1, 13: 5, **0: 1** |
| s229 | FTX → IC | 0.000 Hz | 0.884 Hz | 0.08 | 5.0 cycles in 8.7 s | rung 12: 6 |
| s230 | FTX → IC | 0.000 Hz | 0.769 Hz | 0.08 | 8.7 cycles in 14.1 s | 13: 5, 12: 1 |

- On every dumped burst the received power is flat: frame means within ±4% of the burst mean, lag-1 power
  autocorrelation −0.05…+0.02 (the FTX-1F's receive path is noisier, CV 0.29, but as uncorrelated). The power
  estimator reads those paths static; today's estimator reads 0.32–1.01 Hz on the same snapshots, from the main tap's
  phase turning 5–13 cycles a burst (the residual carrier offset 2p was built to ignore).
- s228 is the first bench session where a measured reading opened rung 0: after the power estimator read 0.000 Hz on
  the rung-13 burst, the session's last frame went on rung 0. Today's estimator would have read 1.005 Hz, above the
  chain surface's 0.5 Hz cut, and kept it locked.
- Over the evening the power estimator read 0.000 Hz on 6 of 7 readings (86%) and today's ≤ 0.15 Hz on 0 of 7
  (two logged, five on the dumps). That pools the post-fire sessions; it does not un-fire falsifier 4.
- s223's 1.069 Hz is unexplained. `last_doppler_hz` has one writer (the tracker), and the responder's process carried
  `FRACTOR_DOPPLER_POWER=1` (read from its environment during the run), so the power estimator produced it, on a burst
  of the same shape as s229's. Its input was not recorded (no dump on `bb19294`). Hypotheses, unmeasured: a chance pass
  of the significance test on a short two-burst record, or a real power excursion in that burst.

## What it shows

Falsifier 4 fired as written. The default-on gate is the owner's: the estimator read static and correctly on every
burst whose input was recorded. It read one unexplained high value on a burst that was not recorded. And the rung-0
clause measures the session's first-burst rule, not the estimator.
