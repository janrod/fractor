# PRD -- stream sessions after the 2026-10-24 work: five decisions for the owner

**Status: proposal for the owner, 2026-10-24.** Nothing here is built beyond what each item names as built.

Everything below came out of the deep Pat re-flies and the liveness work of 2026-10-24
([`stream_stall_2026-10-24.md`](../bench_results/stream_stall_2026-10-24.md),
[`midburst_reply_2026-10-24.md`](../bench_results/midburst_reply_2026-10-24.md),
[`h_overlap_rules_2026-10-24.md`](../bench_results/h_overlap_rules_2026-10-24.md),
[`o5_buf_refill_2026-10-24.md`](../bench_results/o5_buf_refill_2026-10-24.md),
[`h_idle_2026-10-24.md`](../bench_results/h_idle_2026-10-24.md)). Evidence classes as in each record.

## 1. H-overlap: turn R + Y on?

**Built, off** (`TurnConfig.defer_late_reply`, `responder_answers_only`). Against the PRD's falsifier (`sim`): R + Y
leave 1 both-keyed interval (4.2 s) of 64 sessions, against 27 (121.2 s) with both off; 64/64 complete and bit-exact;
1.09x / 1.00x at zero injected delay (-3 / -6 dB). The one interval is establishment, where Y is deliberately off.
- **A.** Default-on now, then a deep bench re-fly to confirm zero collisions on the radios. **Recommended**: the bar
  missed is one interval in establishment, against two collisions on today's bench.
- **B.** First close establishment too (a responder whose CONNECT_ACK may be lost re-keys only after the initiator's
  next CONNECT tier could have ended), then default-on.
- **C.** Keep off.

## 2. Record size: cap stream records near the chunk size?

The TNC makes one record of everything the host wrote since the last turn (up to Pat's 889 bytes), and a record is
handed up only whole: at -15 dB one record spans about nine rung-14 chunks, some 15 min before the receiving Pat sees a
byte or the sending Pat sees BUFFER fall. Receivers already parse any record length, so a cap is a sender-side change.
- **A.** Cap records at 128 bytes (7 bytes of framing each, about 5%). **Recommended**: delivery and BUFFER move chunk
  by chunk at depth; Pat's own writes are 127 bytes, so most records are unchanged on strong paths.
- **B.** Keep one record per turn.

## 3. A watchdog for talking without progress?

Every give-up rule counts silent windows (`retries`, the hold). A live-lock in which both ends keep answering trips
none of them: on 2026-10-24 `retries` stayed 0 for 14 min. The desync abort covers the mechanism found; the fuzzer
covers what it can reach.
- **A.** End the session after `no_progress_s` x 5 (15 min) with data outstanding and no acknowledged progress,
  whether or not the peer answers; counted and logged. **Recommended**: ARDOP's ARQ timeout is the same kind of
  rule; the liveness matrix's longest stretch without progress outside a blackout is 562 s (static -15 dB), and a
  blackout longer than the 900 s hold already ends a session.
- **B.** Rely on the fuzzer.

## 4. O5-buf lag 1: may BUFFER count a detected ACK?

A detected ACK retires nothing until the next full acknowledgement, so Pat's BUFFER falls a turn late. VARA's spec
counts BUFFER until acknowledged; a detected ACK is an acknowledgement, provisional inside Fractor.
- **A.** Count provisionally acknowledged bytes as acknowledged for BUFFER (they return to the count if a full
  acknowledgement contradicts it). Saves about one turn per window.
- **B.** Keep BUFFER on full acknowledgements only. **Recommended until A is measured**: a count that can rise again
  is outside what Pat's driver expects.

## 5. Pat's close at depth

Built: DISCONNECTED is answered when the buffer empties. If at depth the last bytes still take longer than Pat's 60 s,
the remaining option is to answer DISCONNECTED at once with bytes outstanding (the link still delivers them):
outside VARA's "disconnect once the TX buffer is empty". **Recommended: measure on the next deep re-fly first.**
