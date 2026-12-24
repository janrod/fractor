# PRD — a deferred reply listens from where it stopped (the session opening, BACKLOG 2q)

**Status: Superseded 2026-11-22 by [prd_frame_driven_receiver_2026-11-22.md](prd_frame_driven_receiver_2026-11-22.md) (owner), never merged.** Was: Status: Approved 2026-11-22 as written ([DECISIONS](../DECISIONS.md)); built on branch `fix/2q-deferred-lookback` (`arq.streaming_rx.deferred_lookback_s`, `RxTurn.receive_streaming`; `30d13d3` after a bench defect). Run 2026-11-22 ([record](../bench_results/opening_gapless_2026-11-22.md)): falsifier 1 fired as written (0.944× / 0.949× at WGN −2, where the change never ran and main against itself read 0.875× / 0.918×); falsifier 2 has no verdict (2 late openings of the 4 needed, 1 caught); not merged.
BACKLOG 2q (T-slot). Evidence: [4b record](../bench_results/doppler_power_f4b_2026-11-21.md) and its addendum,
[B1c](../bench_results/b1c_bench_2026-11-21.md) finding 4.

## 1. The problem, measured

Every one of the 19 bench sessions on 2026-11-21 (s222–s240, `RF-bench`, 50.535 MHz) lost its first CONNECT, and
the opening cost 104–222 s, or 616–900 s when it fell to rung 6. s236 ran out its 900 s cap; it was the evening's
only undelivered session. The sequence, from both stations' logs:

1. The initiator keys a coherent CONNECT (rung 3, 1.99 s) and listens 5.13 s.
2. The responder's idle window decodes it, but resolves it 4.6–22.3 s after it keyed (the idle window's audio runs on
   past the frame, then the decode). The initiator has stopped listening, so the responder defers its reply
   (`TurnSession.defer_late_reply`: "the peer's timer has already re-keyed or is about to, and this end answers that
   repeat") and opens a `listening` window.
3. The initiator escalates to the robust tier and keys a rung-7 CONNECT (6.5 s) 8.5–13.9 s after the first.
4. The `listening` window opens when the decode finishes, with no lookback. If that is after the retry began, the
   retry's preamble is not in the window, and the window cannot decode it.

| the responder's idle window resolves | sessions | connected on the rung-7 retry |
|---|---|---|
| before the retry starts | 7 | 7 of 7 |
| after the retry starts | 12 | 1 of 12 |

In s236 and s239 the window opened 1.6 s and 1.0 s into the retry. It acquired the retry (`acq_peak` 0.99 / 0.91)
and failed at its ceiling. Its ceiling then keyed a KEEPALIVE into the rung-5 retry, and the opening fell to rung 6.
The audio the window missed was recorded: the sound-card capture keeps 120 s of history between windows
(`radio.streaming.HISTORY_S`).

## 2. Research — the incumbents and this repository

- **ARDOP never stops listening except to transmit** ([prior art](prior_art_arq.md), "Receive while waiting or
  decoding", source read 2026-11-22): its main loop feeds every capture block to the demodulator whatever the ARQ
  state, and capture stops only before a key-down. A frame that starts while it waits or handles the last decode is
  heard. VARA is closed and its receive loop undocumented.
- **Mercury** sizes the caller's wait from the callee's decode: `ack_timeout = frame_duration + channel_guard +
  ACK_return_time`, and its CALL retry cap carries `ARQ_CALL_DECODE_WAIT_MS` ([prior art](prior_art_arq.md)).
- **This repository** copied continuous receive on 2026-10-06 (`arq.streaming_rx.idle_lookback_s`). It covers only
  an idle window after an empty idle window with nothing keyed in between, where it opens one longest preamble
  plus 2 s in the past. Its docstring gives the reason for the limit: "an in-session window follows our own
  transmission, and a lookback would hear it". A deferred reply keys nothing, so that reason does not apply.

## 3. Solution — copy continuous receive for the window after a deferred reply

The baseline is ARDOP's gapless receive, through the station's existing lookback mechanism. After
`defer_late_reply`, when nothing has been keyed since the previous window stopped, the next window opens at that
stop: `lookback_s = now − previous stop`, at most `HISTORY_S − 10 s`. It does not start earlier than the stop, so
the frame that was deferred (wholly before the stop) is never decoded twice. The window's ceiling is measured from
its open, as for the idle lookback (`listen_s += lookback_s`, `arq/streaming_rx.py`).

- **The improvement** over today: the window that is meant to answer the repeat hears the repeat, so the contract
  `defer_late_reply` already states holds whatever the decode latency.
- **Cost side:** no wire change and no change to the peer's timing. The window decodes up to the decode latency more
  audio (median 7–9 s on the bench, 22.3 s worst), a CPU cost that matters on a Pi (G4). A new failure mode would be
  decoding our own key-down, which the "nothing keyed since" condition excludes. It forecloses nothing.
- **Out of scope:** that the first coherent CONNECT never completes (B1c finding 4: Mercury's `ack_timeout` arithmetic
  is the baseline there, a change to the initiator's timing with a cost on deep paths), and the recovery ceiling that
  keys a KEEPALIVE into a CONNECT retry. Both stay in BACKLOG 2q.

## 4. Review — falsifiers, written before any build

1. **Stack-sim regression:** arms main and main + this, WGN 20, MPG 10 and WGN −2 dB@3k, two seeds, 10 kB. It is
   wrong if any cell is not bit-exact, or delivers less than 0.95× of main, or any window decodes a frame its own
   station keyed.
2. **Bench, the case it is for:** ten 20 kB sessions on the dummy loads at 50.535 MHz PKTUSB (IC-7300 35 W, FTX-1F
   5 W), five each way, alternating from FTX → IC, both stations on the build. A session is *late* if its
   responder's idle window resolves the first CONNECT after the rung-7 retry starts (both logs' wall clocks). It is
   wrong if (a) fewer than 80% of the late sessions connect on the rung-7 retry (tonight: 1 of 12), with at least 4
   late sessions for a verdict (fewer: reported, and flown again), or (b) any session is not bit-exact, or (c) any
   responder key-down overlaps an initiator key-down by more than 1 s during an opening. Reported, not scored: each
   listening window's `lookback_s`, and the opening's duration against 2026-11-21's 104–222 s.

## 5. Gate

The owner's go/no-go on §3 as written: built on a branch, falsifier 1 on stack-sim, then 2 on the bench with both
stations on the branch; merged default-on if both hold, with no switch to retire afterwards.
