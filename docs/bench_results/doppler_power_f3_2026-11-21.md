# 2p's power Doppler estimator: falsifiers 1–3 hold (2026-11-21)

Dated record; not edited after the fact. Evidence: `sim` (falsifiers 1–2) and `stack-sim` (falsifier 3), one local
lane on the laptop. Code: `9b063ad` (the estimator behind `FRACTOR_DOPPLER_POWER=1`), `1ad09af` (the medium's key-down
drift). Owner GO 2026-11-21 ([PRD](../reference/prd_doppler_drift_2026-11-21.md), [DECISIONS](../DECISIONS.md)).
Scripts and raw output: `~/fractor-bench-data/2026-11-21_bench/dop_2p/`; runs: `results/stacksim/doppler2p_f3_2026-11-21/`.

## As built, and two changes from the approved design, stated

- Power autocovariance, **per-burst mean**, one decoded burst per record (the tracker's `new_burst` per decode), a
  span-indexed calibration table (`POWER_CAL_ROWS`, `sim`) so the 0.15 and 0.5 Hz constants stay physical.
- A **global-mean** variant (dropping the table) was tried first: it fired both falsifiers (K = 1200: 0.30 Hz leak
  0.05 against today's 0.03; one static, drifting path read 4.4 Hz). Kept in the code as the measured alternative.
- Falsifier 2 fired once on the per-burst build (a static noisy path read 4.7 Hz from a chance lag-1 covariance);
  a **significance test** fixed it (C(1) must stand 4 standard errors above its noise; below that, static only if the
  power barely varies, otherwise unknown). The bar was not moved.

## Falsifiers 1–2 (`sim`, the K-sweep generator, 60 seeds a cell, on the module's function)

| check | result |
|---|---|
| F1, leak ≤ today's at 0.20 and 0.30 Hz, K = 300 / 1200, clean / 10 dB, matched unlock | holds in all 8 cells (e.g. K = 300, 10 dB: 0.22 / 0.02 against 0.53 / 0.15) |
| F2, a static path with 0.05 or 0.10 Hz/s key-down drift reads ≤ 0.05 Hz (K = 300) | holds: 0.000, no unknown |

At the shipped 0.15 Hz gate (calibrated, no matching), a drifting 0.10 Hz path unlocks 0.87–0.98 against today's
0.00–0.12; a 0.20 Hz path unlocks more often at K = 1200 (0.22–0.25 against 0.13–0.17), a default-on question.

## Falsifier 3 (`stack-sim`, drift in the medium, 2 seeds a cell)

| cell | arm | delivery s1 / s2 | gated-rung DATA sent / decoded | Doppler read at B |
|---|---|---|---|---|
| WGN +20, 20 kB | today's, no drift | 39.33 / 39.45 s | 48/48, 48/48 (rung 0) | 0.00–0.01 |
| WGN +20, 0.05 Hz/s, ±12 Hz | today's | 39.36 / 39.61 s | 48/48, 48/48 | 0.26–0.42 |
| WGN +20, 0.05 Hz/s, ±12 Hz | power | 39.23 / 39.59 s | 48/48, 48/48 | 0.00 |
| WGN +20, **0.10 Hz/s, ±24 Hz** (6 m scale) | today's | 49.10 / 50.65 s | **0/0** (rung 12 only) | 0.83–0.93 |
| WGN +20, 0.10 Hz/s, ±24 Hz | power | **39.17 / 41.30 s** | **48/48, 48/48** | 0.00 |
| `good` (0.1 Hz) +10, 10 kB, 0.05 Hz/s | today's | 40.98 / 45.67 s | 7/7, 9/9 (rung 11) | 0.26–0.41 |
| `good` (0.1 Hz) +10, 0.05 Hz/s | power | 41.89 / 42.47 s | 7/7, 7/7 | 0.03–0.05 |
| `moderate` (0.5 Hz) +15, 10 kB, 0.05 Hz/s | today's | 36.05 / 40.63 s | 0/0 | 0.44–0.74 |
| `moderate` (0.5 Hz) +15, 0.05 Hz/s | power | 36.98 / 30.81 s | 0/0 | 0.35–0.58 |

Every session delivered bit-exact. Falsifier 3 holds: with drift the power estimator reaches rung 0 as the reference
does without drift, and loses no gated-rung frame on fading. At the bench's 6 m drift rate today's estimator locks
rung 0 out (0.83–0.93 Hz, above the 0.5 Hz cut) and the session runs on rung 12; the power estimator keeps rung 0 and
delivers in 39–41 s against 49–51 s. On the 0.5 Hz path it reads near the truth and unlocks nothing.

Watch: on the 0.1 Hz path the power estimator read 0.03–0.05 Hz over two or three readings, low against the truth
(the scale run read 0.143 at K = 1200); a short record reads low, which is the unlocking direction.

## Next

- Falsifier 4, the bench (owner at the radios): 50.535 MHz, the tracker ≤ 0.15 Hz on ≥ 80% of readings, rung 0 for
  most of a 20 kB session.
- The AGC risk sim cannot show: run both estimators on the real-HF corpus's decoded coherent frames.
- Default-on is a later gate.

## Addendum, the same day: the real-HF corpus (the AGC risk)

`real-HF` captures (KiwiSDR receivers, `results/active_sounding/`), every coherent block decoded with the station's
T/2 receiver, each block's decoded frames one record, both estimators on the same channel
(`~/fractor-bench-data/2026-11-21_bench/dop_2p/realhf_agc.py`, `.json`). No ground truth.

- The fades survive the receivers' AGC: the channel power's coefficient of variation runs 0.2–1.0 on these paths, so a
  power estimator is not blinded by flattening there.
- Most units are short: 12 of 42 reach the tracker's 300-snapshot minimum. On short units both mostly read near 0,
  which is right for a slow fade inside a 4–8 s block.
- On the 0.15 Hz gate the two agree on 26 of 38 units (7 of 12 above 300 snapshots); the power estimator locks where
  today's unlocks on 9 (3), the reverse on 3 (2), and reads unknown on 4 short units.
- Where they disagree, the power estimator mostly reads higher (e.g. 1.04 against 0.08 Hz, 1.32 against 0.01, 0.72
  against 0.00): real fading the complex estimator under-reads, or a receiver's AGC pumping the power. These captures
  cannot tell. Its error is then toward locking the gated rungs (costly, not unsafe).

This does not fire a falsifier; it is an input to falsifier 4 and to the default-on gate: on air, the power estimator
may lock the top rungs on paths where today's would open them, by an unknown amount.
