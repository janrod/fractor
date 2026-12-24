# The per-rung decode cost table on a station Mac, 2026-12-14 (`passband-sim`)

Dated record; not edited after the fact. The same instrument as [the 2026-11-25 table](rung_cost_table_2026-11-25.md)
(`scripts/rung_cost_table.py`, its defaults: known-good at +20 dB@4k first, every rung bit-exact; process time, BLAS
pinned to one thread, median of 3), run on the Mac mini (Apple M2 Pro, 32 GB, Python 3.12), one of the two bench
station Macs, on `main` `a1073da9`, at 01:37–01:39 JST with no stack-sim or station process on it (checked first).
Run unattended under the owner's overnight mandate; it fills the "station Macs' models" gap in ARCHITECTURE release
readiness item 3. Raw: [`rung_cost_table_2026-12-14_mini.json`](rung_cost_table_2026-12-14_mini.json).

| rung | family | airtime s | good CPU s | good x rt | worst at | worst CPU s | worst x rt | worst symbol-iterations |
|---|---|---|---|---|---|---|---|---|
| 3 | coherent | 1.990 | 0.009 | 0.004 | -18 | 0.139 | 0.070 | 15552 |
| 10 | coherent | 3.362 | 0.015 | 0.005 | -10 | 0.125 | 0.037 | 31104 |
| 13 | coherent | 3.362 | 0.017 | 0.005 | -10 | 0.306 | 0.091 | 31104 |
| 11 | coherent | 2.764 | 0.010 | 0.004 | -14 | 0.289 | 0.105 | 31104 |
| 2 | coherent | 1.072 | 0.004 | 0.004 | -10 | 0.081 | 0.075 | 5184 |
| 12 | coherent | 1.990 | 0.010 | 0.005 | -10 | 0.225 | 0.113 | 15552 |
| 0 | coherent | 0.853 | 0.007 | 0.008 | -10 | 0.036 | 0.043 | 3888 |
| 15 | coherent | 1.306 | 0.038 | 0.029 | +5 | 0.130 | 0.099 | 10368 |
| 8 | robust | 13.264 | 0.209 | 0.016 | -14 | 0.210 | 0.016 | |
| 9 | robust | 18.164 | 0.229 | 0.013 | +10 | 0.225 | 0.012 | |
| 7 | robust | 25.563 | 0.275 | 0.011 | +10 | 0.279 | 0.011 | |
| 4 | robust | 29.676 | 0.171 | 0.006 | +0 | 0.174 | 0.006 | |
| 14 | robust | 42.762 | 0.271 | 0.006 | -18 | 0.367 | 0.009 | |
| 5 | robust | 17.724 | 0.079 | 0.004 | -14 | 0.091 | 0.005 | |
| 6 | robust | 45.756 | 0.225 | 0.005 | -14 | 0.219 | 0.005 | |

What it says: every rung's worst decode on the M2 Pro takes at most 0.113× its airtime (rung 12), against 0.119× on
the laptop's M2 Max on 2026-11-25's tree and 0.549× on the CM5 ([record](cm5_realtime_budget_2026-12-07.md)). The
coherent rungs' worst cases are 0.91–1.00× the laptop's, the robust rungs' 1.06–1.18× (rung 14 0.367 s against
0.312), so on this one-frame instrument the two Apple machines are within 20% of each other either way. Rung 1 is gone from the ladder
since 2026-12-11, so 15 rows.

Its limits: one frame a rung, one slot, not a session's windows (stack-sim's real-time runs carry those); the tree is
`a1073da9`, the commit before the decoder memory fix (`d4c2f6d3`, which removes an unread attribute and cannot move
a decode's work); the "worst at" column is where the largest decode fell on this run's grid, so it moves between
machines when two points are within noise.
