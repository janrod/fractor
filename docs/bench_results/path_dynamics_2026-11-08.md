# How fast real HF paths move: a path decorrelates in about 5 minutes and wanders ±4 dB (2026-11-08)

Dated record; not edited after the fact. Evidence class `real-HF` (the KiwiSDR corpus, re-read). For the stack-sim
medium's scenarios ([PRD](../reference/prd_stack_sim_2026-11-08.md) §4). Supersedes the 2026-09-21 first figure in
`RESULTS.md` (daegu 6.9 dB in 54 min, three samples).

**Method.** `scripts/stacksim/path_dynamics.py` over every `results/active_sounding/*/decodes.json`: a decoded
block's in-burst SNR@4k (`snr_method == "inburst"`; noise-gap estimates excluded) at its key-on time, normalised to
100 W by the block's measured mean power. One receiver on one band in one UTC day is a path trace, across sessions.
For every pair of readings on a trace, |ΔSNR| is binned by the time between them.

**1611 readings on 156 path-days** (23.6% of the 6836 attempted blocks gave a reading; the rest did not decode).

| lag | pairs | median \|ΔSNR\| dB | 90th percentile | max |
|---|---|---|---|---|
| < 2 min | 904 | 2.06 | 7.49 | 17.59 |
| 2–5 min | 1227 | 3.15 | 9.03 | 26.60 |
| 5–15 min | 2255 | 4.00 | 10.56 | 21.57 |
| 15–30 min | 2206 | 3.92 | 10.95 | 26.45 |
| 30–60 min | 2870 | 4.12 | 10.88 | 24.84 |
| 1–2 h | 2363 | 4.43 | 11.01 | 24.60 |
| 2–4 h | 590 | 5.80 | 14.36 | 21.86 |

* **The path decorrelates within about 5 minutes and then wanders:** the median change saturates near 4 dB from
  5 minutes to 2 hours, and 1 change in 10 is 10 dB or more. As a stationary wander that is σ ≈ 4.2 dB with a
  correlation time of ≈ 3–4 min (from the median's rise between the 2–5 and 5–15 minute bins). Beyond 2 hours
  the diurnal trend adds to it.
* **The estimator's share:** consecutive readings of the **same rung** under 60 s apart differ by a median 1.05 dB
  (p90 5.94, n = 67); of **different rungs**, 1.87 dB (n = 255), so the rung-dependent estimate adds ≈ 0.8 dB.
* **This understates the movement.** Only decoded blocks report an SNR, so a fade below a rung's floor is
  invisible; the deep tail is censored.
* **The library:** 73 traces with ≥ 6 readings over ≥ 20 min (`results/stacksim/paths/library.json`), the longest
  the 40 m runs of 2026-10-08/09 (14–22 h) and the 20 m evening of 2026-11-07 (New Zealand +11 … −9 dB@4k in its
  first two hours). Traces have gaps (the 2026-11-07 ones from minute 117 to 549); a replay window stays inside a
  dense stretch.
