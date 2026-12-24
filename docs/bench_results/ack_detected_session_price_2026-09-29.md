# What a detected ACK is worth to a whole session — 2026-09-29 (`sim`, protosim)

**Question** (`prd_ack_ir_2026-09-29.md`, owner gate 2026-09-29: build and prove, ship call on
delivered goodput). The chain measurement showed a known-sequence ACK can be 0.54 s instead of
1.99 s on rung 8 and 12.7 s instead of 53.9 s on rung 18. Does that move delivered data?

**Method.** `python -m arq.protosim run --ack-model detected`, paired seed for seed against the
default (`frame`). The real station code runs unchanged; only the radio stand-in (`StatRung`)
re-prices a key-down whose every frame is an acknowledgement with an empty loss bitmap
(ACK or KEEPALIVE, `seq == 0`) to the chain-measured detected-ACK length for the keyed rung's
declared floor plus the 0.41 s keying bracket (`protosim.detected_ack_s`). The frame's fate is
still drawn from the rung's own FER.

**Finding before the result.** The acknowledgement in this protocol rides **KEEPALIVE**, not
ACK: a turn with nothing to send answers with a KEEPALIVE carrying `ack_seq`, the SACK bitmap and
the rate report. Two sessions keyed 55 KEEPALIVE key-downs against 2 ACK. A first run pricing
only ACK frames moved nothing, byte for byte.

**Result** (8 seeds per scenario, 0 integrity / liveness / exception violations in either arm):

| scenario | complete | goodput (bps) | ratio | wins/losses | median time to deliver |
|---|---|---|---|---|---|
| static+12 | 8/8 → 8/8 | 1498.5 → 1583.9 | 1.06 | 8/0 | 15 → 14 s |
| static+4 | 8/8 → 8/8 | 1054.2 → 1083.0 | 1.03 | 2/0 | 25 → 24 s |
| static+12, 20% loss | 8/8 → 8/8 | 973.8 → 990.1 | 1.02 | 3/0 | 29 → 28 s |
| drift +10 dB at −6 dB/h | 8/8 → 8/8 | 1463.4 → 1498.6 | 1.02 | 4/0 | 15 → 15 s |
| h6-static0 (rung 8 on its floor) | 8/8 → 8/8 | 108.8 → 136.6 | 1.26 | 7/0 | 75 → 49 s |
| fade +6 → 0 dB | 8/8 → 8/8 | 149.2 → 168.7 | 1.13 | 5/0 | 246 → 185 s |
| fade +6 → −6 dB | 8/8 → 8/8 | 91.1 → 126.6 | 1.39 | 8/0 | 282 → 213 s |
| fade +6 → −13 dB | 7/8 → 8/8 | 43.3 → 51.3 | 1.19 | 8/0 | 574 → 563 s |
| fade +6 → −18 dB | 8/8 → 8/8 | 25.6 → 26.7 | 1.05 | 6/2 | 958 → 891 s |
| static −15 dB, robust | 8/8 → 8/8 | 0.1 → 0.2 | 1.48 | 8/0 | 3172 → 2148 s |

**Reading.** 59 wins, 2 losses across 80 pairs. The gain tracks the ACK's share of airtime:
small on strong coherent paths where a burst of 8 data frames dwarfs a 2 s ACK (+2…+6%), large
where the link sits near a floor and every turn's answer is a long robust frame (+13…+48%, and the
session finishes 25–35% sooner). The −18 dB fade is the one mixed row (6/2, and 139 key-downs
against 116): a shorter ACK changes the turn timing through the fade, which re-orders what the
controller does there; not diagnosed.

**What this does not price** — each could move a row, and they are the next measurements:
- **False ACKs.** Noise read as "all received" makes a sender drop unacknowledged data. The
  message CRC-32 turns that into a failed transfer rather than silent corruption, and the planned
  guard (the ACK code alternates with the sequence number, PACTOR's CS1/CS2) makes a false alarm
  also hit the right code. Neither is in this model.
- **The rate report.** Today every KEEPALIVE carries a quantised SNR; the sequence set carries
  only rate up / down / hold. The loss of that precision is not priced.
- **Detection fate.** Drawn from the rung's own FER — conservative where the detected ACK (sized
  for P ≥ 0.99 at the floor) misses less, optimistic nowhere measured.
- **Non-empty bitmaps** keep their full price; a "NAK + short bitmap frame" would add more.
- `sim` only. The bench two-way session with the feature on is the step that makes it evidence.
