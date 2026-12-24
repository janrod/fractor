# H-overlap: rules R and Y against the PRD's falsifier (2026-10-24)

Dated record; not edited after the fact. Evidence class `sim` (protosim's replay channel, the real `TurnSession` and
`AdaptiveLink`, Pat-shaped stream sessions). Owner decision 2026-10-24: build R + Y behind switches, falsifier
first, default-on only if they pass. The falsifier is [`prd_insession_collision_2026-10-23.md`](../reference/prd_insession_collision_2026-10-23.md)
§4: no interval with both ends keyed, every session bit-exact, the median session time at zero injected delay within
1.10x of today's.

## Why not option A as written

Option A sizes the initiator's recovery timer to the peer's reply frame, its measured reply latency and a guard. That
is already the code: `_listen_for` adds `turnaround_s`, which carries the slower end's declared, measured reply latency
(A5, default-on since 2026-10-19). A timer cannot cover a late resolution of 5-20 s; the initiator re-keys on time,
into the late reply. The bench's three collision mechanisms needed rules instead:

- **R, `TurnConfig.defer_late_reply`.** A reply to a burst we heard, ready after the peer's listen ceiling for it (our
  burst plus `turnaround_s` plus the guard, times 1.75 when the peer is the responder), is withdrawn; this end
  listens and answers the peer's repeat. Never applied to the initiator's CONNECT or to teardown.
- **Y, `TurnConfig.responder_answers_only`.** Once the session is confirmed, the responder never keys on its own
  silence (ARDOP's IRS "transmits only in answer to the ISS"); only the initiator re-keys.

## Two defects the falsifier found in the first builds

1. R rolled back `_max_sent_abs` when it withdrew a KEEPALIVE, to an older DATA build's mark, below chunks that had
   flown; every later ack then read as impossible progress and a session live-locked for 6137 s. Now R rolls back
   only a DATA burst built that turn (test `test_withdrawing_a_keepalive_does_not_lower_the_sent_high_water_mark`).
2. Y applied before the session was confirmed: a lost CONNECT_ACK was never re-keyed and 6 of 32 sessions never
   opened. Now Y waits for confirmation.

## Results

`scripts/run_overlap_falsifier.py`: static -3 and -6 dB@4k, robust control, 2 kB, 8 seeds; arms: no injected delay;
the responder or the initiator resolving up to 20 s late on 30% of windows; 10% of frames lost. Overlaps counted when
both stations were keyed for more than 0.5 s.

| rules | runs complete | bit-exact | both-keyed intervals (seconds) | median, no delay, -3 / -6 dB |
|---|---|---|---|---|
| off (today) | 64/64 | 64/64 | 27 (121.2 s), all in the late arms | 1356 / 1684 s |
| R | 64/64 | 64/64 | 2 (8.3 s), late initiator at -3 dB | 1356 / 1684 s (1.00x) |
| Y | 64/64 | 64/64 | 25 (109.7 s) | 1484 / 1685 s (1.09x / 1.00x) |
| **R + Y** | **64/64** | **64/64** | **1 (4.2 s)** | **1484 / 1685 s (1.09x / 1.00x)** |

With a late responder R + Y is slower (median 2252 against 1690 s at -3 dB): the withdrawn replies wait for the
initiator's repeat. The PRD's time bar is set at zero injected delay.

**The remaining interval** (R + Y, late initiator, -3 dB, seed 6) is establishment, where Y is deliberately off: the
initiator missed the CONNECT_ACK, the responder re-keyed it at 177.1 s (17.7 s on air), and the initiator's own
recovery keyed at 183.1 s. There was no reply for R to withdraw.

**Verdict against the PRD's bar:** R + Y passes delivery and time, and fails "no interval" by one 4.2 s interval in
establishment. Both switches stay off pending the owner.
