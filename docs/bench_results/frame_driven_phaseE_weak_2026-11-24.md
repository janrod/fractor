# Phase E, the weak leg: 5 of 5 delivered at 28.580 MHz; F1 fires on three robust control frames decoded 8 s late (2026-11-24)

Dated record; not edited after the fact. Evidence class `RF-bench`. Plan phase E
([plan](../reference/frame_driven_completion_plan_2026-11-23.md)), the weak leg the strong-path record left
([record](frame_driven_phaseE_bench_2026-11-24.md)); the owner's yes for 28.580 MHz, 2026-11-24.

**Setup.** IC-7300 (Mac mini) and FTX-1F (bench-b, on its battery, 12.32 → 12.18 V) into dummy loads, 28.580 MHz
PKTUSB, receivers IC ATT 20 / preamp off, FTX ATT 12 / preamp off; IC RFPOWER 2/255 (the rig's output floor), FTX 0.11
(~1.1 W). Two-way tone check before the first session, read with a new reader (`tone_snr4k.py`, self-test within 0.5 dB
from -15 to +10 dB@4k with a steady -15 dB@4k spur in the band): IC→FTX -9.4, FTX→IC -12.2 dB@4k (11-22 night -7/-12,
11-23 -4/-9). Both stations seeded to a 2.5 s declared turnaround before every session (`reply_pred_s` 2.50 on every
window of both ends, checked). Candidate `be7deda` with `FRACTOR_SHAPE_DECODE=dack`, which lacks the efirst fix made the
same afternoon (`398f40d`); main `2f6fc66` as the control. 3 kB, cap 1500 s. Driver `fd_bench_W.zsh` (falsifiers in its
header before any key-down), the control s297 flown by a chain on the bench-b after the laptop left (`bbchain.zsh`).

| session | build | initiator | delivered | span | retransmits |
|---|---|---|---|---|---|
| s293 | candidate | IC-7300 | 3072 B bit-exact | 19 min | 0 |
| s294 | candidate | FTX-1F | 3072 B bit-exact | 8 min | 0 |
| s295 | candidate | IC-7300 | 3072 B bit-exact | 18 min | 0 |
| s296 | candidate | FTX-1F | 3072 B bit-exact | 9 min | 0 |
| s297 | main | IC-7300 | 3072 B bit-exact | 13 min | 0 |

| falsifier | candidate (s293-s296) | main (s297) |
|---|---|---|
| D, delivery | holds, 4 of 4 | 1 of 1 |
| F1, robust decode lag (median <= 1.0 s, p95 <= 2.0 s) | **fires**: 38 windows, median 0.28 s, p95 8.15 s, max 28.5 s | holds: 7 windows, p95 0.39 s |
| F2, the opening | fires: 0 of 4 on the first CONNECT (2 keyed each), 22.6 s from the first CONNECT | fires: 0 of 1, 23.1 s |
| F4, ourselves | holds: no overlap > 1 s, no window searched our own key-down | holds |

F2 on the weak path fires on every build (main 0/6 before today), phase H's. The span clause of the header (initiators
hear at least half their in-session reply windows) is not yet scored.

**A scorer defect, fixed before this reading.** The bench scorer flagged s293's window 7 as searching 7.8 s of its own
key-down. The station logs `window_open_mono` already back-dated by the gapless lookback it was granted, and the scorer
subtracted `lookback_s` again; the window's search began 18.7 s after its key-up (the station clips at
`KEYUP_GUARD_S`). Fixed in `fd/fd_bench_score.py`; the strong-path reading is unchanged by it.

## F1's tail: three robust control frames, each decoded 8.1 s after it left the air

All three windows behind the tail are rung-5 lean control frames (KEEPALIVE, DISCONNECT; 3.96 s on air), heard by the
crawl detector, each decode run about 8.1 s after the frame's off-air end (s293 initiator window 6: end 19.53 s, decoded
at 27.6 s; s296 responder window 5: end 18.52 s, decoded at 26.6 s; s293 window 10 likewise, 28.5 s). The decode that
heard each was the one scheduled for a ~11.8 s candidate; no decode at the lean candidate's end ran or missed in the
window trace, although the detector's candidates are sorted shortest first and capped at six. Whether the detection
fired late or the lean entry was dropped needs the window's audio (dumps were off). In stack-sim the tail is absent: on
the B3 grid (bench-b, seeds 1-3) the `dack` arm's robust lags peak at 1.29 s (31 windows), main's at 0.44 s (37).

Next: re-fly the weak leg with `FRACTOR_DUMP_ALL_RX=1` on the merge candidate and replay the slow windows
(`scripts/fd_replay.py`).
