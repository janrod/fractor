# R-eq 6 ms proposal: the regression leg (2026-10-13)

Dated record; not edited after the fact. Evidence class `passband-sim` (T/2 station chain,
`scripts/run_coherent_dispersion_sweep.py`, which gained a `good` channel, a copy of `ccir_good`,
for this leg). Rows are in `results/req_6ms_2026-10-12/reg/`. Checks the proposal of
[`req_6ms_2026-10-12.md`](req_6ms_2026-10-12.md) (DD span −12…13 on rungs 3/6/8/22/23/24/25,
half-window 14 on 6/8/22/25) off the channels it was tuned on. The criteria were written in the
[PRD](../reference/prd_req_long_delay_2026-10-10.md) before the run.

**Shifted-Doppler two-paths, 64 blocks** (`meas_ecoh` 2.8 ms +4.6 Hz, `meas_kobe` 4.2 ms +1.9 Hz,
+20 / +30 dB, 28 cells). Criterion: no rung's FER worse by > 0.03.
* 27 cells are within it. 6 improve: rung 6 on `meas_ecoh` goes 0.031 → 0.000.
* **One cell fired at the grid's resolution**: rung 23, `meas_kobe`, +20 dB, 0.016 → 0.047 (+0.031,
  two frames of 64).
* That rung was re-measured at 256 blocks, both channels, both SNRs:

| rung 23, 256 blocks | today | span −12…13 |
|---|---|---|
| `meas_ecoh` +20 | 0.031 | 0.035 |
| `meas_ecoh` +30 | 0.062 | 0.070 |
| `meas_kobe` +20 | 0.031 | 0.043 |
| `meas_kobe` +30 | 0.020 | 0.016 |

Worst change +0.012: inside the criterion. The 64-block cell was noise.

**`good`, 256 blocks, ±2 dB around each floor.** Criterion: crossing moves < 0.3 dB.
* rung 3: +9.83 → +9.83;
* rung 23: +5.84 → +5.84.

**Reading.** The proposal does not regress the shifted-Doppler dispersive paths or the `good` regime,
within the stated criteria. It remains a receiver default for the owner.
