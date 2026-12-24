# O5-buf option A: an idle turn carries the host's bytes; Pat's close; a lost full report (2026-10-24)

Dated record; not edited after the fact. Evidence class `sim` (protosim's replay channel with the real `TurnSession`
and `AdaptiveLink`, Pat-like hosts, `arq.protosim.run_stream_one`). Owner decision 2026-10-24: O5-buf option A, keep
VARA's BUFFER meaning and shorten the cycle; the empty-turn hypothesis was confirmed on the 2026-10-23 bench logs
([`stream_stall_2026-10-24.md`](stream_stall_2026-10-24.md) and [`o5_buf_window_2026-10-23.md`](o5_buf_window_2026-10-23.md)).

## What was built

- **Lag 2: an idle turn carries the host's bytes.** The station's loop decided the next key-down before it took the
  host's writes, so Pat's next window waited a KEEPALIVE round trip. Now, when the peer has just acknowledged our
  bytes and the next key-down is a plain idle KEEPALIVE, the station waits up to `STREAM_WRITE_GRACE_S` = 0.3 s for
  the host's writes, takes them, and `TurnSession.refill_idle` rebuilds the turn as DATA. Never a recovery or probe
  KEEPALIVE, a detected ACK, a turn in teardown, or while chunks are provisional.
- **Pat's close** (`fractor_tnc.py`). With bytes outstanding, DISCONNECT answers `OK` and `DISCONNECTED` follows the
  moment the count reaches zero, not after the over-the-air teardown (VARA: "disconnect once the TX buffer is
  empty"; bench 2026-10-24: Pat's `FQ`, 3 bytes, aborted after 60 s).
- **A lost full report.** The liveness matrix found a pre-existing gap the refill exposed. At -15 dB the full report
  the detected-ACK budget forces every 4th turn was lost while the detected ACKs were not; a sender with new data
  never timed out into the robust recovery that would draw one, so nothing retired, no progress was stamped, and the
  session gave up while delivering (seed 6, 3000 B, gave up at 7421 s). Now, after `detected_ack_full_every`
  detected ACKs without a full one, the sender's next turn is a robust KEEPALIVE (`full_report_probes`).

Lag 1, the detected ACK's provisional retirement (BUFFER falls only at the next full acknowledgement), is unchanged:
whether BUFFER may count a provisional acknowledgement is the owner's call.

## Results

Paired by seed, 8 seeds, static channel, robust control:

| path | message | before | after | ratio, median [range] |
|---|---|---|---|---|
| +4 dB@4k | 20 kB | 908 s | 582 s | 0.64 [0.61-0.68] |
| +12 dB@4k | 20 kB | 607 s | 358 s | 0.58 [0.57-0.65] |
| -3 dB@4k | 3 kB | 1668 s | 1380 s | 0.87 [0.73-0.98] |

All 48 sessions complete and bit-exact. The stream liveness matrix (`scripts/run_stream_liveness.py`, 13 scenarios,
16 seeds, 370 and 3000 B): 384/384 complete outside the 1200 s blackout, 0 stalls, 0 integrity failures, 0
exceptions (the 32 blackout runs give up by design, as before). The standing one-shot protosim matrix (16 seeds,
detected ACK): identical to the T-rq run in 7 of 8 scenarios; `fade+6-to--6@10s` 224.05 against 225.85 bps (-0.8%),
the probe firing; 0 violations.

## Not done

- A bench run with Pat: a 20 kB transfer, then a deep one, both directions.
- The time from Pat's DISCONNECT to the last acknowledgement at depth is not measured; if it still exceeds Pat's 60 s,
  the remaining option (answer at once with bytes outstanding) departs from VARA's contract and is the owner's.
