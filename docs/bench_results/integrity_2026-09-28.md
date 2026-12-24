# Integrity — the three changes of the owner gate of 2026-09-28 (item 3)

**Evidence class:** `sim` (the session legs, the real `TurnSession`, no PHY) and `passband-sim`
(the converged-gate leg: rungs 0–8 through `RungLink` at T/2, the 48 kHz card rate, a random
frame offset, +8 Hz CFO on the fading channels). No real-path evidence.

**Answer.** All three are built, and none of the falsifiers written for them fired.

- **(a) End-to-end message CRC-32.** A CRC-valid DATA frame with a corrupted payload is now
  delivered corrupt in **0 of 9600** tampered sessions, against **7110** in the paired
  unchecked arm. No correct message was lost across 14 400 paired sessions. The price is 4 bytes per message: +1.1–2.8 % wire bytes and no extra frame on the
  972-bit block at 300–3000 B, but **4 extra frames (+9.5–13.8 %) on a 40 B message on the
  96-bit crawl block**, which carries one payload byte per frame.
- **(b) Coherent frames gated on the LDPC `converged` flag.** Across rungs 0–8 on AWGN,
  `ccir_good` and `ccir_moderate` at knee SNRs, **0 of 4391** correct single-look decodes were
  unconverged, so the gate lost nothing. **0 of 791** wrong outputs converged, so it removed
  every one of them before the parser. Chase combining, held to the same rule, lost **0 of 82**
  decisive combines.
- **(c) `known_bits` off while IDLE.** No claim is made on an IDLE window. This restores the
  version and length gates on the idle null, and takes the `--robust-establish --known-bits`
  idle false-CONNECT rate from about **1 per 54 days** back to the claim-off rate, **about 1 per
  25 years**.

Research: `docs/reference/prior_art_arq.md`, "End-to-end integrity — every incumbent checks the
message above the frame" (written for this gate).

## Falsifiers (written before each harness ran)

- **I1.** With the check on, a corrupted-payload frame behind a valid header is delivered
  corrupt in 0 trials. With the check off, in the same trial, it is delivered in every trial that
  completes.
- **I2.** The check detects every single-bit error, every burst of 32 bits or fewer, and every 2-
  and 3-bit pattern tried, over a message of the size this link carries.
- **I3.** On clean and lossy transfers with no tamper, the check changes no delivery outcome.
- **I4.** A peer without the capability interoperates exactly as before, and both ends report
  that the check is off.
- **G1.** A single CRC-valid, bit-exact coherent decode that did not converge, anywhere on the
  grid, means the gate costs delivered frames.
- **G2.** If wrong outputs converge at a measurable rate, the gate buys less than claimed.
- **K1.** Any a-priori claim made on a window the caller marked IDLE.

## (a) End-to-end message CRC-32

### Design

- **Where.** In the payload stream, not the frame header. The sender appends a 4-byte
  CRC-32/ISO-HDLC (`zlib.crc32`, big-endian) after the possibly compressed message and before
  chunking (`arq.compression.seal_stream`). The frame format, the frame version and every
  frame's layout are unchanged.
- **Over what.** The delivered message — the bytes after decompression — not the wire stream.
  The first build checked the compressed stream. I3's tamper cells then showed it refusing
  **40 of 4800** tampered text transfers whose corruption the decompressor never read (a flipped
  bit DEFLATE ignores); the unchecked receiver delivered each of those bit-exact. The user's
  bytes are what the check protects, so they are what it covers. A stream that fails to
  decompress fails the check too, which also closes the silent truncated-prefix `DEFLATE_DICT`
  decode that fuzzing reported (`parser_fuzzing_2026-09-23.md`).
- **Versioning.** A new capability bit, `CAP_STREAM_CRC32 = 1 << 4` (bits 4–7 were reserved),
  rides the CONNECT / CONNECT_ACK capability byte. `CAP_V4` goes from 0x07 to 0x17. The check is
  in force when both ends advertise it (`TurnSession.stream_crc_agreed`). The station logs
  `stream_crc` in its `peer` and `session` records, so an unchecked pair is visible.
- **Presumption.** A session presumes the peer runs this build until the peer's handshake byte
  says otherwise, and so seals from construction. The first build sealed only on a heard byte,
  and `test_turn.py`'s random-loss seed 11 caught the flaw. When a CONNECT_ACK is lost, the
  initiator proceeds on the responder's recovery KEEPALIVE and never hears its capability byte.
  It then flew an unsealed stream at a responder that had heard the CONNECT and verified, and a
  clean transfer was refused. A CONNECT / CONNECT_ACK too short to carry the byte counts as
  "heard, no capabilities".
- **Receiver on a mismatch.** The receiver checks at the moment the completion marker would
  commit, on either the in-order path or the out-of-order drain.
  - First failure: the completing frame is rejected uncommitted. The cumulative ack asks for it
    again, and if that frame carried the corruption its resend completes the message.
  - Second failure (`STREAM_INTEGRITY_ATTEMPTS = 2`): the corruption is in a chunk the sender has
    already retired, which this protocol cannot re-request. The receiver discards the buffer,
    delivers nothing, and on its next turn keys DISCONNECT with payload byte
    `DISCONNECT_REASON_INTEGRITY = 0x01`.
  - Until completion, `received_data()` returns `b""`: an unverified prefix is never handed up.
- **Sender.** A DISCONNECT carrying the reason, while its own queue is undelivered, sets
  `peer_integrity_abort` and `gave_up`. The station therefore exits nonzero and the message stays
  with the caller for a new session. This is B2F's answer: abort, deliver nothing, the sender
  keeps the message. The one-frame repair is the improvement on it.

### Wire consequence, plainly

- **No frame-format or frame-version change.** Every frame parses as before.
- **The payload stream grows by 4 bytes per message.**
  - At 110 B per chunk (k = 972) that rarely adds a frame: none at the sizes measured.
  - At 1 B per chunk (k = 96, rungs 16/17/18 and lean control) it adds **four frames per
    message**, about **58 s on rung 16** at 14.6 s per frame. Measured end to end in the
    wall-clock sim's robust-only regression (15 B message, ladder [16,17,18], −17 dB@4k, seed 3):
    **44 → 52 key-downs and 2490.6 → 2861.8 s (+14.9 %)** — four DATA key-downs and their four
    acknowledgements on rung 18 — with the rung sequence unchanged. With the check withdrawn at
    both ends the old figures reproduce exactly (`arq/tests/test_wallclock_sim.py`, re-pinned).
- **The CONNECT capability byte changes value** (0x07 → 0x17), and a DISCONNECT may carry a
  1-byte payload. A pre-gate peer ignores both.
- **Interop with a pre-gate build.** Both ends drop to an unchecked session, and the stream is
  byte-for-byte the old one (I4, tested both ways round). One case remains silent: a pre-gate
  peer whose handshake reply is lost gets a sealed stream and delivers the 4-byte trailer as
  data. It needs a lost CONNECT_ACK and a legacy peer together. Frame v4 was already a wire
  break, and every deployed station is built from this repository.

### Measurement (`scripts/run_integrity_session.py`, `sim`, 400 seeds per cell)

Paired: the same seed, the same message and the same tampered chunk in both arms. The loss
draws are paired too, but they diverge once the "after" arm's extra trailer frame flies.
Cells: k ∈ {972 at 300 and 3000 B, 96 at 40 B} × {random, text (compressed)} × loss {0, 0.2}
× tamper {none, one bit flipped, payload redrawn}.

| | unchecked (before) | checked (after) |
|---|---|---|
| tampered sessions (24 cells × 400; the tamper landed in 9594) | 9 600 | 9 600 |
| delivered **corrupt** | 7 110 | **0** |
| refused (`integrity_failed`; the sender reports `peer_integrity_abort`, 6368, and `gave_up`) | — | 6 388 |
| delivered bit-exact | 336 | 3 204 |
| delivered nothing while `delivery_complete` read **True** (a compressed stream that failed to decompress) | 2 148 | **0** |
| did not complete (20 % loss) | 6 | 8 |
| untampered sessions delivered bit-exact | 4 796 of 4 800 | 4 796 of 4 800, the same seeds |
| exact deliveries lost to the check, any cell | — | **0** |

Of the 3 204 checked-arm exact deliveries under tamper, 336 are sessions where a clean resend
overwrote the tampered frame while it was held past a hole, so both arms delivered exact. The
other 2 868 are the one-frame repair: the corrupted chunk was the completing one.

The four untampered misses in each arm are sessions that did not complete under 20 % loss. The
unchecked arm hands up a truncated prefix there; the checked arm hands up nothing, and neither
reports complete. The 2 148 "complete but empty" sessions are a second defect the check closes.
Before it, a corrupted compressed stream reached `delivery_complete = True` with
`received_data() == b""`, so the station's receiver exit verdict read success. Each cell is in
`results/integrity_session_2026-09-28.json`.

Cost on clean transfers (loss 0):

| block | message | frames after / before | wire bytes after / before |
|---|---|---|---|
| 972 | 300 B random / text | 1.000 / 1.000 | 1.011 / 1.028 |
| 972 | 3000 B random / text | 1.000 / 1.000 | 1.001 / 1.023 |
| 96 | 40 B random / text | **1.095 / 1.138** | 1.095 / 1.136 |

The detection properties are asserted exhaustively in `arq/tests/test_stream_integrity.py` (I2):

- all 8 032 single-bit flips of a 1000-byte message;
- every burst of 1–32 bits at every start position of a 100-byte message;
- 20 000 random 2-bit and 20 000 random 3-bit patterns.

None passes.

## (b) Coherent frames gated on `converged`

**Design.** `arq.phy.decoder_converged(res)` reads `RungRx.converged`. `AdaptiveLink._to_frame`
— the one site every receive path shares — parses a reception's bits only if its decoder
converged. An unconverged reception is counted in `unconverged_drops` and still fed to Chase as
the failed look it is. A Chase-combined decode is parsed only if the combined BP decode reached a
codeword (`out.success`); the accumulator is kept for the next look. The robust and floor families
have no syndrome and set `converged=True` on every reception, so the rule is a no-op for them by
construction. `AdaptiveLink(require_converged=False)` restores the old receiver for the paired
harness; no station flag exists. Receiver-only, no wire change.

**Measurement** (`scripts/run_converged_gate.py`, `passband-sim`, 64 frames per cell). Grid:

- rungs 0–8, with `RungLink(frac_spaced=True)` and the ladder's shipped adaptive tap lead;
- AWGN at floor −7/−5/−3 dB@4k;
- `ccir_good` and `ccir_moderate` at floor −3/0/+3 dB@4k.

Every reception is scored under both rules, so the pairing is exact. Positive control: 16/16
bit-exact at +20 dB AWGN on every rung.

| | receptions | correct | correct & **unconverged** (lost by the gate) | wrong | wrong & **converged** (not removed) |
|---|---|---|---|---|---|
| single look, 27 rung × channel cells | 5 184 | 4 391 | **0** | 791 | **0** |
| Chase, decisive combines (the second look failed alone) | 224 | 82 | **0** | 142 | **0** |
| Chase, all combines | 1 150 | 799 | 1 | 351 | 0 |

G1 and G2 did not fire. The one unconverged-but-correct combine (rung 1, `ccir_good`, +16 dB)
was a pair whose second look decoded and converged by itself. The station returns that direct
decode before it consults Chase, so the combine is never reached. Per-rung spread of wrong
outputs, all removed: 0–77 per cell (rung 7 AWGN the most). No wrong output in this grid passed
CRC-16 either, which at 2⁻¹⁶ is expected. What the gate adds is that a wrong output must now also
satisfy every LDPC parity check before CRC-16 is consulted. Measured here, and on the rung-8 idle
null (0 of 3914, `false_accept_2026-09-27.md`), a wrong output never has.

## (c) `known_bits` off while IDLE

**Design.** `AdaptiveLink.receive(idle=...)` records the caller's session state for the window.
`known_for` returns no claim while it is IDLE and counts `known_bits_idle_skips`, which the
station logs. The station and the streaming receiver both pass `idle=sess.is_idle`. Receiver-only.

**Cost.** The structural prior's decode gain on the deep robust CONNECT scan is forgone. The gain
was measured on rung 16 data (0.83 dB), not on the 232-bit CONNECT block, so the loss there is
unmeasured. In session the claim is unchanged.

**Test (K1).** With `known_bits="structural"` and robust establishment, an IDLE window scans the
robust candidates with no claim on any of them. The same link, in session, claims again
(`arq/tests/test_integrity_receive.py`).

## What changes in the per-day expectations

`false_accept_2026-09-27.md`'s table now carries an "after 2026-09-28" column. In short:

- The default idle station's coherent contribution falls by at least the gate's factor: 0 of
  3914 noise outputs converged, a 95 % bound of 7.7e-4.
- The known-bits idle rows return to the claim-off rates.
- In session, below-floor traffic can no longer deliver corrupt bytes except at ~2⁻³², on top
  of the frame's 2⁻¹⁶. The ~1 per 39 days of corrupt delivery on rung 19 becomes ~1 per 39 days
  of a refused message, which the sender resends in a new session.

## What this does not establish

- **No real path, no radio.** The converged leg is `passband-sim` on Watterson channels; the
  session legs are `sim` with frames handed across directly.
- **The wrong-and-converged rate is bounded, not counted.** 0 of 791 + 142 + 3914 gives a 95 %
  bound of about 6e-4 per wrong output, which is far weaker than the analytic LDPC figure. The
  per-day rows use the bound.
- **Sender recovery is the caller's.** A refused message is reported (`peer_integrity_abort`,
  nonzero exit) and not resent automatically. No in-session whole-message retransmission exists:
  it would need a sender rewind the wire cannot signal without a header change.
- **The legacy-peer lost-handshake case** delivers the trailer as 4 bytes of data.

## Tests and register

- `arq/tests/test_stream_integrity.py`: I1–I4, the drain path, the reason-byte guard, the
  compressed path.
- `arq/tests/test_integrity_receive.py`: (b) direct and Chase, the paired before arm, and (c).
- Updated `arq/tests/test_turn.py`: the rechunk tests now compare against the sealed stream.
  Seven SACK/chunk-count tests pin the raw message against a hand-driven peer that sends no
  capability byte, and now say `end_to_end_crc=False`.
- Register rows in `scripts/tests/reachability.py`, all `required` and green:
  - `stream_crc32_seal`
  - `stream_crc32_verify`
  - `stream_integrity_verdict`
  - `coherent_converged_gate`
  - `known_bits_off_while_idle`

Harnesses:

- `scripts/run_integrity_session.py` writes `results/integrity_session_2026-09-28.json`.
- `scripts/run_converged_gate.py` writes `results/converged_gate_2026-09-28.json` (single look
  and all combines) and `results/converged_gate_chase_2026-09-28.json` (the decisive-combine
  rerun).
