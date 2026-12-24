# Phase E, the weak-leg re-fly with every window dumped: two defects found, one fixed and re-flown (2026-11-25)

Dated record; not edited after the fact. Evidence class `RF-bench`, with offline replays of the dumped windows (`sim` on
recorded audio). Plan phase E ([plan](../reference/frame_driven_completion_plan_2026-11-23.md)); the re-fly yesterday's
F1 tail asked for ([record](frame_driven_phaseE_weak_2026-11-24.md)). Owner 2026-11-25: the merge bar is four items (this
re-fly one of them), 28.580 MHz today, radios off afterwards.

**Setup.** As 2026-11-24's weak leg: IC-7300 (Mac mini) and FTX-1F (bench-b) into dummy loads, 28.580 MHz PKTUSB, IC
RFPOWER 2/255 ATT 20 preamp off, FTX 0.11 ATT 12 preamp off; tones IC→FTX −9.4 / −10.1, FTX→IC −10.2 / −11.3 dB@4k before
each leg (11-24: −9.4 / −12.2). Both stations seeded to a 2.5 s declared turnaround. 3 kB, cap 1500 s.
`FRACTOR_DUMP_ALL_RX=1` on the candidate (every window's audio and opening link). Drivers `fd_bench_W2.zsh` and
`fd_bench_W3.zsh`, falsifiers in their headers before any key-down (`~/fractor-bench-data/2026-11-25_bench/`).

| session | build | initiator | delivered | span | initiator retransmits |
|---|---|---|---|---|---|
| s298 | candidate `f01733c` | IC-7300 | 3072 B bit-exact | 699 s | 7 |
| s299 | candidate `f01733c` | FTX-1F | 3072 B bit-exact | 492 s | 0 |
| s300 | candidate `f01733c` | IC-7300 | 3072 B bit-exact | 873 s | 0 |
| s301 | candidate `f01733c` | FTX-1F | 3072 B bit-exact | 492 s | 0 |
| s302 | main `2f6fc66` | IC-7300 | 3072 B bit-exact | 919 s | 0 |
| s303 | fixed `79544c4` | IC-7300 | 3072 B bit-exact | 332 s | 1 |
| s304 | fixed `79544c4` | FTX-1F | 3072 B bit-exact | 430 s | 3 |

| falsifier | candidate s298–s301 | main s302 | fixed s303–s304 |
|---|---|---|---|
| D, delivery | holds, 4 of 4 | 1 of 1 | holds, 2 of 2 |
| F1, robust lag (median ≤ 1.0 s, p95 ≤ 2.0 s) | **fires**: 36 windows, median −1.80, p95 4.07, max 25.45 s | **fires**: 10 windows, p95 8.21 s (a DISCONNECT) | holds: 16 windows, median 0.30, p95 0.42, max 8.20 s |
| F2, the opening | fires, 0 of 4 (phase H, every build) | fires, 0 of 1 | fires, 0 of 2 |
| F4, ourselves | holds | **fires**: one 4.55 s overlap | holds |
| the fix's own clause (no robust window > 2.0 s late where its replay resolves within 0.5 s) | — | — | holds |

Negative lags are the stamp's: a multi-frame robust window stamps its resolve at the first confirmed frame, while the
window closes after the burst's end (s298 responder window 4: closed 0.66 s after the burst).

**s298's retransmits are the path.** The responder replied on rung 7 (25.6 s frames) and the initiator's three 72–81 s
windows over them heard nothing; the ungated whole-window reference (`scripts/fd_diff.py`) decodes nothing there either
(10 of 10 windows `same`), so main's receiver would miss them too.

## Defect 1, fixed: the detected-ACK search re-searched the window

s298's initiator window 9 ran ten speculative detected-ACK searches at the reply shapes' ends (2.0–15.4 s), each over the
window from its opening, each computing the full 12 s lag range for all five ACK lengths: 1.7–5.0 s of CPU apiece on the
laptop, 25 s in 30 s of audio, so the KEEPALIVE's own decode (0.03 s) resolved 3.6 s after the frame; replayed with
unlimited CPU the window resolves on time, at wall speed it reproduces the live stop. Fixed in `79544c4` (the search made
incremental within a window, exact: 221 calls on s298's dumps, 8 true detections, 0 mismatches, worst relative difference
1.4e-15, CPU 162.6 → 10.6 s; window 9 50.0 → 8.7 s CPU, every window's frames and stop unchanged). On the CM5 the same
window 0.97 → 0.52 of real time and on time ([record](frame_driven_phaseF_cm5_2026-11-25.md)).

## Defect 2, open: robust control frames the detector misses near the floor wait for a later decode

s300 initiator window 10 and s301 initiator window 5 (registered lags 14.8 and 25.5 s): a KEEPALIVE on rung 5 at −14.6
and −11.5 dB@4k first decodes once the span reaches 25 s and 12 s, but the crawl detector caught only a 3.96 s fragment
(s300) or nothing until 43.7 s (s301), and under `dack` no decode sits at a control frame's end, so each waited for the
window's expected-end decode or a later detection: heard 20–31 s after it was decodable. With unlimited CPU the replay is
as late (the schedule, not the machine; the fix does not touch it). The `own` arm, replayed at wall speed, cures s301's
partly (43.8 → 20.5 s) and not s300's (the peer's reply came later than the shapes are timed for). s304's 8.2 s
DISCONNECT is the same class (replay as late, 0.53 s of decode CPU). Main shares the class on this path (s302's 8.2 s
DISCONNECT); the candidate's worst cases are longer. Owner 2026-11-25: fix before the merge (Research → Gate first).
