# The per-rung decode cost table, 2026-11-25 night (`passband-sim`)

An instrument for the real-time budget (BACKLOG 4c, `docs/reference/prd_realtime_budget_2026-11-25.md` §2 item 2, a
stated worst case per rung, and §2a item 3, a cost table per machine): `scripts/rung_cost_table.py`, one frame's decode
on each rung of the station's ladder (`RungLink.receive_burst`, one slot, the station's link options from the one
wiring). Known-good first: every rung decoded its +20 dB@4k frame bit-exact before any figure was taken. The worst
case is the largest decode over noise alone and the frame at +10 to -18 dB@4k. Process time, one thread (BLAS
pinned), median of 3, the laptop (Apple M2 Max), idle but for one stack-sim lane on the Mac mini. Raw:
[`rung_cost_table_2026-11-25_m2max.json`](rung_cost_table_2026-11-25_m2max.json).

| rung | family | airtime s | good CPU s | good x rt | worst at | worst CPU s | worst x rt | worst symbol-iterations |
|---|---|---|---|---|---|---|---|---|
| 3 | coherent | 1.990 | 0.009 | 0.005 | -18 | 0.143 | 0.072 | 15552 |
| 10 | coherent | 3.362 | 0.016 | 0.005 | noise | 0.133 | 0.040 | 31104 |
| 13 | coherent | 3.362 | 0.018 | 0.005 | -3 | 0.337 | 0.100 | 31104 |
| 11 | coherent | 2.764 | 0.011 | 0.004 | -6 | 0.313 | 0.113 | 31104 |
| 2 | coherent | 1.072 | 0.004 | 0.004 | -10 | 0.081 | 0.075 | 5184 |
| 1 | coherent | 0.940 | 0.004 | 0.004 | noise | 0.083 | 0.088 | 5184 |
| 12 | coherent | 1.990 | 0.011 | 0.005 | -6 | 0.237 | 0.119 | 15552 |
| 0 | coherent | 0.853 | 0.007 | 0.009 | +0 | 0.038 | 0.045 | 3888 |
| 15 | coherent | 1.306 | 0.040 | 0.030 | +5 | 0.133 | 0.101 | 10368 |
| 8 | robust | 13.264 | 0.196 | 0.015 | noise | 0.197 | 0.015 |  |
| 9 | robust | 18.164 | 0.210 | 0.012 | -6 | 0.213 | 0.012 |  |
| 7 | robust | 25.563 | 0.237 | 0.009 | +10 | 0.244 | 0.010 |  |
| 4 | robust | 29.676 | 0.156 | 0.005 | +10 | 0.152 | 0.005 |  |
| 14 | robust | 42.762 | 0.215 | 0.005 | -18 | 0.312 | 0.007 |  |
| 5 | robust | 17.724 | 0.077 | 0.004 | -3 | 0.079 | 0.004 |  |
| 6 | robust | 45.756 | 0.198 | 0.004 | -10 | 0.206 | 0.005 |  |

What it says, and its limits:
- The bare rung decode is far inside real time here: at most 0.12x a frame's airtime on the coherent rungs (rungs 11
  and 12 below their floor) and 0.015x on the robust ones. The Pi's factor against this machine is not measured here;
  the same instrument runs on the CM5 and the CM4 next (falsifier 1's machine).
- It is the rung-level core only. The station's receive path multiplies it: gate 11's lead list, the decision-directed
  retries, the anchor pass's slots, the frame-driven receiver's speculative spans. The real-time budget's worker
  prices those from this table; this record does not claim the station's receive is real-time on a Pi.
- Noise alone is not every rung's worst case: rungs 0, 11 and 13 find no preamble on noise and decode nothing; their
  worst case is a frame below its floor. The coherent rungs' worst-case symbol-iterations (`modem.decode_budget`, a
  count no machine changes) are pinned by `arq/tests/test_rung_worst_case.py`.

## A second machine: the Mac mini, Apple M2 Pro (2026-11-26 02:37, `sim`)

The same instrument on 27d793c, Python 3.12.12, process time, BLAS pinned to one thread, known-good at +20 dB@4k, median
of 3, the machine quiet (it ran after every stack-sim job, on AC). Data: `rung_cost_table_2026-11-25_m2pro.json`.

| rung | family | airtime s | good CPU s | good x rt | worst at | worst CPU s | worst x rt | worst symbol-iterations |
|---|---|---|---|---|---|---|---|---|
| 3 | coherent | 1.990 | 0.009 | 0.004 | noise | 0.138 | 0.069 | 15552 |
| 10 | coherent | 3.362 | 0.016 | 0.005 | -10 | 0.133 | 0.040 | 31104 |
| 13 | coherent | 3.362 | 0.016 | 0.005 | -10 | 0.317 | 0.094 | 31104 |
| 11 | coherent | 2.764 | 0.010 | 0.004 | -3 | 0.288 | 0.104 | 31104 |
| 2 | coherent | 1.072 | 0.004 | 0.004 | -6 | 0.073 | 0.068 | 5184 |
| 1 | coherent | 0.940 | 0.003 | 0.003 | -6 | 0.070 | 0.074 | 5184 |
| 12 | coherent | 1.990 | 0.010 | 0.005 | -6 | 0.226 | 0.113 | 15552 |
| 0 | coherent | 0.853 | 0.007 | 0.008 | +0 | 0.036 | 0.042 | 3888 |
| 15 | coherent | 1.306 | 0.038 | 0.029 | -10 | 0.129 | 0.098 | 10368 |
| 8 | robust | 13.264 | 0.189 | 0.014 | +10 | 0.196 | 0.015 | |
| 9 | robust | 18.164 | 0.205 | 0.011 | -6 | 0.205 | 0.011 | |
| 7 | robust | 25.563 | 0.232 | 0.009 | +0 | 0.240 | 0.009 | |
| 4 | robust | 29.676 | 0.149 | 0.005 | +10 | 0.149 | 0.005 | |
| 14 | robust | 42.762 | 0.208 | 0.005 | -18 | 0.308 | 0.007 | |
| 5 | robust | 17.724 | 0.077 | 0.004 | -18 | 0.079 | 0.004 | |
| 6 | robust | 45.756 | 0.191 | 0.004 | +10 | 0.196 | 0.004 | |

Each rung's worst CPU is 0.84-1.00x the laptop's (rung 1 the lowest at 0.84, rungs 2 and 11 at 0.90 and 0.92, the
rest 0.94 or above): the M2 Pro reads no slower on one thread; the symbol-iteration counts are identical (no machine
changes them). Which SNR is a rung's worst moves between the two
(rung 3: noise here, -18 dB there), because the worst cases sit within a few percent of each other across the SNR
sweep. It is not the Pi's factor; that needs the CM5 (unreachable tonight).

## Where the station's receive CPU goes, measured on the grid (2026-11-26 02:41, `stack-sim`)

The bare rung table above is the core; the station's receive multiplies it. From the 33 real-time runs of the daemon head
on the Mac mini (eleven cells, seeds 1-3, all valid; `station_daemon_2026-11-25.md` §5, §7, §10), both stations, each
window's receive CPU (`rx_cpu_s`, process time) split by its accounting (cumulative counters, differenced per window):
the detectors (the crawl detector and the coherent detection, wall time on a quiet single-threaded process) and the span
decodes (thread time). The clocks differ, so the shares are close, not exact.

| cell | receive CPU s | detection | span decodes | the rest |
|---|---|---|---|---|
| wgn20 | 14.9 | 0.60 | 0.21 | 0.19 |
| wgn10 | 33.1 | 0.51 | 0.35 | 0.14 |
| wgn0 | 52.1 | 0.50 | 0.35 | 0.16 |
| wgnm2 | 115.5 | 0.67 | 0.16 | 0.17 |
| mpg15 | 17.9 | 0.54 | 0.29 | 0.17 |
| mpg10 | 34.2 | 0.39 | 0.49 | 0.12 |
| mpg5 | 93.1 | 0.36 | 0.52 | 0.13 |
| mpm15 | 25.7 | 0.45 | 0.42 | 0.13 |
| mpm10 | 26.8 | 0.49 | 0.37 | 0.14 |
| mpp15 | 21.5 | 0.48 | 0.40 | 0.12 |
| mpp10 | 54.7 | 0.28 | 0.63 | 0.09 |
| all | 489.4 | 0.48 | 0.38 | 0.14 |

For the real-time design's worker (`prd_realtime_budget_2026-11-25.md` §7): the span decodes it would take off the
detection loop are 38% of receive CPU over the grid (16% on wgnm2, 63% on mpp10); detection, which stays on the loop
and must keep up alone, is about half. So the worker does not lower the CPU a Pi spends; it keeps a decode from holding
up detection, and the detection loop's own cost per audio second is the number falsifier 1 needs on the CM5.

## A third machine: the bench-b, Apple M1 Pro (2026-11-26 06:53, `sim`)

The same instrument on `build/4c-worker` (its rung decode unchanged from main), Python 3.13.15, process time, BLAS
pinned to one thread, median of 3, on AC. Data: `rung_cost_table_2026-11-25_m1pro.json`. Against the Mac mini (M2 Pro),
each rung's worst-case CPU is 1.15-1.34x on the coherent rungs and 1.03-1.34x on the robust ones; the worst coherent
rung reads 0.146x a frame's airtime (rung 12); the symbol-iteration counts are identical. Three Apple machines span
0.84-1.34x of the M2 Pro on one thread; none of them is the Pi, whose table still waits on the CM5.
