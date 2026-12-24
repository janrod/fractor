# PRD — In-session collisions: a recovery key-down into the peer's late reply (2026-10-23)

**Status: superseded 2026-10-25.** Option A proved already in the code; rules R (on) and Y (off) were built instead; the owner chose a decoder-sync defer for Y's class (§6). §2's "Mercury: none" is wrong: Mercury defers in session on its decoder's sync ([`prior_art_arq.md`](prior_art_arq.md) "In-session deferral"). Correction: A5's declaration is default-on since 2026-10-19, not default-off as §3 and §5 say; the declared latency is already on the wire.

Research for the link-layer question in [`prior_art_arq.md`](prior_art_arq.md): "Nobody guesses at turnaround timing",
"Channel courtesy", and the session-timeout survey. The event is in
[`tx_overlap_short_lean_2026-10-23.md`](../bench_results/tx_overlap_short_lean_2026-10-23.md).

## 1. The problem

On the bench, in a deep Pat stream session (−3 to −6 dB@4k), both rigs keyed at once, every turn. The sequence:
1. The responder's receive window resolved the initiator's frame about 22 s late.
2. In that time the initiator's listen window (≈ 15 s, priced for one rung-8 reply frame) ran out in silence.
3. The initiator keyed a recovery KEEPALIVE.
4. At the same moment the responder keyed its normal, late reply.

The cause of the lateness is fixed: the detector did not arm H-ctl's short lean frame (`sim`, +8.4 s → +0.34 s). The
**exposure remains**: any late resolution, whatever its cause, turns into an overlap. The recovery timeout prices the
peer's reply frame, but not the peer's own time to resolve our burst and key.

This is a different failure from the one the existing guard covers. `TurnSession._recovery_listen` already makes the
two ends' recovery ceilings unequal by construction (initiator 1.0×, responder 1.75×) so that two *recovery* key-downs
cannot coincide. Here one key-down is a recovery and the other a *normal* reply.

## 2. What the incumbents do

| incumbent | in-session carrier sense | how it avoids a retry landing on the peer's reply |
|---|---|---|
| ARDOP | **none**; `BusyDetect3()` gates connection initiation only ("only called while searching for leader"): in session "the channel is yours" | the ISS is the master of frame timing; the IRS transmits only in answer to the ISS; timeouts in seconds (`ARQTimeout` 120 s) |
| Mercury | **none**; `modem/channel_busy.c` reports `BUSY` to the host, and its ARQ layer has "zero consumers" | publishes the arithmetic from OTA testing: `ack_timeout = frame_duration + channel_guard + ACK_return_time`, `retry_interval = ack_timeout + 1 s`, a 400 ms channel guard after PTT-off; ACK timeouts 7–14 s against frames of 3.7–7.4 s |
| VARA | none documented | measures the turnaround automatically and guarantees 100 ms for PTT switching |
| PACTOR | none | a fixed synchronous cycle, with propagation idle reserved inside it, so both ends know when the channel reverses |

**The uniform answer.** No incumbent senses the carrier inside a session. Each one sizes the retry timer to cover the
peer's whole answer: the frame, plus the peer's processing, plus a guard. Or it fixes the cycle so no timer is needed.
Their survey line: "measure the turnaround and tell the peer what you measured. Never guess, and never guess twice."

## 3. Options

**A. Copy the incumbents: price the recovery ceiling as Mercury does.**
- **The change.** The initiator's in-session recovery ceiling becomes the peer's reply frame, plus the peer's
  *measured* reply latency, plus a guard. The reply latency is the time from our burst's end to the peer keyed,
  which Fractor already measures (`turn_timing.reply_latency_s`) and can declare (A5's `--declare-turnaround`,
  default-off).
- **The receiver's side.** The detector arms every frame the peer may key (the 2026-10-23 fix), so a window resolves
  within about 1 s of the burst end on the measured paths.
- **The improvement over Mercury.** Their constants are fixed per mode. Ours would be the peer's latency as
  measured on this path.
- **The cost.** A longer ceiling makes each genuinely lost turn slower to recover, by the peer's latency: about 1 s on
  a healthy path, more at depth. No wire change if the measurement is local. With A5's declaration it rides the
  CONNECT, already built.

**B. Carrier sense before a recovery key-down.**
- **The change.** Before keying on a timeout (never before a normal reply), run the existing energy detector
  (`modem.channel_busy`) and wait while it reads busy.
- **The baseline.** None: no incumbent does this. It would be a deviation that has to earn its place with evidence.
- **The decisive limit.** The detector's reach is measured: its 50% point is about −1 dB@4k, it hears 1 of 32 at
  −2 dB and 0 of 32 at −3 dB (rung 3, 32 seeds). Today's overlap happened at −3 to −6 dB, where B would have heard
  nothing. B protects only the paths where late replies are least likely.
- **The cost.** A busy false alarm (QRM, a neighbour) delays recovery, and CPU is spent on every timeout.

**C. Both A and B.** B's reach limit makes it nearly inert where A matters most, so C costs B's complexity for little
over A.

## 4. Recommendation

**Option A.** It is what every incumbent does, it covers the deep regime where the overlap happened, and it is
mostly wiring of measurements Fractor already takes. Option B is rejected on its own measured reach, not on
preference.

**The falsifier, written before any build.** In `passband-sim`, a stream session at −3 and −6 dB@4k, 8 seeds, with
the responder's resolution delayed by an injected 0–20 s. Option A passes if:
- no interval has both ends keyed (counted from both timelines);
- every session still delivers bit-exact;
- the median session time is at most 1.10× today's at zero injected delay.

Then the bench: the deep Pat re-fly, with zero overlaps observed and none in the two stations' aligned logs.

## 5. For the owner

1. Choose A, B, C, or nothing beyond today's fix.
2. If A: does the initiator use its *own* measurement of the peer's reply latency (no wire change), or the peer's
   *declared* one (A5, default-off today, so this would also take A5 default-on)?

## 6. The decoder-sync defer (owner 2026-10-25, after Y failed the fade guards)

**Baseline.** Mercury's `peer_is_transmitting()`: before keying, wait while the decoder holds sync on a peer frame
([`prior_art_arq.md`](prior_art_arq.md) "In-session deferral").

**Change.** Before a *recovery* key-down (a window that ended at its ceiling with nothing decoded), if the streaming
receiver's preamble or crawl detector holds a peer burst in progress, extend the window in 0.5 s steps instead of
keying, capped at one of the peer's longest frames plus the decode margin. Normal replies are untouched; Y stays off.

**Improvement over Mercury.** The detectors are calibrated per preamble length and reach 11-13 dB below every rung's
floor on the crawl family; the energy detector this PRD rejected (§3 B) reaches only about -1 dB@4k.

**Cost.** A false detection delays a recovery by at most the cap. A burst the detector misses is no worse than today.

**Falsifier, written before the build.** It fails if any of these holds:
- the overlap falsifier's both-keyed seconds do not fall below R alone's 42.7 s at the same seeds;
- any fade guard (`test_the_fade_descent_stops_at_the_block_boundary.py`, `test_mirror_release.py`) fails;
- the liveness matrix completes fewer than 383 of 384 outside the blackout;
- the median session time at zero injected delay exceeds 1.05x of R alone.

Then a bench re-fly at depth, where the 2026-10-25 overlap 2 (two recoveries 1.6 s apart) is the target class.

