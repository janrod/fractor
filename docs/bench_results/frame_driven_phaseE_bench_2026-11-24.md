# Phase E: the candidate on the bench — the opening holds 10 of 10, F4 fires once on a slow final decode (2026-11-24)

Dated record; not edited after the fact. Evidence class `RF-bench`. Plan phase E
([plan](../reference/frame_driven_completion_plan_2026-11-23.md)); falsifiers F1, F2, F4 of
[`prd_frame_driven_receiver_2026-11-22.md`](../reference/prd_frame_driven_receiver_2026-11-22.md) §5, read as the
2026-11-22 bench read them ([record](frame_driven_bench_step5_2026-11-22.md)).

**Setup.** IC-7300 on the Mac mini (35 W), FTX-1F on the bench-b (5 W, battery 12.67 → 12.32 V over the run), both
into dummy loads, 50.535 MHz PKTUSB (the owner's yes for 6 m, 2026-11-24). Candidate `rx/frame-driven-step12` @
`be7deda` with `FRACTOR_SHAPE_DECODE=dack` on both stations (the owner's B3 choice; identical in behaviour to the arm
made default), s281–s290, alternating FTX-1F → IC-7300 first; main `2f6fc66` shipped, s291 (FTX init) and s292 (IC
init). 20 kB each. Two-way keyed tone check before the first session: IC-7300 → FTX-1F 26.8 dB (at 9.4 W, the tone
tool's 10 W ceiling), FTX-1F → IC-7300 31.3 dB, both pass. Drivers `fd_bench_E.zsh`, `leg.sh`, scorer
`fd/fd_bench_score.py` (reproduces the 11-22 readings on s262–s267 first), in `~/fractor-bench-data/2026-11-24_bench/`
on the laptop.

| | candidate (10 sessions) | main (2 controls) |
|---|---|---|
| delivered bit-exact | 10 of 10 | 2 of 2 |
| first CONNECT heard | **10 of 10** | 0 of 2 (2 and 3 CONNECTs keyed) |
| opening, from the first CONNECT (median) | 5.1 s | 68.4 s (38.5, 98.2) |
| opening, from the initiator's start (median; includes drive calibration) | 41.7 s | 104.9 s |
| coherent decode lag (`burst_end_to_resolve_s`), median / p95 / max | 0.02 / 0.26 / 0.94 s (50 windows) | 0.12 / 0.26 / 0.26 s (7) |
| overlaps > 1 s | **1** (s285, 2.27 s) | 0 |

- **F1 holds** (median ≤ 1.0 s, p95 ≤ 2.0 s per family; no robust window on the candidate).
- **F2 holds** read from the first CONNECT (10 of 10, median 5.1 s); from the initiator's start the 30 s clause fires,
  as on 11-22 (drive calibration precedes the first CONNECT).
- **F4 fires** on s285.

## s285: a 10.4 s final decode, then a reply into the initiator's on-time resend

Wall clocks of the two machines (offset unmeasured; NTP): the FTX-1F's burst 72.69–87.03 s; the IC-7300's window
(ceiling 6.06 s) ran 26.0 s and closed at 98.27 s, heard 1 frame, resolved on an announced end; its final decode was
**rung 2 over 25 slots, 10.36 s of CPU** (`resolve_to_close_s` 11.34 s, `burst_end` unstamped). The FTX-1F's window
closed at its 3.46 s ceiling plus rule 5's look (93.38 s) and resent at 93.53 s; the IC-7300 keyed its reply at 98.32 s,
2.27 s into the resend. The resend decoded 25 of 25 at rung 2 in the IC-7300's next window. It is the mechanism of
the B3 grid's one overlap ([record](shape_decode_grid_2026-11-24.md)), now on real radios on the static path, and the
target of [`prd_final_decode_budget_2026-11-24.md`](../reference/prd_final_decode_budget_2026-11-24.md).

**Open, a trace owed:** the first decode failed 24 of 25 slots on a static path at ~12 dB (the dumped window's level
0.0143 against 0.0036 of noise) where the resend decoded all 25. The burst was confirmed only at 14.56 s into a
14.7 s burst; a span placed from that trigger is the hypothesis, untested. The window is dumped
(`s285/resp/resp_slow_1.npy`); a bare `AdaptiveLink` decodes it at rung 3, not the station's commanded rung 2, so the
replay needs the window's link state.

Across the candidate's 50 coherent windows the post-resolve time never passed 0.94 s except s285's.
