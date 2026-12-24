# The stream-session stall: diagnosed, fixed, and fuzzed (2026-10-24)

Dated record; not edited after the fact. Evidence classes `RF-bench` (the bench session) and `sim` (the trace, the fixes
and the liveness fuzzer). Logs: `~/fractor-bench-data/2026-10-24_bench/refly/`.

## The bench session

Both bench repos at `0252731`, the IC-7300 on the Mac mini, the FTX-1F on the bench-b, 28.580 MHz into the dummy loads.

| check | result |
|---|---|
| 7a, undeclared, on a real rig | the FTX-1F station read back 28.580 MHz PKTUSB and refused at preflight ("US: 28.580000 MHz is outside every US data segment"), exit 2, zero key-downs; both machines then declare `FRACTOR_JURISDICTION=JA` |
| two-way keyed tone check | heard both ways, 15.8 dB (IC-7300 to FTX-1F) and 20.7 dB above the noise; both PTTs verified unkeyed |
| IC-7300 restore | RFPOWER 0 / PREAMP 0 found, restored to 0.078 / 1 |
| Mac mini CoreAudio | wedged: `Pa_Initialize` hung in tmux and over ssh; cleared by the owner (`coreaudiod` restart, IC-7300 power-cycled) |
| deep Pat re-fly, FTX-1F (JA1CALL) calling, IC-7300 (N1CALL) listening, IC RFPOWER 0 preamp off, FTX 0.05; handshake read +3.1 dB on rung 7 | the message delivered bit-exact (bar Pat's own `X-` headers); then **one collision** and **a stall**, below |

**The collision (7.6 s both keyed).** The IC-7300 missed the FTX-1F's two rung-3 DATA retries in real time. Its
streaming receiver then declared a burst over at 19:27:21.1, inside the FTX-1F's 13.3 s rung-8 burst (keyed 19:27:15.9
to 19:27:29.2). It decoded an older frame from its buffer and keyed its reply, with a 5.6 s CW ID, into the burst. This
is a receiver keying while its peer is still keyed, a mechanism the H-overlap PRD's option A (the initiator's recovery
timer) does not cover. None of yesterday's six collisions, all on rung-7 short lean frames, recurred.

**The stall.** From 19:27:43 the FTX-1F's Pat showed `BUFFER 2` and N1CALL's `FF` never reached it; for 14 min both
stations exchanged only KEEPALIVEs (68 each), `retries` at 0 throughout. Stopped by hand: both TNCs SIGTERMed, both PTTs
read 0, the rigs restored.

**A correction found on the way.** The overlap check first counted the CW ID twice (`airtime_s` already includes it), and
reported three collisions on yesterday's strong 20 kB run that were not real. Corrected; every real collision of
2026-10-23 was in the two deep sessions.

## The diagnosis

The logs record frame types, not sequence or acknowledgement state, so the stall was reproduced in `sim` with a new
instrument (below). Two defects in `arq/turn.py`, either alone harmless to a one-shot session, together the bench's live-lock:

1. **A block-size change with an empty send queue did not re-anchor the chunk epoch.** `_apply_pending_rechunk`
   changed `_chunk_size` without moving `_epoch_start_idx` / `_epoch_start_byte`. A stream session's next `append` then
   counted the old epoch's bytes at the new size and numbered its chunks past indices that were never sent (traced at
   +12 dB: the receiver expecting 4, the sender numbering from 14). A one-shot session never appends after its queue
   empties; a stream session does at every rung change between host writes.
2. **A SACK suppression was never re-read while nothing was in flight.** When the misnumbered chunks fell inside the
   receiver's 8-frame SACK window, it held them; the sender suppressed every queued chunk, keyed KEEPALIVEs, and
   `_consume_ack` returned early on every later ack because `_sent` was empty. Reproduced on the old code exactly as
   the bench showed it: receiver expecting 2 and holding 5-8, sender holding 5-8, KEEPALIVEs both ways for good.

**Fixed** (`arq/turn.py`): the empty-queue re-cut re-anchors the epoch at the end of the stream; `_consume_ack` reads every
ack while anything is SACK-suppressed; and a queue whose every chunk stays SACK-held across three consumed acks
(`DESYNC_ACKS`; one stale ack can do it transiently) is a desync no retransmission can mend, so the session ends through
the integrity DISCONNECT and the host sees it close, counted in `desyncs`. Three regression tests, each failing on the
old code (`arq/tests/test_stream_session.py`).

## The liveness fuzzer

`arq.protosim.run_stream_one` / `scripts/run_stream_liveness.py`: the real `TurnSession` and `AdaptiveLink` over
protosim's replay channel, both ends stream sessions as the TNC builds them, and a Pat-like host at each end (127-byte
writes, Pat's 7x throttle on the TNC's BUFFER count, the writes reaching the session at its next turn boundary as on the
bench). Each run is a B2F exchange: banners, a proposal, the message, `FF`, `FQ`, close. A run fails when it does not
complete, breaks integrity, raises, or goes `--stall-s` (600 s) beyond the scenario's own blackout without progress
(a host receiving bytes, a BUFFER falling, or either receiver's buffer or acknowledged offset moving).

| code | runs | completed | stalled | integrity failures | exceptions |
|---|---|---|---|---|---|
| before the fixes (4 seeds) | 104 | 47 | 33 | 0 | 0 |
| after (16 seeds, 13 scenarios, 370 and 3000 B) | 416 | 383 | 0 | 0 | 0 |

After the fixes the 33 incomplete runs are 32 in the 1200 s blackout at -18 dB, where the 900 s hold gives up by design
and both ends close, and one at a constant -15 dB with 3000 B that completes at 7718 s against a 7200 s horizon. The
longest quiet stretch outside a blackout is 592 s, at -15 dB, where one 3000-byte record spans many rung-14 chunks.

## Not done, for the owner

- **The mid-burst reply** (the collision above): the receiver's burst-end rule fired inside the peer's longer burst.
- **A watchdog for talking without progress.** Every give-up rule counts silent windows; a live-lock that keeps both ends
  answering never trips one (`retries` stayed 0 for the 14 min). The desync abort covers the mechanism found; a general
  rule (no progress for `no_progress_s` while data is outstanding, whether or not the peer answers) would cover the next.
- **Record size.** The TNC makes one record of everything the host wrote since the last turn (up to Pat's 889 bytes),
  and a record reaches the host only whole: at -15 dB a record spans about nine chunks, some 15 min before the
  receiving Pat sees a byte. A cap near the chunk size would deliver chunk by chunk; receivers already parse any length.
- **O5-buf, refined.** Of the two one-turn lags, the first is the detected ACK: it is provisional, so the chunks retire,
  and BUFFER falls, only at the next full acknowledgement.
- **Re-fly** on the fixed code, deep, both ways.
