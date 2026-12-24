# A CONNECT's window priced for the CONNECT just keyed; establishment inside Pat's connect timeout (2026-10-25)

Dated record; not edited after the fact. Evidence class `sim` (protosim's replay channel with the real `TurnSession`
and `AdaptiveLink`). Answers BACKLOG 3f, found on deep re-fly 6 ([`refly6_connect_at_depth_2026-10-25.md`](refly6_connect_at_depth_2026-10-25.md)):
the first CONNECT went unheard, the FTX-1F listened 85.8 s before re-keying, and Pat's connect timeout (157 s) expired.

## The defect

H-ctl prices a CONNECT's reply window from the CONNECT the link keyed last (`AdaptiveLink.cold_start_airtime_s`, "as
ARDOP sizes each connect repeat to its reply"). The session built the CONNECT action, and its window, before the link
keyed it, so the first CONNECT was priced as "no CONNECT yet" (the ladder's worst frame, 85.6 s) and every retry for
the attempt before it (traced: 85.6 s, then 3.1 s for every coherent retry). `TurnSession.reprice_connect` re-prices the
window right after keying, in the station (`station_v0_03.live`) and the wall-clock sim. A defect fix restoring H-ctl's
stated intent; not gated.

## Results

Same seeds, before and after (`scripts/run_unconfirmed_connect.py`, 8 seeds, one-shot sessions): `static-15-robust`
median 477 → 397 s (0.83x), `s-4-ba4r` 418 → 332 s (0.79x), every other scenario 1.00x, 0 violations, every session
bit-exact. The stream liveness matrix is unchanged (383 of 384 outside the blackout); the gate passed (2187).

Establishment time in Pat-shaped stream sessions (`scripts/run_connect_time.py`, 16 seeds; seconds from the session's
start to its open):

| scenario | before | after | over Pat's 157 s, before → after |
|---|---|---|---|
| `static-15-robust` | 175.2 s | 94.5 s | 16 → 0 of 16 |
| `s-4-ba4r` | 117.4 s | 31.1 s | 0 → 0 |
| `s0-ba3r` | 29.9 s (max 117.4) | 29.9 s (max 30.7) | 0 → 0 |
| `static+4`, `h6-static0`, `fade+6-to--6@10s` | 5.1 s | 5.1 s | 0 → 0 |

## What is left

On the radios Pat's clock also covers the station's start-up: the TNC starts a station per session, and its drive
calibration, CW ID and listen-before-talk took 41 s before the first CONNECT on re-fly 6. At -15 dB that is about
94.5 + 41 = 136 s against 157, a 21 s margin. Calibrating once per TNC process instead of once per session would recover
it; that changes a station behaviour and is the owner's call. Not flown.
