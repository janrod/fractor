# The real-time budget on the CM5 (Pi 5): the cost table, and 4c step (b)'s falsifier 4 (2026-12-07)

Dated record; not edited after the fact. Evidence class `passband-sim` on named hardware (the cost table) and `RF-bench`
audio replayed through the live receiver on the Pi (the windows). BACKLOG 4c, G4; the real-time budget's PRD
(`docs/reference/prd_realtime_budget_2026-11-25.md`) §2a item 3 and §5 item 1, which step (b)'s §9 carried as its
falsifier 4 "on the CM5, when reachable". The CM5 had been unreachable since 2026-11-26; it joined the tailnet on 2026-12-07.
The registration (`~/fractor-bench-data/pi5/ct_2026-12-07/header.txt`) was written at 05:36 JST before any replay, and
amended twice (05:40, 05:47) before any reading of the input the amendment named; the data, the drivers and the scorer
(`score.py`, every figure below) are in the same folder.

**Machine.** CM5 Lite in a ClockworkPi uConsole: Debian 12, Python 3.11.2, numpy 2.4.6, scipy 1.17.1. On mains, governor
`performance` for the runs and `ondemand` restored after, never throttled (33–52 °C). BLAS pinned to one thread; each
lane `taskset` to one core.

## A. The per-rung cost table on the CM5 (`main` f4a0cc08)

`scripts/rung_cost_table.py` with its defaults: known-good at +20 dB@4k first (16 of 16 decoded bit-exact), process
time, median of 3. Raw: [`rung_cost_table_2026-12-07_cm5.json`](rung_cost_table_2026-12-07_cm5.json). The M2 Max column
is the 2026-11-25 table ([record](rung_cost_table_2026-11-25.md)), on that day's tree, so the ratio mixes the machine
with eleven days of code; a same-tree laptop run is owed and was not made (the laptop was busy).

| rung | family | airtime s | good x rt | worst at | worst CPU s | worst x rt | M2 Max worst x rt | ratio |
|---|---|---|---|---|---|---|---|---|
| 3 | coherent | 1.990 | 0.015 | -18 | 0.705 | 0.354 | 0.072 | 4.9 |
| 10 | coherent | 3.362 | 0.016 | -10 | 0.388 | 0.115 | 0.040 | 2.9 |
| 13 | coherent | 3.362 | 0.016 | -10 | 1.524 | 0.453 | 0.100 | 4.5 |
| 11 | coherent | 2.764 | 0.014 | -14 | 1.490 | 0.539 | 0.113 | 4.8 |
| 2 | coherent | 1.072 | 0.013 | -18 | 0.303 | 0.283 | 0.075 | 3.8 |
| 1 | coherent | 0.940 | 0.012 | -3 | 0.280 | 0.297 | 0.088 | 3.4 |
| 12 | coherent | 1.990 | 0.019 | noise | 1.093 | 0.549 | 0.119 | 4.6 |
| 0 | coherent | 0.853 | 0.027 | -6 | 0.111 | 0.131 | 0.045 | 2.9 |
| 15 | coherent | 1.306 | 0.092 | +5 | 0.383 | 0.293 | 0.101 | 2.9 |
| 8 | robust | 13.264 | 0.047 | +10 | 0.618 | 0.047 | 0.015 | 3.1 |
| 9 | robust | 18.164 | 0.038 | -10 | 0.690 | 0.038 | 0.012 | 3.2 |
| 7 | robust | 25.563 | 0.038 | +10 | 0.959 | 0.038 | 0.010 | 3.8 |
| 4 | robust | 29.676 | 0.018 | -14 | 0.529 | 0.018 | 0.005 | 3.6 |
| 14 | robust | 42.762 | 0.026 | -18 | 1.421 | 0.033 | 0.007 | 4.7 |
| 5 | robust | 17.724 | 0.016 | -3 | 0.321 | 0.018 | 0.004 | 4.5 |
| 6 | robust | 45.756 | 0.021 | -14 | 0.988 | 0.022 | 0.005 | 4.4 |

Every rung's bare decode is inside real time on the CM5: the worst is rung 12 over noise at 0.549 of its airtime, then
rung 11 below its floor at 0.539. The worst cases run 2.9–4.9x the M2 Max's, against the ~2x the whole receive measured
on 2026-11-22 (`wsr/pi5-measure`, unmerged): the failed decodes are where the Pi falls furthest behind (hypothesis: the
turbo equalizer's banded designs, 73% of the coherent passes' time in the profile below, scale with the A76's memory system more than the
envelope's good decodes do).

## B. Falsifier 4: every replayed window ≤ 1.0x real time, the median ≤ 0.5x

**Inputs, as amended before reading.** Phase F's inputs could not be used on today's tree, and both substitutes are
newer, not easier:
- The in-session windows of s298 (2026-11-25) do not restore: the dumped `AdaptiveLink` lacks `_peer_cmd` (v9). In
  their place, every window of the 2026-12-05 night bench ([record](night_bench_2026-12-05.md)): s400–s407 on the strong
  path (rungs 3, 10, 12) and s410–s413 on DS4's deep path (−15 dB@4k, rungs 7 and 14), both ends, replayed on the dumps'
  own tree `c554a33e` (all of 4c; the receive code to f4a0cc08 differs by 71 lines in `arq/streaming_rx.py` and
  `arq/turn.py`) through `scripts/fd_replay.py`'s `replay()` at `--realtime 1.0`.
- The idle windows s241–s251 (2026-11-22) are frame v8 and never resolve on v9 (s241 ran its 79 s without a CONNECT). In
  their place, the twelve 12-05 responders' idle windows (`resp_connect_1.npy`), on f4a0cc08, two passes.
- Control: each window's live frames and live stop, from the bench logs. Keep-up is receive CPU per audio second (the
  in-session replay's link restore subtracted, as phase F defined it).

| set | windows | median | p90 | max | over 1.0 | frames vs live |
|---|---|---|---|---|---|---|
| idle pass 1 (f4a0cc08) | 12 | 0.310 | | 0.488 | 0 | 12 of 12 CONNECT, each stop within 0.25 s |
| idle pass 2 (f4a0cc08) | 12 | 0.291 | | 0.438 | 0 | the same |
| in session, strong (c554a33e) | 64 | 0.292 | 0.636 | **1.366** | **2** | none fewer |
| in session, deep (c554a33e) | 48 | 0.351 | 0.628 | 0.959 | 0 | none fewer |

Not counted: 48 windows the replay tool cannot run, each a responder's last four windows after its session closed
(`streaming poll budget exhausted`, elapsed already past the ceiling: the dump ends at the live stop and the closing
listen looks past it). Phase F met and excluded the same class.

**Falsifier 4 fires by its letter**, on two windows: s401 and s402, the responder's first DATA window (`resp_win_2`),
1.317x and 1.366x (5.17 and 5.25 s of CPU on 3.93 and 3.84 s of audio). The medians and the idle set hold; nothing was
lost against live.

**Traced (s401 `resp_win_2`, profiled on the CM5).** The first DATA came on rung 10 (3.36 s), not the anchor. The
detector confirmed its preamble at 0.14 s and the receiver scheduled a detected-first decode at each candidate frame end
(`_coherent_trigger`: one per `coh_k1s`): rung 3's at 2.28 s, rung 10's at 3.66 s. Rung 3's decode ran on the first
2.1 s of a rung-10 frame still keying, failed its CRC and spent the full turbo budget (three coherent passes; the
banded equalizer designs 5.3 of 7.3 s under the profiler); rung 10's then heard the frame. On the live Mac the window
cost 1.48 s (s402 1.51 s) against 0.28 s for s400, whose first DATA was on rung 3. The receiver already skips this
failure for expected-frame decodes (`_fd_late_frame_detected`: "this decode would fail at full price first (80
equalizer passes, ~2.5 s on an M2 Pro)"); the detected-first schedule has no such check.

**What it costs in time.** At `--realtime 1.0` the decode of a window ends after the audio does by (wall − audio):

| set | median | worst |
|---|---|---|
| strong | 0.11 s | 3.62 s (s402 `resp_win_2`), 3.46 s (s401 `resp_win_2`), 2.05 s (s404 `resp_win_4`, a DISCONNECT) |
| deep | 0.94 s | 9.15 s (s410 `init_win_2`, a robust KEEPALIVE: 7 span decodes, 6 failed, 13.5 s of them), 6.07 s (s411 `init_win_3`, a detected ACK) |

So the CM5 holds the receive CPU on average but resolves a window seconds late wherever failed decodes queue: the
first-DATA case on the strong path, the robust span decodes and detected-ACK windows on the deep one (most deep
detected-ACK windows carry one failed span decode, 3.5–4.2 s of it). Whether a reply then misses its declared slot is
§5 item 3 (the slot), which this replay does not measure; the 3.5 s against a ~1 s turnaround on the strong path
suggests it would.

## What it means

- The Pi 5 decodes every rung in real time and keeps up on average (median 0.29–0.35 of real time in every set); it is
  failed decodes, run to full budget, that put single windows over real time and resolutions seconds late.
- The lever named here is the receiver's schedule, not the Rust port: a detected-first decode at a shorter candidate's
  end while the frame is still keying cannot pass. Skipping it as the expected-frame path already does would remove both
  windows over 1.0x (hypothesis, not built: a receiver behaviour change, the owner's gate). The deep path's failed span
  decodes are the same question at depth.
- The Rust kernels would shorten every failed decode 2.1–2.5x on this CPU (equalizer and LDPC, 2026-11-22) but leave
  the schedule that runs them.

## Lines the main stream would change

- BACKLOG 4c: the CM5 cost table and falsifier 4 read (this record): F4 fired by its letter on two strong first-DATA
  windows (1.32x, 1.37x), traced to a detected-first decode at a shorter rung's end; medians hold.
- RESULTS (G4 / real time): the CM5's per-rung worst cases (≤ 0.55x) and in-session medians (0.29–0.35x), `passband-sim`
  and `RF-bench` audio on named hardware.
