# The frame-driven receiver on the bench: falsifiers 1, 2 and 4 (2026-11-22)

Dated record; not edited after the fact. Evidence class `RF-bench`. PRD
[`prd_frame_driven_receiver_2026-11-22.md`](../reference/prd_frame_driven_receiver_2026-11-22.md) §5, falsifiers
written before the build; copied into the driver (`~/fractor-bench-data/2026-11-22_bench/fd_bench.zsh`) before the run.

## Setup

- **Build:** both stations on `rx/frame-driven-step4` @ `4f8aa30`, the frame-driven receiver with its two
  detection fixes (the confirmation's ±0.1 s search, `2339fb4`; a confirmed in-burst start counted as the burst's
  next frame, `9dc1ad0`). Falsifier 7 had fired on its presence leg and falsifier 5 in session before this run; it
  flew anyway, because the bench measures the opening and the decode lag, the problem the rewrite is for.
- **Rigs:** IC-7300 (Mac mini) 35 W and FTX-1F (bench-b) 5 W, into the dummy loads, 50.535 MHz PKTUSB (an
  owner-approved band), dial read back before the run. Shipped defaults, `.env` antenna `dummy`.
- **Checks before the run:** the station dry run (`WIRING OK`) on both machines; the two-way keyed tone check
  (`tone2.sh`): the tone 48 dB over the in-band median IC-7300 → FTX-1F and 52 dB the other way, both rigs read
  back unkeyed.
- **Sessions:** s252–s261, 20 kB text, alternating FTX-1F → IC-7300 first. FTX-1F battery 12.39 V throughout.
- **Scorer:** `fd/fd_bench_score.py`, checked first on today's sessions on the previous build (s244–s251).

## Falsifiers as written, and how they were read

1. **Decode lag:** wrong if over ten 20 kB sessions (five each way) the median `decode_lag_s` of any frame family
   (coherent, robust) exceeds 1.0 s, or its 95th percentile exceeds 2.0 s. The build logs no `decode_lag_s`; it is
   read as `turn_timing.burst_end_to_resolve_s` per window that heard a frame (the window's resolution after the
   decoded burst's off-air end), family from the window's `rung_used`.
2. **The opening:** wrong if fewer than 9 of 10 connect on the first CONNECT, or the median opening exceeds 30 s.
   The opening is read two ways, both reported: from the first CONNECT to the first DATA key-down, and from the
   initiator's start (its drive-calibration ramp included).
3. **Ourselves:** wrong if any frame is decoded from the station's own key-down (read as: a window whose search
   starts before its own last key-up), or any key-down overlaps the peer's by more than 1 s.

## Results

| | previous build (s244–s251, today) | frame-driven (s252–s261) |
|---|---|---|
| delivered bit-exact | 8 of 8 | 10 of 10 (3 key-downs each, 0 retransmits) |
| connected on the first CONNECT | 0 of 8 | **10 of 10** |
| opening, first CONNECT → DATA (median) | 26.5 s | **5.05 s** (4.9–5.2 s) |
| opening, initiator start → DATA (median) | 66.6 s | 41.6 s |
| coherent decode lag, median / p95 / max | 0.15 / 2.14 / 2.72 s (29 windows) | **0.01 / 0.09 / 0.12 s** (50 windows) |
| robust decode lag | −2.00 / 0.21 s (26 windows) | no robust frame received |
| windows searching their own key-down | 1 (s246, 1.81 s) | none |
| longest key-down overlap | 0.00 s | 0.01 s |

- **Falsifier 1 holds** for the coherent family. The robust family was not exercised: on this path every frame
  stayed coherent, so its bar is unmeasured on the bench.
- **Falsifier 2 holds** on its first clause (10 of 10) and, read from the first CONNECT, on its second (5.05 s).
  Read from the initiator's start it fires (41.6 s), most of it the drive-calibration ramp before the first CONNECT.
  The PRD's baseline (104–222 s) matches neither reading of today's previous-build sessions (26.5 s / 66.6 s); the
  owner picks the reading.
- **Falsifier 4 holds.**

## What this does not show

A strong path into dummy loads: no weak or fading channel and no robust frame. Falsifier 7 (coherent presence under
`moderate` fading near the floor) fired in `passband-sim`, and falsifiers 3, 5 and 6 are `stack-sim`; this record
does not bear on them.
