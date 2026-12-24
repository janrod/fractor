# The ramp's listen-before-talk, staggered: the falsifier passes (2026-10-21, session 187)

Dated record; not edited after the fact. Evidence class `RF-bench`, with the setup of
[`ramp_lbt_bench_2026-10-21.md`](ramp_lbt_bench_2026-10-21.md).

The owner treated overlapping calibration ramps as a bench artifact (DECISIONS 2026-10-21). The bench driver now
starts the initiator only after the responder's calibration has finished (`remote_session_staggered.sh`). The
falsifier is unchanged from the earlier record: 3 initiator key-downs, the same drive decisions, bit-exact delivery.

- **Restored before keying.** The FTX-1F's RF power read 0.3 after the bench came back; it was restored to the
  day's 0.5 so the drive decisions compare.
- **Tone check.** Both directions pass: IC-7300 → FTX-1F 25.3 dB, FTX-1F → IC-7300 29.9 dB. The check's wrapper
  hung after both legs had keyed and unkeyed (both key logs "unkeyed, verified", both PTTs read 0); it was stopped
  and the recordings scored directly.

| | IC-7300 (initiator) | FTX-1F (responder) |
|---|---|---|
| listen before the ramp | clear, 6.3 s | clear, 6.5 s |
| calibration | natural drive, uncapped (R3) | capped at 0.22 (R3) |
| key-downs | 3: CONNECT, DATA ×5 on rung 11, DISCONNECT | 3: CONNECT_ACK, KEEPALIVE, ACK |

**The falsifier passes.**
- 3000 of 3000 bytes bit-exact in 83 s.
- The first CONNECT was answered: 3 key-downs, not sessions 184–186's 4.
- No retransmits; both PTTs read back 0.
- The drive decisions match sessions 184–186.
