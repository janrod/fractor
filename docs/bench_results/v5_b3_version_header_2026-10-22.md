# W-v5 B3: the version-5 header (2026-10-22)

Dated record; not edited after the fact. Evidence class `sim` (unit tests; nothing keyed, the bench was off).
Step B3 of the v5 bump ([PRD §4](../reference/prd_wire_v5_2026-10-13.md)).

**The falsifier, from the PRD before the build.** A v5 parser rejects every v4 frame attributably, never
silently.

## What changed

- `arq/frame.py`: `_VERSION = 5`; `FRAME_VERSION` is public. Version 5 keeps version 4's 9-byte layout. A
  frame stamped 4 is CRC-checked under that layout: a passing one is `VersionMismatch(seen=4, ours=5,
  crc_ok=True)`; a failing one is `None`. It is never parsed as ours, because its Rate Idx is v4-numbered. The
  compact frame keeps nibble 6.
- `arq/link.py`: `_to_frame` records a CRC-valid foreign version in `AdaptiveLink.peer_version_mismatch`. The
  frame is still dropped.
- The station logs `peer_version_mismatch` (`seen`, `ours`) once per process. It also prints that both ends
  must run the same version.
- The reachability row `version_mismatch_log` moves from `known_dead` (since review 2.9) to `required`.
- PROTOCOL §5.5 and §5.6 now describe version 5. The §5.6 test vector was recomputed for Rate Idx 3, the v5
  anchor: `54 0a 06 31 90 22 a2 10 02 43 51 70 47`. The same method reproduces the old v4 vector byte for
  byte. A test now pins the vector; before this, none did.

## The falsifier holds

- Every frame type × three payload sizes × three header extremes, stamped v4, with and without a session id:
  every one is `VersionMismatch(seen=4, crc_ok=True)`
  (`test_every_v4_frame_type_is_rejected_attributably_never_silently`).
- The same frame through the link records `peer_version_mismatch == 4` and returns no frame. A v5 frame still
  delivers (`test_a_peer_on_another_frame_version_is_recorded_not_delivered`).

## Side effects

- **Noise.** Random 972-bit blocks yield a truthy result 5 times in 16, not 6: nibble 5 is now ours and
  nibble 4 is CRC-checked. Measured 0.3045 over 4000 blocks; the test's bound is now 0.27–0.36.
- **Golden vectors.** The vectors (`arq/tests/golden/`) are seeded random bits, not frames, so the header
  bump does not move them. B5's re-cut is a check, not a regeneration.
- **Known bits.** The station's default `--known-bits crawl` forces the version nibble to 5 on the crawl
  block. A v4 frame decoded there fails its CRC and reads as `None`. The claim is skipped on idle windows
  (owner gate 2026-09-28, item 3(c)), and a v4 peer's CONNECT arrives on one. So a mismatched pair is still
  reported at establishment, though not inside a session.

## Tests the header bits moved (each traced, as in B2)

All six pass unchanged with `arq.frame._VERSION = 4`, so the nibble is the cause in every case.

| test | what moved | fix |
|---|---|---|
| G2 real-capture replay (`test_receiver_commanded_rate`) | the 2026-09-13 capture's frames are v4 on the air; v5 reports them as a v4 peer | the replay parses as v4 (monkeypatched) |
| plateau trap (`test_streaming_rx`) | the trap lives in the traced v4 bytes, and the receiver parses frames to end the burst | the whole test runs as v4, as B2 kept the v4 `rate_idx` |
| DD retry below the floor (`test_robust_dd_retry`) | rung 8 seed 1 is now a shipped decode | seed 2; of seeds 0–15 the shipped receiver loses 7, the retry recovers all 7 |
| robust guard at −17 dB (`test_wallclock_sim`) | 1010.324 → 982.292 s; only the last key-up, rung 6 → 5 | re-pinned; the move is exactly rung 6's frame minus rung 5's (45.756 − 17.724 s) |
| idle blind gap, both tests | under v5 the straddled CONNECT decodes on 40/40 seeds | session id 1 (17 of seeds 1–24 reproduce) |

The blind-gap result looked like a protocol change, so it was traced. At +17 dB, whether the responder's late-opened
window decodes the truncated CONNECT is close to deterministic per codeword; the channel seed barely matters. Across
8 session ids, v4 and v5 each decode 3 of 8, just different ones. Session id 42's v5 codeword happens to decode. The
blind gap is not fixed by v5.

**Replaying the v4 corpus.** The real-HF recordings carry v4 frames. Re-scores that judge bit-exactness against the
known payload are unaffected. A tool that parses recorded frames with `Frame.from_bits` now gets `VersionMismatch`:
- `scripts/sdr_capture_decode.py`;
- the structural check in `scripts/run_known_bits_real_captures.py`.

Each must set `arq.frame._VERSION = 4` for a v4 recording, as the G2 test does.

## Not done

A mixed-version pair is not exercised on the bench (B8).
