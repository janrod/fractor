# The mid-burst reply: a detected burst resolved on a frame keyed before it (2026-10-24)

Dated record; not edited after the fact. Evidence classes `RF-bench` (the event, in
[`stream_stall_2026-10-24.md`](stream_stall_2026-10-24.md)) and `sim` (the reproduction and the fix).

## The event, from the IC-7300's receive record

On the deep Pat re-fly the IC-7300 keyed its reply 5.2 s into the FTX-1F's 13.3 s rung-8 DATA burst (keyed
19:27:15.948), 7.6 s with both rigs keyed. Its `rx` record for that window: `burst_end_reason: end_of_turn`,
`rung_used: 3`, `frames: [DATA]`, `anchor_rescues: 2`, `snr4k_db: -3.71`, resolved at 19:27:21.129, 38.5 s into a
window that opened at 19:26:42. The FTX-1F had keyed rung-3 DATA at 19:26:54 and 19:27:08; neither resolved live.

## The mechanism, reproduced (`sim`)

An in-session receiver commanded to rung 8, one capture at -3.7 dB@4k: a rung-3 DATA frame with `end_of_turn` 3 dB
weaker than the rung-8 frame that follows it 6 s later.

- The rung-3 frame is not resolved live.
- The in-session crawl detector sees the rung-8 burst's 192-symbol preamble (shared by rungs 5, 8 and 9) and schedules a
  decode at a shorter candidate's end, inside the rung-8 frame.
- That decode re-reads the whole buffer, finds the old rung-3 frame, and the "detected crawl burst is off the air" branch
  (`StreamingReceiver._poll_for_burst_end`) resolves on its `end_of_turn`, whose end is already past: the window closes
  4.41 s into the rung-8 frame, 8.85 s before it ends, on both seeds tried. The bench resolved 5.2 s in.
- The short-lean arming of 2026-10-23 is not the trigger: with it off the window still closes 5.91 s into the frame.

| rung-3 frame relative to rung 8 | window closes, before the fix | after |
|---|---|---|
| equal power (decoded live) | 5.9 s before the rung-8 frame, on rung 3 | the same |
| 2-4 dB weaker (missed live) | 4.4 s into the rung-8 frame, on rung 3 | 0.35 s after its end, on rung 8 |
| 5 dB weaker (never found) | 0.35 s after its end, on rung 8 | the same |

## The fix

A decode at a detected crawl burst's computed end now resolves only on a frame of that burst: a robust frame that did
not end before the detection's preamble start (`StreamingReceiver._robust_hit_of`). Otherwise only that candidate is
dropped and capture continues, so the burst's own end still gets its decode, which re-reads the whole buffer
(`acct.crawl_detect_stale` counts these). Test `test_a_detected_burst_is_not_resolved_on_a_frame_keyed_before_it`
fails on the old code (the window closes at 13.4 s against a frame ending at 22.25 s).

The old rung-3 frame is no longer handed up with that window (the final decode reads the rung-8 frame); the sender's
ARQ re-sends it, as for any frame missed live.
