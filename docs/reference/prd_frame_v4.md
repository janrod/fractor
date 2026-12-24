# PRD — WS3: frame v4, the one wire break

**Status:** Draft (design, no code). Owner: pre-authorized to proceed through the WS2→WS3→WS4
cycle 2026-08-29 ("keep going with WS2, 3 and 4"). Gate record: §8 — **this is a WIRE BREAK
and the version-field/migration decisions in §8 are the load-bearing call the owner must
ratify before code.** **[gated, L]** (`todo_from_review_2026-08-29.md` WS3;
`adversarial_review_2026-08-29.md` ops 3.)

**One-line:** Bump the frame format once, and spend that break on the six wire needs the
2026-08-29 review and fuzzer surfaced — a widened version + a capability set, a callsign, an
SNR-unknown sentinel, a per-burst frame-count announcement, a Doppler-operand agreement, and
a stream-completion signal — so that v0.05 can refuse a mismatch cleanly instead of
silently mis-parsing, an unattended `--serve` identifies itself, the WS2 timing model reads
the burst length off the wire, and a truncated delivery is never reported as complete.

**Stance:** proven, but better (`CLAUDE.md`). Every field below names an incumbent baseline
(`prior_art_arq.md`): ARDOP's session ID + repeated-byte version robustness + auto-timing
handshake, VARA's per-session ACK divergence, all three protocols' mandatory callsign, and
Mercury's control/data split. The improvement is that our header already carries 8-bit SNR +
Doppler telemetry richer than any of them, and the missing pieces are the *identity and
framing* layer, not the modulation — the cheapest wire break we will ever get, because the
2-bit version field is saturated at 3 and the next insert aliases to 0.

**Scope discipline:** WS3 changes **what the header carries**, never what the state machine
decides (that is WS2) or what the ladder ranks (that is WS4's append). Every field either
completes an already-designed consumer (`snr_q` sentinel → WS1 1.3; announced count →
WS2 §3.4(2)'s hook; F1 completion → the fuzzer's open finding) or adds an identity byte the
regulator requires. No new protocol behaviour is invented here that a settled answer exists
for.

---

## 1. Problem — six needs, each traced to its finding

Each need is a *confirmed* defect or a fuzzer/regulatory gap, not a hypothesis. The concrete
failure it causes on today's v3 wire is stated in the same breath, per `CLAUDE.md`.

### 1.1 Version + capabilities — the saturated 2-bit field

`arq/frame.py:58` pins `_VERSION = 3` into a **2-bit** field (`(_VERSION & 0x3) << 62`).
Three is its maximum; a v4 would alias to 0. The parser's only version guard is
`if version != _VERSION: return None` (`frame.py:198`) — so a future v5 frame arriving at a
v4 station is **dropped as if the CRC failed**, indistinguishable from noise. The failure
today: the *next* wire break after this one is unrepresentable, and any version mismatch is
**silent and unattributable** — a v4 station hearing a v3 peer, or vice versa, sees only
"nothing decodes," with no way to log "wrong protocol version" versus "bad channel." The
review calls this "the next wire break is the last cheap one" (ops 3); we must both widen the
field so v5, v6, … exist, *and* carry a capability set so a station can name what it can and
cannot do (announced-count support, Doppler operand, robust-control, T/2 — future) rather
than inferring it from a version number alone.

### 1.2 Callsign — no identification anywhere

Review Tier 2, first bullet: "No callsign anywhere (frame, CONNECT payload, default
`--message`) — unattended `--serve` transmits unidentified: JA compliance gap; every
incumbent carries callsigns." The station already threads a `--callsign` arg into its logs
and default message text (`station_v0_03.py:564`, `:655`), but **nothing puts it on the
wire** — the CONNECT payload today is three repeated turnaround bytes only
(`_timing_payload`, `turn.py:527`). The failure: an unattended responder answering CONNECT
over the air is legally unidentified under JA (and every other) regulation, and a monitoring
station cannot attribute a transmission to a licensee. Every surveyed protocol carries a
callsign; this is a correctness/compliance gap, cheap to close while the format is open.

### 1.3 snr_q unknown sentinel — completes WS1 1.3

Review T4 (found independently by 5 of 7 reviewers, reproduced by execution): an empty
listen window yields NaN SNR, mapped to 0.0, stamped into the next frame's `snr_q` — a
**fabricated** −0 dB report that crashes the peer's rate to the anchor or livelocks it. WS1
1.3 fixed the *code* side (never overwrite `_last_snr` from a window that decoded zero
frames) but explicitly deferred the wire half: "Wire sentinel arrives with v4 (3.4)." The
gap today: `doppler_q` has a real "unknown" value (255, `frame.py:60`) but `snr_q` does
**not** — every one of the 256 signed-half-dB codepoints is a legitimate measurement, so
there is no way to say "I have no SNR measurement for your path." A recovery frame after a
silent window must currently either lie (send a stale or zero value) or the code-side guard
must paper over it. v4 gives `snr_q` a genuine sentinel matching `doppler_q`'s, so
"no measurement" is a first-class wire state and the peer keeps its current rung instead of
crashing.

### 1.4 Burst-length announcement — completes the WS2 timing model

Review T1.3, reproduced from shipped constants: "Nothing on the wire announces burst
length." `_peer_burst_frames` is set from the **last-heard DATA count** (`turn.py:957`:
`max(1, len([f for f in frames if f.type is FrameType.DATA]))`) — a *retrospective*
heuristic, and the "peer's announced burst" docstrings are false. Two failures: (a) the WS2
streaming receiver exposes an `expected_burst_frames` hook (`streaming_rx.py:360`) that is
`None` pre-v4, so the announced-count burst-end signal (streaming §3.4(2)) — the one robust
to an `end_of_turn` frame that fails CRC — cannot fire; and (b) the pre-WS3 truncation the
2.5/2.6 work disclosed: the *first* burst has no prior DATA count to derive from, so a first
burst ≥ ~4.4 s of airtime overran the responder's post-CONNECT_ACK window mid-burst. The
sender already **knows** its burst length before it keys — `_max_frames()` returns it and
`_build_burst` cuts exactly that many (`turn.py:587`, `:646`) — so the count is free to
stamp. v4 puts it on the wire; the receiver knows every reply's frame count a priori.

### 1.5 Doppler-operand exchange — kills the `--doppler` misconfiguration trap

Review Tier 2, "Operator traps": "`--doppler` operand asymmetry (one end forgetting the flag
→ persistent rung mismatch at healthy SNR)." The symmetric rate rule (`AdaptiveLink`, the
stateless selector) evaluates a Doppler value both ends must agree on to predict the same
rung; today that value comes from a per-station CLI flag (`args.doppler`,
`station_v0_03.py:528`) with no wire agreement, so one end setting `--doppler 0.1` and the
other omitting it produces a **persistent tx/rx rung split at healthy SNR** with no error
surfaced. The failure is silent goodput loss and repeated re-cuts. v4 carries the
Doppler-operand agreement in the CONNECT capability exchange so both ends evaluate the rule
on the same number.

### 1.6 F1 stream-completion / length signal — the fuzzer's silent-truncation finding

`fuzz_findings_2026-08-29.md` F1 (severity high, open, gated for WS3): on retry exhaustion
the sender sets DONE with chunks still in `_tx_queue` (`turn.py:693-695`); the receiver,
having only a prefix, also times out to DONE; **both ends close clean and the delivery is a
correct but truncated prefix, with no wire field saying so.** Reproduced across scenarios
(`heavy_loss`/43 → 888/1500 B; `adaptive`/98 → 3996/4000 B). This chains into the review's
ops finding: "exit code 0 + success-shaped JSONL on retry-exhaustion DONE (`more_fragments`
is never read by any receiver path) — a truncated transfer can count toward the alpha's
'3 clean outings'." The root cause is structural: "the frame format has no 'final byte count
/ stream length' field the receiver could check its reassembled length against." A fix is a
wire change, so it was correctly gated here. v4 gives the receiver a way to tell a complete
delivery from a truncated one, and gives `TurnSession` an honest delivery verdict the ops
exit code can read.

---

## 2. The wire format — v3 vs v4, side by side

### 2.1 The v3 header (64 bits, as built — `arq/frame.py`)

| field | bits | v3 semantics |
|---|---:|---|
| version | 2 | format version — **saturated at 3** |
| type | 3 | `FrameType` (8 values, full) |
| seq | 8 | sender frame seq (mod 256); doubles as the SACK bitmap on ACKs |
| ack_seq | 8 | cumulative sequence being acked |
| rate_idx | 5 | ladder index the sender is USING (16-rung ladder → 5 bits, append-room to 32) |
| snr_q | 8 | reverse-path SNR@4k, signed half-dB — **no unknown sentinel** |
| doppler_q | 8 | reverse-path Doppler, 0.05 Hz steps, 255 = unknown |
| session_id | 8 | connection identity (ARDOP rule) |
| flags | 4 | more_fragments / compressed / end_of_turn / more_queued |
| length | 10 | payload length in bytes (0..1023) |
| **total** | **64** | + `length` payload bytes + CRC-16 |

### 2.2 The v4 header (the recommended layout)

**Design call (§8-A): grow the header by exactly one byte (64 → 72 bits, 8 → 9 bytes) for the
per-frame fields, and put the *per-session* fields (callsign, capabilities, Doppler operand)
in the CONNECT/CONNECT_ACK payload where they ride once, not every frame.** The rationale is
the cost side (§5): the anchor is already airtime-bound (WS2 §4), so per-session fields must
not ride in every frame. The header has three per-frame needs — the snr_q sentinel (free, a
codepoint not a field), the +2 version widen, and the +5 burst-length count, plus the +1
`stream_complete` flag — which total +8 bits over v3, exactly one byte, with zero spare
(§2.2 table). On a zero-padded frame that byte costs no airtime, only one byte of payload
capacity (§5.1).

| field | bits | v4 change | rides |
|---|---:|---|---|
| version | **4** | **widened 2→4** (values 0..15; v4 = 4) — the whole point | header |
| type | 3 | unchanged | header |
| seq | 8 | unchanged | header |
| ack_seq | 8 | unchanged | header |
| rate_idx | 5 | unchanged (append-only ladder growth stays in-band; §8-D) | header |
| snr_q | 8 | **sentinel added**: `SNR_UNKNOWN = 0x80` (−64.0 dB codepoint) reserved as "no measurement" (§2.3) | header |
| doppler_q | 8 | unchanged (255 already = unknown) | header |
| session_id | 8 | unchanged | header |
| flags | **5** | +1 bit: **bit4 = stream_complete** (F1, §2.5) | header |
| burst_len | **5** | **NEW**: frames in THIS burst (1..31; 0 = unannounced/legacy) — the announced count (§2.4) | header (every DATA frame; see §2.4) |
| length | 10 | unchanged | header |
| **total** | **72** | header grows 64 → **72 bits**, packed to **9 bytes** | — |

Version-widen (+2) + stream_complete flag (+1) + burst_len (+5) = **+8 bits** net (the snr_q
sentinel costs 0 — it is a reserved codepoint). 64 + 8 = **72 bits = a clean 9 bytes, zero
spare** (the 5-bit `burst_len` spends the bit an earlier 4-bit draft held reserved — see the
gate record R1). Choosing a byte-aligned 9-byte header (was 8) keeps `to_bits`/`from_bits`'
`np.packbits` path simple.

**Alternative considered and rejected (§8-A):** grow nothing, steal the burst_len from the
10-bit `length` field (cap payload at 511 B, free 1 bit — insufficient for a 5-bit count) or
from `seq` — rejected because `seq` doubles as the SACK bitmap on ACKs and `length` at
1023 B is load-bearing for the k=1458 rung's 172-byte-plus chunks. The +1 byte is the honest
cost and §5 shows it is ~0.8% of the anchor frame (8 bits of 972) — and on a zero-padded
frame it costs zero airtime, only 1 byte of max payload capacity.

**CONNECT / CONNECT_ACK payload (the per-session fields — v4):**

```
byte 0..2   turnaround, 10 ms units, repeated 3× (v3 _timing_payload, unchanged)
byte 3      capabilities bitfield (see §2.6): bit0 announced_count, bit1 doppler_operand,
            bit2 stream_complete, bit3 robust_control (WS4, reserved), bits4-7 reserved
byte 4      doppler_operand_q — the agreed Doppler the symmetric rate rule evaluates,
            quantized as doppler_q (0.05 Hz steps, 255 = "no operand / measure it")  (§1.5)
byte 5      callsign length L (bytes), 0..12
byte 6..6+L callsign, ASCII, uppercase A-Z/0-9/'/' (§2.7)
```

Callsign and capabilities ride **only** in the establishment handshake and (per §4) in the
periodic-ID KEEPALIVE — never in every DATA frame. This is the ARDOP model: identity and
timing are negotiated at connect, data frames stay lean.

### 2.3 snr_q sentinel quantization

`quantize_snr` today maps `snr_db` to a signed byte in half-dB steps, clipped −128..127, so
byte `0x80` = −64.0 dB is a *reachable but meaningless* value (no HF path runs at −64 dB@4k;
the deepest decodable point is ≈ −20). v4 reserves `0x80` as `SNR_UNKNOWN`, mirroring
`doppler_q`'s 255. `quantize_snr(None)` → `0x80`; `dequantize_snr(0x80)` → `None`; the
half-dB grid loses exactly one deep codepoint no operating point uses. `AdaptiveLink` and the
rate controller read `None` as "keep the current rung" (the conservative branch WS1 1.3
already added on the code side), so a post-silent-window recovery frame carries an honest
"unknown" instead of a fabricated 0.0.

### 2.4 burst_len quantization and where it rides

`burst_len` is the frame count of the burst the sender is transmitting *right now*, known
before key-down from `_max_frames()` (`turn.py:587`). **5 bits caps the announced count at
31** (R1, settled by measurement — the earlier 4-bit draft was a real truncation bug). The
deployed station sets **both** `max_burst_frames = 16` and `adaptive_burst_cap = 16` from
`--max-burst` (default 16, `station_v0_03.py:94-95`), overriding the `TurnConfig` default; at
the **top rung** (`frame_airtime_s ≈ 0.369 s`) `by_time = 15.0/0.369 = 40`, so `_max_frames`
returns the **full 16** for any Doppler ≤ ~0.9 Hz — routinely, on the good-channel path that
is the whole point of the top rung (`turn.py:600-606`). A 4-bit field maxes at 15, so a
genuine 16-frame burst would announce 15 → the receiver's `expected_burst_frames` stops one
frame early → the burst truncates, the precise failure the announced count exists to prevent.
5 bits (max 31) closes it and gives headroom if `--max-burst` is ever raised. 0 =
"unannounced" (legacy/degraded); a burst larger than 31 (not reachable at today's cap)
announces 0 and falls back to `end_of_turn`/ceiling.

**Design call (§8-B): stamp `burst_len` on every DATA frame of the burst, not just the
first.** The first-frame-only alternative is smaller in spirit but fragile: if the first
frame fails CRC, the announced count is lost for the whole burst — exactly the failure mode
the announced count exists to be *robust to* (a CRC-failed `end_of_turn` is why WS2 §3.4(2)
wants the count at all). Stamping it on every DATA frame costs 5 bits already budgeted in the
header and means **any** decoded frame of the burst tells the receiver how many to expect.
Control frames (CONNECT/ACK/KEEPALIVE/DISCONNECT) set `burst_len` to their own tiny count
(usually 1). This is the WS2 §3.4(2) `expected_burst_frames` hook's source: the streaming
receiver reads it off the first successfully decoded frame and stops at the announced airtime
without waiting for `end_of_turn`.

### 2.5 stream_complete flag (F1)

**Design call (§8-C): a per-message completion bit on the final `end_of_turn` DATA frame,
not a total-length-at-CONNECT.** Three candidate designs (§1.6), adjudicated:

- **Total-length-known-at-CONNECT** — the receiver checks reassembled length against an
  advertised total. Rejected as the *primary* mechanism: the sender does not always know the
  total at CONNECT (a streaming/interactive session, the future TUN tunnel, appends), and a
  wrong advertised length is itself a new silent-failure surface. It is, however, a clean
  *optional* cross-check when the total is known (a capability), so it rides as an optional
  CONNECT payload extension, not a requirement.
- **Explicit end-of-stream marker (a distinct frame type)** — rejected: the 3-bit
  `FrameType` space is **full** (8 values, `prd_turn_protocol.md` "Considered, not built");
  spending the version break to also add a frame type is more than F1 needs.
- **Per-message completion bit (chosen)** — `flags` bit4 `stream_complete`, set only on the
  final DATA frame that carries the last chunk of the message *and* `end_of_turn`. The
  receiver's delivery is **complete iff it decoded a frame with `stream_complete=1`**; a DONE
  reached by retry exhaustion never saw that bit, so the receiver knows its buffer is a
  truncated prefix and `TurnSession` returns a truthful delivery verdict (§4). This is the
  minimal, robust signal: it distinguishes "gave up mid-stream" from "delivered everything"
  with one bit, needs no total known in advance, and composes with the optional length
  cross-check above. F1's `xfail(strict)` pins flip to passing completion-signal tests (§6).

Semantics: `stream_complete` is the *message* boundary (the whole payload stream is
delivered), distinct from `end_of_turn` (the *burst* boundary — this key-down is over) and
`more_fragments` (this chunk continues into the next DATA). A message can span many bursts;
only the truly final frame sets `stream_complete`.

### 2.6 capabilities bitfield

One byte in the CONNECT/CONNECT_ACK payload; each bit is a feature the sender *implements and
will use*, so the peer can refuse or degrade knowingly (§3):

| bit | capability | consumer |
|---:|---|---|
| 0 | announced_count | receiver trusts `burst_len` for burst-end (else falls back to `end_of_turn`/ceiling) |
| 1 | doppler_operand | both ends evaluate the rate rule on `doppler_operand_q` (§1.5) |
| 2 | stream_complete | receiver requires the completion bit for a "complete" verdict |
| 3 | robust_control | **reserved for WS4** (control rides the robust waveform) — declared here so WS4 needs no further break |
| 4-7 | reserved | future (T/2 negotiation, dense-pilot geometry WS5, …) — declared, not spent |

The capability *set* is the improvement over a bare version number: v4↔v5 stations that share
a subset of capabilities can interoperate on that subset instead of an all-or-nothing version
match — the graceful-degradation path the review asked for.

### 2.7 callsign sizing

JA callsigns are ≤ 7 characters (e.g. `JA1ABC`, `JH1XYZ/1`); international callsigns run to
~7 plus a portable/secondary suffix (`/P`, `/QRP`, `/1`), and ITU permits up to ~10 for the
longest allocations. **Size the field at 12 bytes** (length-prefixed, so short calls cost
only their length): covers every national format plus a two-char suffix with margin. ASCII
uppercase A-Z, 0-9, and `/` — no compression. **Compression rejected:** a 6-char base-40
pack saves ~2 bytes on a field that rides once per session (CONNECT + periodic ID), against
the cost of a codec both ends must agree on bit-exactly and a fuzz surface for malformed
packs; the airtime saving is nil (the callsign is not in DATA frames) and the complexity is a
liability. Plain length-prefixed ASCII is the right call.

---

## 3. Negotiation + migration

### 3.1 Capability exchange at CONNECT

The initiator's CONNECT payload carries its callsign, capability byte, and Doppler operand
(§2.2). The responder's CONNECT_ACK echoes its own — so after one round trip each end knows
the other's callsign and the **intersection** of capabilities. Rules:

- `announced_count`, `stream_complete`: used iff *both* advertise them (a v4↔v4 session).
- `doppler_operand`: if both advertise it, both evaluate the rate rule on
  `doppler_operand_q`; the initiator proposes, the responder's CONNECT_ACK confirms or
  substitutes its own (min of the two, the conservative — a higher Doppler locks more
  good-channel rungs). If either omits it, both fall back to per-station measurement (today's
  behaviour), and a log line records the asymmetry so the misconfiguration is **diagnosable**
  rather than silent (§1.5).
- callsign: logged and used for periodic ID regardless of the peer's version.
- version pin (review attack 6): once CONNECT establishes the peer's version, the parser pins
  it for the session so it need not dual-check every in-session frame (§9). The pin is
  **re-derived from each new CONNECT** — a same-`session_id` reconnect means the peer restarted,
  and `on_burst` already wipes receive state on a fresh CONNECT (`turn.py:898-908`) — so a
  mid-session version change is impossible **by construction**, not by omission.

### 3.2 The v3/v4 mismatch — clean break, but DIAGNOSABLE

No interop is required (`CLAUDE.md`: clean-sheet, no ARDOP/Winlink/PACTOR compatibility). But
a mismatch must be **attributable**, not silent — the review's core ops complaint. Today
`from_bits` does `if version != _VERSION: return None` (`frame.py:198`), so a version mismatch
is byte-for-byte indistinguishable from a CRC failure or channel noise.

**Design: version-aware parse with a diagnosable-mismatch path.**

1. `from_bits` first reads the top 4 bits (the widened version field) **before** trusting any
   other field — this is why the version field must stay at the top of the header and only
   *grow* into bits below it, never move.
2. It CRC-checks the frame under the *claimed* version's layout. A v4 station knows v3's
   layout (64-bit header, 2-bit version) and v4's (72-bit header, 4-bit version); on a decoded
   frame whose top 2 bits read as a valid v3 version *and* which passes a v3-layout CRC, it is
   a genuine v3 frame → return a `VersionMismatch(seen=3, ours=4)` sentinel, not `None`.
3. The station's receive path logs `version mismatch: peer speaks v3, we speak v4` **once per
   session attempt** and refuses the session with an attributable error and a nonzero exit —
   the operator sees "wrong protocol version," never "nothing decoded."
4. A version the station does not know (v5 at a v4 station): the 4-bit field decodes the
   number, the layout is unknown so the CRC cannot be checked, but the station logs
   `unknown version 5 (we speak up to 4)` — still attributable, because the widened field
   *carries the number*. This is the whole reason to widen now: v3's 2-bit field cannot even
   report which version it saw.

**The safe-distinguish invariant (corrected per R2 — the dangerous direction is a v3 parser
reading a v4 frame, not the reverse).** A v4 parser reading a v3 frame is the easy case (it
reads the full 4-bit field, sees the number, CRC-checks under the claimed layout). The
*field-dangerous* case is a **v3 parser that lingers during migration and hears a v4 frame**:
it reads only the **top 2 bits** of the widened version field, so it must not accidentally
accept a v4 (or any future) frame as its own v3 layout. For v4 this is safe **by the value 4
itself**: v4 = `0b0100`, whose top 2 bits are `0b01` = 1 ≠ 3, so a v3 parser drops it cleanly
(the number 4 was chosen for exactly this). It is *not* safe by any "≥ 12" argument — that
argument had the parse direction backwards.

**Hard migration invariant (permanent spec constraint — reserve versions 12–15 forever).**
A v3 parser reads top-2 = `0b11` = 3 and accepts its own layout for **any** version in
{12, 13, 14, 15} (all of which have top 2 bits `0b11`), then leans entirely on the ~2⁻¹⁶ CRC
over the wrong byte span to reject it. To make cross-version safety a *guarantee* rather than
a CRC gamble, **version numbers 12–15 are reserved forever and must never be assigned** — no
future version may have top 2 bits `0b11`. This costs four of the twelve new codepoints the
widened field buys (8 remain: v4 plus v5–v11), and it makes it *impossible* for any surviving
v3 parser to mis-accept a future frame as v3-layout. The hazard requires a v3 parser to still
exist in the field (§3.3 retires v3 *emit*, but parsers may linger during migration); reserving
12–15 makes the mis-accept impossible rather than merely improbable. Verified by a dedicated
test (§6): every reserved version is asserted unassignable and a synthetic v4 frame is
confirmed to fail a v3-layout parse by value, not by CRC.

### 3.3 What migration is NOT

No dual-stack runtime negotiation down to v3 (we do not implement v3 encode after v4 ships —
clean break). No field-station interop across the break: both ends run the same generation,
as with the v2→v3 turn-protocol break (`prd_turn_protocol.md` Decisions §2). The migration
work is entirely: (a) the version-aware *parse* so a mismatch is diagnosable, and (b)
retiring v3 emit from the deployable once v4 lands. `arq/session.py`'s stop-and-wait path
(v2 semantics) is already retired to the archive station lineage and is out of scope.

---

## 4. Per-field consumer wiring

Which code reads each field, and what changes downstream. All are additive to existing
consumers — no consumer is rewritten.

| field | consumer | wiring |
|---|---|---|
| `snr_q` sentinel | `AdaptiveLink.on_peer_report` / rate controller | `dequantize_snr(0x80) → None`; the existing `snr_db is None` conservative branch (`link.py:169`) already keeps the current rung — v4 makes the wire able to *say* None instead of the code guarding a fabricated 0.0 (WS1 1.3's other half) |
| `burst_len` | `StreamingReceiver.receive_window` | fills the `expected_burst_frames` hook (`streaming_rx.py:360`) from the first decoded DATA frame's `burst_len`; the announced-count burst-end path (§3.4(2)) fires without waiting for `end_of_turn`. Also replaces the retrospective `_peer_burst_frames = last-heard DATA count` (`turn.py:957`) with the announced value, fixing the first-burst window-size guess (T1.3) |
| `stream_complete` | `TurnSession` delivery verdict + station exit code | the session's "delivered" is complete iff a `stream_complete=1` frame was decoded; a retry-exhaustion DONE (`turn.py:693`) without it → truncated. The station's honest exit (WS6.4: "nonzero on retry-exhaustion DONE") reads this instead of the never-consumed `more_fragments` |
| callsign | station config, logs, periodic-ID policy | responder adopts the peer callsign from CONNECT (logged with an absolute timestamp, WS6.3); the periodic-ID policy (WS6.7) keys an ID KEEPALIVE off it every N minutes of an active session |
| capabilities | the Doppler operand + future features | bit1 wires `doppler_operand_q` into the symmetric rate rule (`link.py`, both ends the same value); bit0/bit2 gate the announced-count and completion behaviours; bit3 is WS4's robust-control hook, declared not spent |
| `doppler_operand_q` | `AdaptiveLink` rate rule | both ends evaluate the good-channel-rung gate on the agreed value (§3.1), killing the `--doppler` pair-misconfiguration split (§1.5) |

The `_max_frames()` value that already exists at burst-build time (`turn.py:587`) becomes the
`burst_len` the frame stamps — so the sender announces exactly what it cuts, and the
model-vs-emitter drift class (`CLAUDE.md`) cannot open here: one number, one source.

---

## 5. Cost side

### 5.1 Airtime of the header growth, per rung

The header grows 64 → 72 bits (**+1 byte**). Airtime cost is that byte as a fraction of the
frame, per rung — an operating-point-qualified number, not a scalar:

| rung | k (bits) | v3 frame bits (hdr 64 + payload + CRC 16) | +8 hdr bits | added airtime share |
|---|---:|---:|---:|---:|
| 8 (anchor, BPSK r1/2) | 972 | 972 | +8 / 972 | **≈ 0.82%** |
| 1 (dense QAM) | ~1458 | ~1458 | +8 / 1458 | **≈ 0.55%** |
| 0 (top) | 1458 | 1458 | +8 / 1458 | **≈ 0.55%** |

The frame is zero-padded to `k`, so the +8 header bits displace 8 bits of payload capacity,
not 8 bits of extra airtime — the airtime is fixed by `k`. **On a padded frame the header
growth costs zero airtime and at most 1 byte of payload capacity** (a chunk shrinks from e.g.
113 → 112 bytes at the anchor). The airtime shares above are the pessimistic reading (if the
frame were payload-full); the realistic reading is **~1 byte off max payload per frame**,
which at the anchor's 113-byte chunk is < 1% of goodput and below the RRC/preamble airtime
that dominates a short frame anyway. The anchor is airtime-bound (WS2 §4: 3.23 s floor at
burst 1), and this change does not move that floor.

The **per-session** fields (callsign 6-13 B, capabilities 1 B, operand 1 B) ride in CONNECT +
CONNECT_ACK + periodic ID only. A JA6-char callsign adds ~9 bytes to two handshake frames per
session — amortized to nothing over any real transfer (`prd_turn_protocol.md` M7 measured
anchor-rate control as a fixed per-session cost the same way). Periodic ID (WS6.7) is a
KEEPALIVE every ~10 min; its callsign byte-cost is negligible against a 10-minute session.

### 5.2 What this forecloses

- **rate_idx stays 5-bit.** Widening the version field to 4 bits does **not** touch
  `rate_idx`; the ladder grows by **append** (WS4's crawl rungs), 16 → up to 32 rungs still
  fits 5 bits (`STATUS.md:175`: "Append, or bump the frame format — never reorder"). v4 does
  not spend its break on the ladder because the ladder does not need it yet.
- **A 9-byte header is the format for the foreseeable future.** The 4-bit version field gives
  **7 more assignable versions** before the *next* break (v5–v11; 12–15 are reserved forever
  by the R2 migration invariant, §3.2); the 4 reserved *capability* bits absorb small future
  additions (T/2 negotiation, dense-pilot geometry flag for WS5) without a bump. The header
  itself now carries **zero spare bits** (the 5-bit `burst_len` spends the last one, R1), so
  a genuinely new *per-frame* field would need the next version bump — an acceptable trade,
  since per-session and per-feature growth has the capability byte. This is the point of
  bundling: the next wire break should be years away, not one feature away.
- **It forecloses a bit-identical v3↔v4 Chase combine across the break** — but that was never
  available (different generations do not interoperate), so nothing is lost.

### 5.3 The fuzzer leg (WS0.5) that must stay green

The protocol fuzz harness (`scripts/run_turn_fuzz.py`, `arq/tests/test_turn_fuzz.py`) runs
over two `TurnSession` objects at the frame level. v4 changes the frame *encoding* and adds
the `stream_complete` invariant, so the fuzzer's invariant 1 ("no silent loss") gets a
**stronger** form: a DONE+DONE with unequal bytes is now a finding **and** the completion bit
must correctly flag the truncated case. F1's two `xfail(strict)` pins flip to passing tests
that assert the receiver reports incomplete when `stream_complete` was never seen (§6). The
three clean tripwires (`basic`, `seq_wrap`, `compress`) must stay 0-violation through the
encoding change — a regression in the new pack/unpack breaks one of these first.

### 5.4 The model-vs-emitter airtime cross-assert (FD1)

**Does v4 touch `CostModel`?** Yes, by one byte: `CostModel.transmission_s` and the frame
geometry must charge the 9-byte header, not 8 (`arq/phy.py`, `Frame.max_payload_bytes`
already derives from `HEADER_BITS`, so bumping `HEADER_BITS = 64 → 72` propagates the payload
cap automatically). This is small, but it is exactly the FD1 defect class (`todo` FD1:
"the model and the implementation must assert against each other") — so v4's pack/unpack
change must be paired with the existing
`test_cost_model_burst_structure_matches_what_the_phy_transmits` precedent extended to assert
the v4 header size the emitter actually produces. FD1's larger CostModel under-count (the
0.41 s/frame RRC/ramp/preamble omission) is a **separate** defect fix owned by WS2/FD1, not
WS3 — v4 only ensures the header-bit accounting stays honest across the format change and does
not silently re-open the two-codebases-no-test-between-them gap.

---

## 6. Test / acceptance plan

Every claim proven by a failing-then-green test; the format change re-runs the round-trip and
fuzz suites.

1. **Framing round-trip (`arq/tests/test_frame.py`, regenerated).** Every v4 field packs and
   unpacks bit-exact over the full range: version=4, all 8 types, `burst_len` 0..31,
   `stream_complete` both, `snr_q = SNR_UNKNOWN` ↔ `None`, `doppler_q = 255` ↔ `None`, the
   9-byte header CRC. Property test over random frames: `from_bits(to_bits(f)) == f`.
2. **snr_q sentinel.** `quantize_snr(None) == 0x80`; `dequantize_snr(0x80) is None`; every
   other codepoint round-trips a real dB value; the rate controller keeps its rung on `None`
   (the WS1 1.3 executed-proof scenario, now driven by the wire sentinel not the code guard).
3. **burst_len → announced count.** A v4 DATA frame with `burst_len=n` drives
   `StreamingReceiver.receive_window`'s `expected_burst_frames` hook; the announced-count
   burst-end path (§3.4(2)) fires without an `end_of_turn` decode — the exact case that was
   `None`-blocked pre-v4. The first-burst window-size guess (T1.3) reads the announced value,
   not the retrospective last-heard count.
   **R1 regression — the test that would have caught the 4-bit hole:** a top-rung, low-Doppler
   (≤ ~0.9 Hz) transfer that drives a **16-frame** burst through `_max_frames` (station
   `adaptive_burst_cap = 16`, top-rung `by_time = 40`), asserting the stamped `burst_len == 16`
   and the receiver's `expected_burst_frames` **does not stop at 15** — i.e. the full burst is
   captured, not truncated one frame early. A 4-bit field fails this test; 5 bits passes it.
4. **F1 completion signal — the xfail pins flip.**
   `test_f1_retry_exhaustion_truncates_silently_heavy_loss` (seed 43) and `_torture` (seed 71)
   convert from `xfail(strict)` to **passing** tests: on retry exhaustion the receiver's
   delivery verdict is `incomplete` (no `stream_complete` seen) and the session's/station's
   exit is nonzero — the truncation is *reported*, not silent. A companion test asserts a
   clean full transfer sets `stream_complete=1` on the final frame and the verdict is
   `complete`.
5. **v3/v4 mismatch diagnosability + the reserve-12–15 invariant (§3.2, R2).** A v3-encoded
   frame handed to the v4 parser returns a `VersionMismatch(seen=3, ours=4)` sentinel (not
   `None`), and the station logs an attributable "peer speaks v3" line with a nonzero session
   verdict. A v5-numbered frame (unknown layout) logs `unknown version 5`. The **correct**
   safe-distinguish direction is asserted: a **v3-layout parse of a synthetic v4 frame** drops
   it by *value* — v4 = `0b0100`, top-2 = `0b01` = 1 ≠ 3 — not by CRC. And the permanent
   migration invariant is pinned: versions 12–15 are unassignable (a test asserts the emitter
   refuses to encode them and that any {12,13,14,15}-numbered frame is the only class whose
   top-2 bits are `0b11` = a v3 parser's own value), so no future version can be mis-accepted
   as v3-layout.
6. **capabilities + Doppler operand.** CONNECT/CONNECT_ACK carry and echo the capability byte
   and `doppler_operand_q`; both ends evaluate the rate rule on the same value; the asymmetric
   case (one end omits the operand capability) is logged and falls back — a boundary-adjacent
   SNR sweep shows zero tx/rx rung splits when both advertise it (the WS1 1.12 test, now with
   the operand agreed on the wire instead of matched by CLI luck).
7. **Fuzz on v4 (WS0.5).** Re-run all scenarios at 2000 seeds/scenario on the v4 encoding:
   the three tripwires stay 0-violation; F1's `silent_loss_prefix` class is now a *reported*
   incomplete (not silent); no new violation class appears. **Add the R1 seed to this leg:** a
   top-rung low-Doppler scenario driving a 16-frame burst, asserting `expected_burst_frames`
   does not stop at 15 (the 4-bit-hole regression, item 3) survives across the seed corpus, not
   just the single pinned case.
8. **CostModel cross-assert (FD1 leg).** The header-size cross-assert test asserts the emitter
   produces a 9-byte header and `CostModel`/`Frame.max_payload_bytes` charge exactly that.

---

## 7. Staged build plan (format first, then per-consumer wiring)

Nothing merges unproven. Format + pack/unpack land and are proven bit-exact before any
consumer reads a new field.

- **3.3a — Format + pack/unpack (S/M).** `HEADER_BITS = 64 → 72`; widen version to 4 bits;
  add `burst_len` and the `stream_complete` flag; reserve the capability bits; add
  `SNR_UNKNOWN` to `quantize/dequantize_snr`; version-aware `from_bits` with the
  `VersionMismatch` sentinel; the v4 CONNECT/CONNECT_ACK payload codec (callsign +
  capabilities + operand). *Merge:* test-plan items 1, 2, 5, 8 green; the framing round-trip
  and CostModel cross-assert pass; **no consumer behaviour changed yet** (all new fields
  emitted with legacy-safe defaults: `burst_len=0`, `stream_complete` only on true final
  frame, capabilities from the station).
- **3.3b — Fuzz on v4 (S).** Re-run WS0.5 on the v4 encoding; tripwires clean; F1 class
  reported not silent. *Merge:* test-plan item 7 green.
- **3.4a — snr_q sentinel + Doppler operand wiring (S).** `AdaptiveLink` reads the sentinel
  as `None`; the operand agreement wires into the rate rule. *Merge:* items 2, 6 green; the
  WS1 1.3 and 1.12 scenarios pass driven by the wire, not code guards / CLI luck.
- **3.4b — burst_len → WS2 timing (M).** `StreamingReceiver` fills `expected_burst_frames`
  from `burst_len`; `_peer_burst_frames` reads the announced value. *Merge:* item 3 green;
  the announced-count burst-end path fires in the wall-clock sim; WS2's §3.4(2) hook is live.
- **3.4c — stream_complete → delivery verdict + callsign/ID (M).** `TurnSession` completion
  verdict from `stream_complete`; the station's honest exit (WS6.4) reads it; callsign adopted
  from CONNECT, logged, and the periodic-ID policy (WS6.7). *Merge:* item 4 green (F1 pins
  flip to passing); the station exits nonzero on a truncated DONE and identifies on air.

Each stage is behaviour-additive; a stage that only lands the encoding (3.3a) leaves the
system semantically v3-equivalent, so a regression is a bit-packing bug caught by the
round-trip test, not a protocol change.

---

## 8. Gate record — the load-bearing decisions the owner must ratify

Owner pre-authorized the WS2/3/4 designs 2026-08-29 ("keep going with WS2, 3 and 4"). This
PRD's adversarial review verdict lands here before code, per `CLAUDE.md`'s Research → Solution
→ Review → **Gate** → Code discipline.

**This is a WIRE BREAK.** v0.03 (frame v3) stations and v4 stations do not interoperate — a
clean break, no interop required (`CLAUDE.md`), but the break is real and irreversible once
the deployable emits v4. The four decisions below are the ones a later session must not
re-litigate silently; each needs an explicit owner go/no-go:

- **§8-A — Header grows 64 → 72 bits (8 → 9 bytes), zero spare.** Per-frame fields (version
  widen +2, `burst_len` +5, `stream_complete` +1 = +8) go in the header; per-session fields
  (callsign, capabilities, operand) go in the CONNECT payload. Airtime cost ≈ 1 byte of
  payload capacity per frame, ~0.55–0.82% at the padded rungs, zero added airtime on a padded
  frame (§5.1). *Rejected alternative:* steal bits from `length`/`seq` to keep 8 bytes
  (insufficient / SACK collision).
- **§8-B — `burst_len` on every DATA frame, not first-frame-only** (§2.4). Robust to a
  CRC-failed first frame, which is the whole point of an announced count.
  *Rejected alternative:* first-frame-only (fragile to the exact failure it addresses).
- **§8-C — F1 completion is a per-message `stream_complete` bit, not total-length-at-CONNECT
  nor a new frame type** (§2.5). Minimal, robust, needs no total known in advance, and the
  frame-type space is full anyway. *Rejected alternatives:* total-length (new silent-failure
  surface; total not always known); end-of-stream frame type (no type codepoints left).
- **§8-D — Version field widens to 4 bits; the ladder stays 5-bit and grows by append.**
  The break is spent on version+capabilities+identity, **not** on `rate_idx` — WS4's crawl
  rungs append within the existing 5 bits (`STATUS.md:175`). *This is the migration stance:*
  a v4 station parses version-first, CRC-checks under the claimed layout, and returns an
  attributable `VersionMismatch` instead of a silent `None` — the diagnosability the review
  demanded (§3.2). **Permanent invariant (R2): versions 12–15 are reserved forever** — never
  assign a future version whose top 2 bits are `0b11`, so no lingering v3 parser can
  mis-accept a future frame as v3-layout. This makes cross-version safety a guarantee, not a
  ~2⁻¹⁶ CRC gamble.

**The measurement that would prove the design wrong** (per `CLAUDE.md`): the v4 fuzz leg
(§5.3, §6.7) at 2000 seeds/scenario — if the v4 encoding admits any *new* silent-loss class,
or if a `stream_complete=1` frame fails to flip F1's two `xfail(strict)` pins (seeds 43/71)
to a *reported* incomplete, the design is wrong and does not merge. Plus the R1 seed (§6.3/6.7):
a top-rung low-Doppler 16-frame burst whose `expected_burst_frames` must not stop at 15.

### 8.1 Adversarial design review verdict — 2026-08-29 (APPROVE-WITH-CHANGES)

Verdict from the adversarial DESIGN review (the discipline's Review step, `CLAUDE.md`),
recorded verbatim below. Its R1/R2/R3 changes have been applied to §§2.2/2.4/3.2/5/6/9; R1
and R2 are ratify-not-relitigate items for the owner. The verbatim verdict follows (heading
levels demoted one level to nest under §8):

---

#### Adversarial DESIGN review — frame v4 PRD (§8 gate record, append-ready)

**Reviewer verdict: APPROVE-WITH-CHANGES.** The design direction is sound and the wire-break is well-spent, but two changes are **required before 3.3a merges** — one is a real under-sizing bug (`burst_len` width), the other is a factual error in the migration invariant that, left as written, would mislead the next session about *why* the break is safe. Neither forces a redesign; both are one-line spec edits. Everything else (F1 completion bit, snr_q sentinel, header growth, capability negotiation) survives the attack and is approve-for-owner as written.

##### Required changes, ranked

**R1 (must-fix, correctness) — `burst_len` must be 5 bits, not 4.** The PRD §2.4/§9 "leaning: 4 bits; the ceiling covers the tie" is not adequate; it is a hole at the exact operating point WS2 cares about. Measured against the code: the deployed station sets **both** `max_burst_frames=16` **and** `adaptive_burst_cap=16` from `--max-burst` (default 16) (`station_v0_03.py:94-95`) — it overrides the `TurnConfig` default of 64, so the PRD's read of the cap is right in spirit but for the wrong reason. At the **top rung** (`frame_airtime_s ≈ 0.369 s`), `by_time = 15.0/0.369 = 40`, so the `_max_frames` adaptive path (`turn.py:600-606`) returns the full cap of **16** for any Doppler ≤ ~0.9 Hz — i.e. routinely, on the good-channel path that is the whole point of the top rung. A 4-bit `burst_len` maxes at 15, so a genuine 16-frame burst either announces 15 (receiver's `expected_burst_frames` stops one frame early → truncates the burst, the precise failure the announced count exists to prevent) or falls to `0=unannounced` and the WS2 §3.4(2) stop can't fire. 5 bits (cap 31) closes it, still fits the 9-byte header by spending one of the two reserved bits (73 bits → 9 bytes, as §9 itself notes), and gives headroom if `--max-burst` is ever raised. **This is settled by analysis, not owner judgment — the number contradicts the "leaning."**

**R2 (must-fix, doc correctness) — the §3.2 "safe-distinguish invariant" is stated backwards and must be corrected before it is ratified as the migration stance.** The PRD argues safety from *"a v3 frame read as 4 bits is ≥ 12, v4's is 4, so the number disambiguates."* That is true only for the **v4-parser-reading-a-v3-frame** direction, which is not the dangerous one. The dangerous direction is a **v3 parser reading a v4 frame**, and there the v3 parser reads only its **top 2 bits**: v4's version=4 = `0b0100` → top-2 = `0b01` = 1 ≠ 3 → v3 **drops cleanly**. So v4 is safe *by the value 4, not by the ≥12 argument the PRD gives*. The real latent hazard the PRD misses: a v3 parser reads top-2 = `0b11` = 3 (accepts its own layout) for **any** future version in {12,13,14,15}, then leans entirely on the CRC (~2⁻¹⁶ false-accept over the wrong byte span). The fix is a spec constraint, cheap and permanent: **reserve version numbers 12–15 forever** (never assign a future version whose top 2 bits are `0b11`), so no future version can ever be mis-accepted as v3-layout by a surviving v3 parser. Add that constraint and rewrite the invariant to state the correct direction. (Note: this hazard requires a v3 *parser* to still exist in the field; §3.3 says v3 emit is retired, but parsers may linger during migration — cheap to make it impossible rather than improbable.)

**R3 (should-fix, factual) — correct the header-size prose.** The body is internally inconsistent: §2.2 totals "73 → padded, 10 bytes" in one row and "9 bytes (72 bits)" in the narrative below it; §8-A, §5.1 and the build plan all say 9 bytes/72 bits. The 72-bit/9-byte figure is the intended one and the arithmetic checks (64 + version+2 + burst_len+4 + flags+1 = 71, +1 reserved = 72). Delete the stray "73 → padded / 10 bytes" cell. With R1 (burst_len→5), the count is 72 bits exactly with zero spare reserved bits — update the "two spare bits held reserved" line accordingly.

##### Attack-list adjudications (with evidence)

1. **F1 completion bit — CLOSES F1, does not move it. No total-length needed.** Traced against the real DONE paths: in the retry-exhaustion case both A and B reach DONE via `_on_timeout` (`turn.py:800-802`), and **neither ever builds a final frame**, so `stream_complete` is never set → B correctly reads incomplete. The "completing-frame-lost" case you worried about resolves cleanly too: if A's final frame is lost, B never decoded it, so B is genuinely missing that chunk and *correctly* reports incomplete — no false-truncation. The only residue is a two-generals **false-negative at the sender** (B has everything, B's ACK is lost, A retries to exhaustion and reports incomplete) — harmless relative to the silent-truncation F1 fixes, and no wire field can eliminate it. **§8-C's "total-length rejected as primary, optional as cross-check" is correct.** The clean-close verdict is also well-anchored: the initiator only sends DISCONNECT when `_all_sent()` (`turn.py:979`), which is exactly where the final DATA frame carries `stream_complete=1`.

2. **`burst_len` width — real bug. See R1.** Not a hand-wave; measured to bite at the top rung on the good path.

3. **v3/v4 disambiguation — constructible and safe for v4, but the PRD's *justification* is wrong. See R2.** The version-first parse *is* buildable (`from_bits` can read the top bits before committing to a layout, since the field only grows downward). v4=4 is safe against a v3 parser by clean drop. The CRC is an adequate *backstop* but should not be the *primary* guarantee for future versions — hence the reserve-12–15 constraint.

4. **snr_q sentinel 0x80 — safe, with a caveat worth one sentence.** `0x80` = −64.0 dB and it **is reachable** by `quantize_snr` (the clip floor at −128 maps every SNR ≤ −64 dB to `0x80`). Reserving it therefore shadows all reports ≤ −64 dB — but the deepest decodable HF point is ≈ −20 dB@4k, so no operating point is lost. This is *unlike* `doppler_q`'s 255, which is genuinely out of the 0–12.7 Hz range; `snr_q`'s sentinel sits at a *reachable-but-meaningless* codepoint. The PRD (§2.3) states this correctly ("reachable but meaningless"). Approve.

5. **Header growth — "zero added airtime" is TRUE at all deployed operating points, not just most.** Verified: the frame is zero-padded to `k`, so +8 header bits displace payload capacity, not airtime. At k=972 max payload 111→110 B; at k=1458 172→171 B — exactly −1 byte/frame, never crossing a block boundary (a byte can't push a frame that's already padded into a new block). The pessimistic 0.55–0.82% is the payload-full reading; the realistic cost is 1 byte off max chunk. Approve; the number is honest and correctly qualified.

6. **Capability negotiation — sound; one open hole to name.** Doppler-operand **negotiated-min (§3.1) is the safe choice** and settled by analysis: min-Doppler locks *more* good-channel rungs, so it cannot over-unlock a rung on the slower end's path — initiator-wins could. The v0.05-refuses-gracefully path is well-founded on the capability *intersection*. **The one unaddressed hole: pinning version after CONNECT (§9 open Q5) plus a `session_id` that a reconnect reuses.** `on_burst` already wipes receive state on a fresh CONNECT (`turn.py:898-908`), but the PRD should state that a pinned version is re-derived from each new CONNECT (a same-`session_id` reconnect = peer restarted), so a mid-session version change is impossible by construction rather than by omission.

##### §9 open-question adjudications

- **Callsign 12 bytes + warn on truncation** — approve as leaning. Genuine owner judgment (compliance risk tolerance), but low-stakes; `/MM` and special-event calls are rare on the JA/HF campaign paths. Settled enough to defer.
- **`burst_len` 4 vs 5 bits** — **not owner judgment; settled by measurement → 5 bits (R1).**
- **doppler_operand min vs initiator-wins** — **settled by analysis → min** (see attack 6).
- **Optional total-length cross-check** — approve leaning: reserve the capability bit, defer the field. F1 is closed by the completion bit alone (attack 1); the total is a TUN-tunnel nicety.
- **Version-aware parse cost / pin-after-CONNECT** — approve leaning: implement the simple dual-check first, pin-after-CONNECT as a noted refinement. In scope for a later stage, not 3.3a. Tie the pin to R2's "re-derive version from each CONNECT" so it's a correctness property, not just an optimization.

##### Factual errors found in the PRD (cited)

- **§3.2 safe-distinguish invariant** — argues from the wrong parse direction; the v3-parser-reads-v4 case (the field-dangerous one) is never analyzed. v4=4 is safe by clean-drop (top-2 = `0b01`≠3), not by the "≥12" argument. **(R2)**
- **§2.2 header total** — "73 → padded, 10 bytes" row contradicts the 72-bit/9-byte figure used everywhere else. **(R3)**
- **§2.4** — "matches the shipped `max_burst_frames = 16` default's practical range (the adaptive cap lands at 8–16)": the adaptive cap lands at **16** at the top rung for Doppler ≤ ~0.9 Hz (`_max_frames`, top-rung `frame_airtime_s`=0.369 → `by_time`=40), so 15 is *inside* the reachable range, not above it. **(R1)**
- Minor: §5.1's rows label rung 1 "~1458" and rung 0 "1458" as identical; both share k=1458 — fine, but the "v3 frame bits" column conflates `k` with frame bits (the frame is *padded to* k, not *equal to* header+payload+CRC). Cosmetic; the airtime conclusion is unaffected.

##### What the owner must decide (3 settled-by-analysis, 2 genuine judgment)

- **[SETTLED — ratify] `burst_len` = 5 bits.** Analysis, not preference: a 16-frame burst is reachable on the top rung's good path and 4 bits truncates it. Costs one reserved bit; header stays 9 bytes. *Owner action: bless the size, not re-open it.*
- **[SETTLED — ratify] Reserve version numbers 12–15 forever + fix the §3.2 invariant.** Makes the wire break's migration safety a *guarantee* (no future version mis-accepted by a v3 parser) instead of a ~2⁻¹⁶ CRC gamble. Irreversible-decision hygiene — this is exactly the kind of thing a wire break should nail down.
- **[SETTLED — ratify] Doppler-operand = negotiated-min.** Min cannot over-unlock a rung on the slower path; initiator-wins can. Approve §3.1.
- **[JUDGMENT] Callsign 12 B + truncate-with-warning vs 14 B.** A compliance-tolerance call on rare long calls; low-stakes, defensible either way.
- **[JUDGMENT] Build the optional total-length cross-check now, or reserve the bit and defer.** F1 is closed without it; the only driver is the future TUN tunnel. A scope/timing call, not a correctness one.

**The measurement that would prove the design wrong (per CLAUDE.md, for §8's verdict line):** the v4 fuzz leg (§5.3/§6.7) at 2000 seeds/scenario — if the v4 encoding admits any *new* silent-loss class, or if a `stream_complete=1` frame fails to flip F1's two `xfail(strict)` pins to a *reported* incomplete on seeds 43/71, the design is wrong and does not merge. Add one seed to that leg specifically for R1: a top-rung, low-Doppler transfer that drives a **16-frame** burst and asserts the receiver's `expected_burst_frames` does not stop at 15 — that is the test that would have caught the 4-bit hole.

---

**Reviewer summary:** The PRD is close and the direction is right — approve **with two required spec edits before code**: (1) widen `burst_len` 4→5 bits (a real truncation bug on the top-rung good path, proven by measurement against `_max_frames` + the station's `adaptive_burst_cap=16`), and (2) fix the §3.2 migration invariant (stated backwards) and reserve version numbers 12–15 forever to make cross-version safety a guarantee, not a CRC gamble. The F1 completion bit, snr_q sentinel, "zero-airtime" header growth, and negotiated-min Doppler operand all survive attack as written. Two §9 questions are genuine owner judgment (callsign length, total-length timing); the other three are settled by analysis and should be ratified, not re-litigated.

---

**Disposition of the verdict (applied by the PRD owner-agent, 2026-08-29):** R1, R2, R3 all
applied. `burst_len` → 5 bits (§2.2/§2.4, header now 72 bits zero-spare); §3.2 invariant
rewritten to the correct parse direction + versions 12–15 reserved forever (§3.2, §5.2, §8-D);
§2.2 "73→padded/10 bytes" cell deleted. §9 adjudications folded in (below). Attack-6's
version-pin-per-CONNECT correctness note added to §3.1. The R1 regression test added to the
acceptance plan (§6 item 3, §6.7).

---

## 9. Open questions for the reviewer

Post-review status: R1/R2/R3 applied (§8.1). Two questions remain genuine **owner judgment**;
three are **settled by analysis** and marked as such — ratify, do not re-litigate.

- **[OWNER JUDGMENT] Callsign field size — 12 bytes enough?** Covers JA + international + a
  two-char suffix (§2.7). Edge case: a `/MM` maritime-mobile or a special-event long call could
  exceed it; the length prefix caps at 12 and truncates longer, a compliance risk for the rare
  long call. Widen to 14, or accept truncation with a warning? (Leaning: 12 + warning; longer
  calls are vanishingly rare on the JA/HF paths the campaign targets. Review: low-stakes,
  defensible either way — genuine owner call.)
- **[SETTLED → 5 bits (R1)] `burst_len` width.** Not owner judgment: a 16-frame burst is
  reachable on the top rung's good path (Doppler ≤ ~0.9 Hz, `by_time = 40`,
  `adaptive_burst_cap = 16`), so 4 bits (max 15) truncates it. **5 bits (max 31)** closes the
  hole, header stays 72 bits / 9 bytes with zero spare. Owner action: bless the size.
- **[SETTLED → negotiated-min] `doppler_operand`.** §3.1 has the responder take the min of the
  two advertised operands. Settled by analysis, not preference: min-Doppler locks *more*
  good-channel rungs, so it cannot over-unlock a rung on the slower end's path — initiator-wins
  could. Approve §3.1.
- **[OWNER JUDGMENT] Optional total-length cross-check (§2.5) — build it in v4 or defer?** The
  `stream_complete` bit alone closes F1 (review attack 1). The optional advertised total is a
  stronger cross-check when known (the TUN tunnel case) but adds a payload field and a
  capability. (Leaning: reserve the capability bit now, defer the field to when the tunnel
  needs it. Review: scope/timing call, not correctness — genuine owner call.)
- **[SETTLED → pin-after-CONNECT, dual-check first] Version-aware parse cost.** Checking a
  frame under two layouts on every in-session decode doubles the mismatch-path CRC work; a
  session is single-version after CONNECT, so the parser pins the negotiated version and only
  dual-checks during establishment. Per review attack 6, the pin is **re-derived from each new
  CONNECT** (a same-`session_id` reconnect = peer restarted), making a mid-session version
  change impossible by construction — a correctness property, not just an optimization.
  Implement the simple dual-check first; pin-after-CONNECT is a later-stage refinement (not
  3.3a).
