"""ARQ frame format — the bits the PHY actually carries.

A frame is a fixed header + optional payload + CRC, packed into the PHY's
information-bit block (the LDPC dimension ``k``) and zero-padded to fill it. The
receiver unpacks the header, checks the CRC, and — only if it passes — trusts the
frame; a failed CRC is a lost frame the ARQ layer retransmits.

Header (all big-endian bit fields, MSB-first — **version 10**, frame v9: `docs/reference/prd_wire_v9_2026-11-26.md`
§6, B0 frozen 2026-11-26; the rung-independent data unit, `docs/reference/prd_data_unit_2026-10-11.md` §6). Every type
shares one 56-bit prefix, so the decoder's a-priori claims (`arq.known_frame`) sit at fixed positions whatever the
type:

    version   (4)   format version. The field lives at the TOP of the header and only ever *grows downward*
                    into the bits below it, never moves — that is what makes a version-first parse possible
                    (docs/reference/prd_frame_v4.md §3.2). Versions 12..15 are RESERVED FOREVER (top-2 bits
                    0b11 alias a v3 parser's own version; see _RESERVED_VERSIONS).
    type      (3)   FrameType
    rate_idx  (4)   operating-point index the sender is USING (so the peer can decode); the ladder is frozen at 16
    snr_q     (7)   the sender's measured SNR@4k of the *reverse* path, signed half-dB within ±31.5 dB: information,
                    not a command (rate control, `prd_rate_control_2026-11-25.md` §2 item 6) — see quantize_snr; the
                    wire code 0x40 is SNR_UNKNOWN = "no measurement".
    cmd_rung  (4)   the rung the sender, as the receiver of the reverse direction, commands its peer to key
    cmd_count (3)   the frames it commands, a geometric code (`COUNT_CODES`: 1, 2, 3, 4, 6, 8, 16, 31)
    cmd_tier  (2)   the control tier it commands (H-ctl's rule on its own measurement, `arq.link.control_tier`): 0
                    coherent, 1 the short frame, 2 rung 5, 3 rung 6. One decider per direction (owner 2026-11-27,
                    `docs/bench_results/v9_r3_step1_2026-11-26.md`): the receiver decides the rung, the count and the
                    tier its peer keys; v9's first layout left the tier to the sender, read off this report.
    session_id(8)   identifies this connection, so a second pair within earshot cannot have its control
                    frames accepted by the wrong station (ARDOP's session id; docs/reference/prior_art_arq.md).
    flags     (5)   stream-complete, more-queued, end-of-turn, stream-compressed, more-fragments (MSB first):
                    more-fragments = the payload continues in the next DATA; compressed = the reassembled
                    message is compressed (arq.compression); end-of-turn = the last frame of this burst, the
                    explicit handoff; more-queued = the sender has more after this turn; stream-complete = set
                    ONLY on the final DATA frame of the message, so a truncated prefix is never silent (F1).
    burst_len (6)   frames in THIS burst (1..63; 0 = unannounced), robust to a CRC-failed first or end frame.
    length   (10)   payload length in bytes (0..1023)

then, on DATA, ``seq`` (16): the first payload byte's position in the message stream, mod 2^16 (RLC AM's segment
offset); on every other type ``seq`` (8): the selective-ack bitmap in strides of one DATA frame (PROTOCOL.md §8.4),
or the integrity DISCONNECT's reason. Last, ``ack_seq`` (16): the receiver's byte frontier, mod 2^16 (TCP's
cumulative ack). DATA headers are 88 bits, the others 80; then ``length`` payload bytes; then CRC-16 over
header+payload, packed MSB-first into the ``k``-bit block and zero-padded. A 96-bit lean control block holds no
payload. Naming data by its byte position, not its index in one rung's cut, is what lets a re-cut happen with data
in flight (every windowed incumbent does the same; prior_art_arq.md, 2026-11-09).

Version 10 is a WIRE BREAK: a CRC-valid frame of v8's (nibbles 8 and 9), v7's, or the 72-bit chunk-index header of v4
and v5 is reported as an un-upgraded peer, not parsed. The command fields are the link's: `AdaptiveLink.transmit`
stamps on a copy of every frame it keys, as it stamps ``rate_idx``, the command its report maps to (`main`'s selector,
rate control revision 3 step 1); a full frame reporting no measurement commands nothing (`TurnSession.ingest`). A parser reads the version FIRST and returns an attributable :class:`VersionMismatch` on a foreign
version, never a silent ``None`` (prd_frame_v4.md §3.2).

**The compact deep DATA frame** (W-v5 item 3, owner GO 2026-10-17; `prd_wire_v5_2026-10-13.md`).
On the robust crawl rungs (16-18) a DATA frame rides a 96-bit block, where the v4 header and CRC
leave 1 payload byte. The compact layout keeps only what a single-frame robust DATA burst needs:

    version   (4)   COMPACT_VERSION (11): its own version nibble, so the version-first parse
                    dispatches on it and a v4 parser reports it as an attributable future version
    type      (3)   always DATA (2); a compact parse of any other type is rejected
    seq      (16)   the first payload byte's stream position, mod 2^16 (v5: an 8-bit chunk index)
    flags     (4)   more-fragments, compressed, end-of-turn, stream-complete (more-queued dropped)
    length    (3)   payload bytes, 0..5; 6 and 7 are reserved and rejected
    command   (8)   cmd_rung (4), cmd_tier (2) and a 2-bit count (`COMPACT_COUNTS`: 1, 2, 4, 31, a command rounded
                    up to them): the whole command, as on the full frame. The report is not carried; the data
                    receiver keys its KEEPALIVEs on the rung and its control on the tier (one decider per direction,
                    `docs/bench_results/v9_r3_step1_2026-11-26.md`).

30 header bits and the command byte, then ``length`` payload bytes, then a CRC-16 whose initial value is seeded by the
session id (Mercury's session CRC seed, `arq_modem_crc_seed`): a foreign session's frame passes
only at 2^-16, so the 8-bit session field is not needed on the wire. The bits after the CRC must
be zero, and at least 10 of them always are: a 7-byte payload left only 2, and the parser's
structural pass rate on noise then ran 2.1x v4's (the falsifier's false-accept leg, 2026-10-17), so
the payload stopped at 6 bytes. **Re-scoped 2026-10-19 (owner, from options): 5 payload bytes and the
report.** The 6-byte layout dropped ``snr_q`` and missed its `fade+6-to--13` bar (0.968x): a responder
read its last report off an older v4 frame and keyed lean control on the wrong geometry. Dropped
fields: ``ack_seq``, ``doppler_q`` (acknowledgements ride the peer's control frames), ``rate_idx`` (the
receiver knows the rung it decoded on), ``burst_len`` (always 1 on a robust rung), ``more_queued``. A
parsed compact frame is marked ``compact=True`` so the session never reads those absent fields as
values. 30 + 8 + 40 + 16 = 94 bits: 5 payload bytes in the 96-bit block against v4's 1. The DATA frame on the
96-bit block since W-v5 B4 (2026-10-22); its offset widened from v5's 8 bits in version 7.

This layer is pure bit-twiddling — no PHY or numpy-DSP dependency beyond ndarray
packing — so it is fast and exhaustively testable on its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum

import numpy as np

__all__ = ["FrameType", "Frame", "VersionMismatch", "quantize_snr", "dequantize_snr", "HEADER_BITS",
           "quantize_doppler", "dequantize_doppler", "COUNT_CODES", "count_code", "count_from_code", "COMPACT_COUNTS", "compact_count_code", "DOPPLER_UNKNOWN", "SNR_UNKNOWN", "FRAME_VERSION", "COMPACT_VERSION", "COMPACT_K", "COMPACT_HEADER_BITS", "COMPACT_REPORT_BITS",
           "COMPACT_MAX_PAYLOAD", "COMPACT_WINDOW", "max_data_payload_bytes", "session_crc_init", "MIN_HEADER_BITS",
           "ConnectAddress", "FixedAddress", "SHORT_CONNECT_CALLSIGN_MAX", "CALLSIGN_MAX_LEN", "callsign_crc16", "pack_callsign",
           "unpack_callsign"]

#: Every type shares one 56-bit prefix (version .. length) so the decoder's a-priori claims (`arq.known_frame`) sit
#: at fixed positions; DATA then carries offset 16 + ack 16, every other type SACK 8 + ack 16.
_PREFIX_BITS = 56
_DATA_HEADER_BITS = 88
_CONTROL_HEADER_BITS = 80

#: The DATA header (the largest): payload capacity is counted against it.
HEADER_BITS = _DATA_HEADER_BITS
#: The smallest header any frame type carries (a control frame's).
MIN_HEADER_BITS = _CONTROL_HEADER_BITS
_CRC_BITS = 16
_VERSION = 10
#: v8's nibbles (full, compact): the same lengths and CRCs as ours, so a CRC-valid one is a v8 peer, reported.
_V8_VERSION = 8
_V8_COMPACT_VERSION = 9
#: v7's full-layout nibble: v8's layout (only the ladder table changed), so a CRC-valid one is a v7 peer, reported.
_V7_VERSION = 7
# v4's and v5's header: the 9-byte chunk-index layout (72 bits) under versions 4 and 5. Kept only so a version-8 parser can
# tell a CRC-valid frame from an un-upgraded peer from noise, and report it; never emitted.
_LEGACY_HEADER_BYTES = 72 // 8
_V4_VERSION = 4
_V5_VERSION = 5
#: The frame version this build emits and parses (public; the station logs it beside a peer's).
FRAME_VERSION = _VERSION

# v3's header, kept only so a v4 parser can DISTINGUISH a v3 frame and report it (§3.2 step 2)
# — never to emit. A lingering v3 parser reads only the top 2 bits of the widened field.
_V3_VERSION = 3
_V3_HEADER_BYTES = 8

# Versions 12..15 are RESERVED FOREVER (docs/reference/prd_frame_v4.md §3.2 R2). Their top 2
# bits are 0b11 = 3, which a surviving v3 parser reads as its OWN version and would accept as
# v3-layout, leaning entirely on the ~2⁻¹⁶ CRC to reject. Never assigning them makes
# cross-version safety a guarantee, not a CRC gamble. Assignable: 4..11 (4/5 the legacy layout,
# 6 v5's compact frame, 7 version 7's, 8/9 version 8's, 10/11 version 9's (the last free two, so a later wire change
# negotiates a revision byte in the CONNECT, `prd_wire_v9_2026-11-26.md` §6); version 7's compact frame took 8, which
# v8's full layout reuses: the compact CRC is session-seeded and the full one is not, so each passes the other at
# 2^-16). The emitter refuses them and from_bits treats them as unparseable.
_RESERVED_VERSIONS = frozenset({12, 13, 14, 15})

# The compact deep DATA frame (module docstring; W-v5 item 3). v5's took nibble 6; version 7's, with a 16-bit offset, 8;
# version 8's, the same layout, 9 (`prd_v8_flip_2026-11-11.md`); frame v9's, the report byte a command byte, 11.
COMPACT_VERSION = 11
COMPACT_K = 96                  # the robust crawl rungs' block (16, 17, 18)
#: version .. length; the command byte follows (38 + 40 + 16 = 94 bits).
COMPACT_HEADER_BITS = 30
_COMPACT_SEQ_BITS = 16
COMPACT_REPORT_BITS = 8          # the command byte: cmd_rung, cmd_tier, the 2-bit count (frame v9; v8 put its report here)
#: 5: the command byte takes the sixth, and lengths 6 and 7 are reserved (module docstring)
COMPACT_MAX_PAYLOAD = 5
#: The compact frame's acceptability window, bytes either side of the receiver's frontier (RFC 793 §3.3's segment
#: test; RFC 5961 §3 sizes it against blind random segments). Its 16-bit offset fills 94 of the 96 bits and leaves 2
#: zero tail bits, so a uniform block passes the layout 2^-12 of the time against v5's 2^-20 (the 2026-10-17 bar:
#: 2.40x v4, over its 2x). The receiver already knows where the next offset falls, and testing it there restores the
#: check without a byte of payload: 0.52x (`prd_data_unit_2026-10-11.md` §6.8). The window filters and never resolves:
#: a frame outside it is dropped and resent, never placed elsewhere. The sender keeps every compact frame's end within
#: this of its oldest unacknowledged byte (`arq.turn.TurnSession._build_burst`), which the frontier is at or past.
COMPACT_WINDOW = 1024

# snr_q sentinel (v4, docs/reference/prd_frame_v4.md §2.3): the byte 0x80 = −64.0 dB is a
# reachable-but-meaningless codepoint (the deepest decodable HF point is ≈ −20 dB@4k, so no
# operating point runs at −64), reserved as "no SNR measurement". Reserving it loses exactly one deep codepoint no operating point uses. quantize_snr(None)
# → 0x80; dequantize_snr(0x80) → None; the peer reads None as "keep the current rung" (the
# conservative branch), instead of a fabricated −0 dB report that crashes the peer's rate.
SNR_UNKNOWN = 0x80
#: The report's 7-bit wire code for "no measurement" (frame v9: ``snr_q`` gave a bit to ``cmd_tier``). In memory
#: ``snr_q`` stays the byte above; only the wire narrows, and :func:`quantize_snr` keeps every reading within it.
_SNR_WIRE_UNKNOWN = 0x40
#: The deepest and highest report the 7-bit field carries, in half-dB (±31.5 dB@4k). The ladder spans −31 (the coarse
#: deep reading) to +23.7 (rung 15's floor), and the rigs' receive chains cap a link near +22 (2026-10-18), so the clamp
#: changes no decision (`arq/tests/test_frame.py`); past it the report saturates, as information.
_SNR_Q_MAX = 63

#: The CONNECT capabilities payload's declared Doppler byte (`TurnSession`, ``payload[2]`` since frame v9): 0.05 Hz steps, 255 =
#: unknown. Frame v9 removed the header's ``doppler_q`` (the receiver applies the gate it fed); the declaration stays a
#: CONNECT field until connection setup (BACKLOG 4b) owns it.
DOPPLER_UNKNOWN = 255
_DOPPLER_STEP_HZ = 0.05


#: The frame count a command names, by its 3-bit wire code (B0, frozen 2026-11-26). A cap: the sender keys the smaller
#: of the commanded count and its own full turn on the rung (`TurnSession._max_frames`).
COUNT_CODES = (1, 2, 3, 4, 6, 8, 16, 31)


def count_code(n: int) -> int:
    """The wire code of the smallest count in :data:`COUNT_CODES` at or above ``n`` (31 past the top): a command that
    caps a burst of ``n`` frames without cutting it. Rounded up because the sender's own full turn binds
    (`docs/bench_results/v9_r3_step1_2026-11-26.md`, build notes: floored, rung 2's 27-frame turn became 16)."""
    n = max(1, int(n))
    return next((i for i, c in enumerate(COUNT_CODES) if c >= n), len(COUNT_CODES) - 1)


def count_from_code(code: int) -> int:
    """Frames a wire count code commands."""
    return COUNT_CODES[int(code) & 0x7]


#: The compact frame's 2-bit count (one decider per direction, `docs/bench_results/v9_r3_step1_2026-11-26.md`): a
#: subset of :data:`COUNT_CODES`, the one frame, the full turn and two between. A command rounds up to them, as the full
#: code does, so the sender's own turn binds.
COMPACT_COUNTS = (1, 2, 4, 31)


def compact_count_code(code: int) -> int:
    """The 2-bit compact code of a full count code: the smallest of :data:`COMPACT_COUNTS` at or above its count."""
    n = count_from_code(code)
    return next((i for i, c in enumerate(COMPACT_COUNTS) if c >= n), len(COMPACT_COUNTS) - 1)


def compact_count_full_code(code: int) -> int:
    """The full count code a 2-bit compact code names (each of :data:`COMPACT_COUNTS` is a value of :data:`COUNT_CODES`)."""
    return COUNT_CODES.index(COMPACT_COUNTS[int(code) & 0x3])


def quantize_doppler(doppler_hz: float | None) -> int:
    """Quantize a Doppler 2σ spread (Hz) to a byte in 0.05 Hz steps (0..12.7 Hz); ``None`` -> :data:`DOPPLER_UNKNOWN`."""
    if doppler_hz is None:
        return DOPPLER_UNKNOWN
    q = int(round(max(0.0, doppler_hz) / _DOPPLER_STEP_HZ))
    return int(np.clip(q, 0, DOPPLER_UNKNOWN - 1))


def dequantize_doppler(byte: int) -> float | None:
    """Inverse of :func:`quantize_doppler`; :data:`DOPPLER_UNKNOWN` -> ``None``."""
    if byte >= DOPPLER_UNKNOWN:
        return None
    return byte * _DOPPLER_STEP_HZ


class VersionMismatch:
    """A parse result for a frame whose version this build does not implement.

    ``from_bits`` returns this (not ``None``) when it reads a frame naming a version this build
    does not implement AND that version is attributable: a CRC-checking v3 frame, or an
    assigned foreign version (nibble 4..9). Everything else — nibbles 0..3, which nothing
    that ever flew can carry, and a ``0b11xx`` nibble whose v3-layout CRC fails — is
    unattributable and comes back as ``None``, the ordinary "corrupted frame" verdict
    (docs/reference/prd_frame_v4.md §3.2).

    **What a single one of these does NOT establish.** A ``crc_ok is None`` result carries no
    integrity check at all: the layout of an unknown future version is unknown by definition,
    so nothing separates "a v10 peer is on frequency" from "this 972-bit block was noise". A
    random block lands in the unchecked nibble 6 once in 16 (4, 5, 7, 8 and 9 are CRC-checked, 9 given the session's
    seed and ``None`` without one; 10 and 11 ours). So one reception is a REPORT,
    not a corroboration, and any station log or refusal built on it needs corroboration across
    receptions — N consecutive results naming the same ``seen``. **That corroboration is not
    built here**, and no station wires this class today; an earlier version of this docstring
    claimed the station "logs 'peer speaks v{seen}...' once per session attempt and refuses
    with a nonzero verdict", which was never true of any code in the repo. Struck.

    ``seen`` is the version read off the wire (the whole point of widening the field: it
    *carries the number*, so even an unknown future version is nameable). ``ours`` is this
    build's version. ``crc_ok`` records whether the frame CRC-checked under the *seen*
    version's layout when that layout is known (v3): True means a genuine, decodable v3 peer —
    the one corroborated case (as is a CRC-valid v4 or v5 frame). None means the CRC could not be
    checked (v5's compact frame), and the result is uncorroborated by construction.
    """

    __slots__ = ("seen", "ours", "crc_ok")

    def __init__(self, seen: int, ours: int = _VERSION, crc_ok: bool | None = None) -> None:
        self.seen = seen
        self.ours = ours
        self.crc_ok = crc_ok

    def __repr__(self) -> str:
        return f"VersionMismatch(seen={self.seen}, ours={self.ours}, crc_ok={self.crc_ok})"

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, VersionMismatch) and self.seen == other.seen
                and self.ours == other.ours and self.crc_ok == other.crc_ok)

    def __hash__(self) -> int:
        return hash((self.seen, self.ours, self.crc_ok))


class FrameType(IntEnum):
    CONNECT = 0      # request a link (payload: capabilities/callsign, optional)
    CONNECT_ACK = 1  # accept a link
    DATA = 2         # user data
    ACK = 3          # positive ack of ack_seq
    # Reserved codepoint, never sent: selective repeat rides the SACK bitmap. Its only sender (the stop-and-wait
    # ArqSession) was deleted 2026-12-07; the codepoint stays defined, as BREAK's does, so parsing stays total
    # and the frozen v9 vectors stand.
    NAK = 4
    DISCONNECT = 5   # tear down
    # ARDOP's IDLE: "my send queue is empty". It does NOT itself hand the turn over —
    # the listener claims the turn by sending data (docs/reference/prior_art_arq.md).
    KEEPALIVE = 6    # idle probe / IDLE (also carries an SNR + Doppler report)
    # PARKED: reserved codepoint, never sent (register row `break_frame`). ARDOP's BREAK
    # lets a listener interrupt to claim the turn; this protocol does not, and the reason is
    # recorded with evidence in `prd_turn_protocol.md` §5a: an early version answered every
    # timeout with BREAK and live-locked, because a station with an empty queue kept demanding
    # a channel it did not want while the peer, which yields to BREAK by going quiet, sat
    # silent. Two stations waiting for each other, neither deadlocked. The codepoint and the
    # receive branch (`arq/turn.py` `_on_frames`) stay so a future peer that DOES send one is
    # answered leniently rather than ignored; nothing here constructs one.
    BREAK = 7


def quantize_snr(snr_db: float | None) -> int:
    """Quantize an SNR@4k (dB) to a signed byte in half-dB steps, clamped to ±31.5 dB (the 7-bit wire field, frame v9).

    ``None`` (no measurement — e.g. after an empty/undecoded listen window) maps to
    :data:`SNR_UNKNOWN` (0x80), which the peer reads back as "unknown" and so keeps its
    current rung (conservative) instead of crashing its rate on a fabricated 0.0 report
    (docs/reference/prd_frame_v4.md §2.3, review T4 / WS1 1.3).
    """
    if snr_db is None:
        return SNR_UNKNOWN
    q = int(round(snr_db * 2.0))
    # Clamped inside the 7-bit field, so a real reading never reaches the sentinel either.
    return int(np.clip(q, -_SNR_Q_MAX, _SNR_Q_MAX)) & 0xFF


def _snr_to_wire(snr_q: int) -> int:
    """The 7-bit wire code of an in-memory ``snr_q`` byte; anything :func:`quantize_snr` cannot give raises."""
    if (snr_q & 0xFF) == SNR_UNKNOWN:
        return _SNR_WIRE_UNKNOWN
    v = snr_q - 256 if snr_q >= 128 else snr_q
    if not (-_SNR_Q_MAX <= v <= _SNR_Q_MAX) or not 0 <= snr_q <= 0xFF:
        raise ValueError(f"snr_q {snr_q:#x} is outside the 7-bit wire field (±{_SNR_Q_MAX / 2} dB)")
    return v & 0x7F


def _snr_from_wire(code: int) -> int:
    """The in-memory ``snr_q`` byte of a 7-bit wire code; 0x40 is :data:`SNR_UNKNOWN`."""
    code &= 0x7F
    if code == _SNR_WIRE_UNKNOWN:
        return SNR_UNKNOWN
    return (code - 128 if code >= 64 else code) & 0xFF


def dequantize_snr(byte: int) -> float | None:
    """Inverse of :func:`quantize_snr`; :data:`SNR_UNKNOWN` (0x80) -> ``None``."""
    if (byte & 0xFF) == SNR_UNKNOWN:
        return None
    v = byte - 256 if byte >= 128 else byte  # sign-extend the byte
    return v / 2.0


def session_crc_init(session_id: int) -> int:
    """The compact frame's CRC-16 initial value for ``session_id``: 0xFFFF with the id XORed into
    both bytes. A bijection on the 8-bit id, so two sessions never share a seed, and session 0
    keeps the standard 0xFFFF."""
    sid = int(session_id) & 0xFF
    return 0xFFFF ^ (sid * 0x0101)


def max_data_payload_bytes(k: int, compact: bool = False) -> int:
    """Payload bytes one DATA frame carries in a ``k``-bit block: 5 in a compact 96-bit block,
    else :meth:`Frame.max_payload_bytes`. The one rule the chunker and the emitter share."""
    if compact and int(k) == COMPACT_K:
        return COMPACT_MAX_PAYLOAD
    return Frame.max_payload_bytes(k)


def _bits_to_int(bits) -> int:
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return v


def _int_to_bits(v: int, n: int) -> list[int]:
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def _crc16(data: bytes, init: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF) — standard, byte-wise. ``init`` seeds it
    (the compact frame's session seed, :func:`session_crc_init`); the default is the standard."""
    crc = int(init) & 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc


# ---- callsigns on the wire (W-v5 item 4; here since the short CONNECT, 4b) ------------------------------------------ #
#: Callsign field width (frame v4 PRD §2.7): 12 characters of the wire alphabet; `arq.turn` sanitizes to it.
CALLSIGN_MAX_LEN = 12
#: The base-38 alphabet: 0 terminates, `A-Z 0-9 /` are 1..37. 38**12 < 2**63, so 12 characters fit 8 bytes.
_PACK_DIGITS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/"


def callsign_crc16(callsign: str) -> int:
    """The 16-bit address of a callsign (Mercury's target field); 0 is reserved for "no target"."""
    if not callsign:
        return 0
    c = _crc16(callsign.strip().upper().encode("ascii", "ignore"))
    return c or 1


def pack_callsign(callsign: str) -> bytes:
    """``callsign`` (already on the wire alphabet, <= 12 characters) as 8 bytes, base 38."""
    v = 0
    for ch in reversed(callsign[:CALLSIGN_MAX_LEN]):
        v = v * 38 + _PACK_DIGITS.index(ch) + 1
    return v.to_bytes(8, "big")


def unpack_callsign(b: bytes) -> str:
    """Inverse of :func:`pack_callsign`; stops at the first 0 digit or an out-of-range value."""
    v = int.from_bytes(bytes(b)[:8], "big")
    out = []
    while v and len(out) < CALLSIGN_MAX_LEN:
        v, d = divmod(v, 38)
        if d == 0:
            break
        out.append(_PACK_DIGITS[d - 1])
    return "".join(out)


# ---- the short robust CONNECT (4b, `docs/reference/prd_compact_connect_2026-11-29.md`) ------------------------------- #
#
# A CONNECT or CONNECT_ACK in rung 7's 96-bit block (4.16 s against the 232-bit block's 6.5 s), under the compact nibble
# and dispatched on its type, so the compact DATA layout is untouched. Baseline: Mercury's CALL (the target as a CRC-16
# address) and its CRC seed (`session_crc_init`'s source). Improvement: the target rides in the seed, not a field, which
# leaves room for the caller's whole callsign, so the form re-encodes the v9 payload losslessly
# (:meth:`Frame.short_connect_fits`) and nothing above the link changes. 80 bits and a CRC-16:
#
#   CONNECT      version (4) type (3) session_id (8) capabilities (8) wire revision (4) callsign (53, base 38, <= 10)
#                CRC seeded by the called station's callsign CRC (0 = anyone)
#   CONNECT_ACK  version (4) type (3) session_id (8) capabilities (8) wire revision (4) snr (7) command (9) zero (37)
#                CRC seeded by the caller's and the callee's CRCs: the caller named the callee, so it knows both, and
#                rebuilds the callee's callsign from the name it called
#
# A frame that does not fit (a callsign over 10 characters, a declared Doppler, a revision past 15, an ACK to an
# unaddressed call) rides the 232-bit block as before.
SHORT_CONNECT_CALLSIGN_MAX = 10
_SHORT_CALL_BITS = 53                        # 38**10 < 2**53 < 38**11
_SHORT_ACK_ZERO_BITS = 37
_SHORT_CONNECT_PAYLOAD = {0: 13, 1: 16}      # the v9 payload lengths it re-encodes (CONNECT, CONNECT_ACK)


@dataclass(frozen=True)
class ConnectAddress:
    """What a station needs to check a short CONNECT's CRC: its own callsign's CRC16, and the station it called (its
    CRC16 and packed callsign; 0 and empty before it names one)."""

    own_crc: int
    target_crc: int = 0
    target_packed: bytes = b"\x00" * 8

    @classmethod
    def of(cls, own: str, target: str = "") -> "ConnectAddress":
        return cls(callsign_crc16(own), callsign_crc16(target), pack_callsign(target) if target else b"\x00" * 8)


@dataclass(frozen=True)
class FixedAddress:
    """A picklable ``connect_address_fn`` returning one address: the station's forensics pickle a link with its
    window's address in place of the session closure (`station_v0_03._snapshot_link`), so an offline replay parses a
    short CONNECT as the station did."""

    address: ConnectAddress | None

    def __call__(self) -> ConnectAddress | None:
        return self.address


def _short_connect_seed(target_crc: int) -> int:
    return 0xFFFF ^ (int(target_crc) & 0xFFFF)


def _short_ack_seed(caller_crc: int, callee_crc: int) -> int:
    e = int(callee_crc) & 0xFFFF
    return 0xFFFF ^ (int(caller_crc) & 0xFFFF) ^ (((e << 8) | (e >> 8)) & 0xFFFF)


def _short_callsign_value(packed: bytes) -> int | None:
    """The base-38 value of a packed callsign if the short CONNECT can carry it: canonical (no 0 digit inside, the form
    :func:`pack_callsign` writes), 3 to :data:`SHORT_CONNECT_CALLSIGN_MAX` characters; else ``None``."""
    v = int.from_bytes(bytes(packed)[:8], "big")
    n, x = 0, v
    while x:
        x, d = divmod(x, 38)
        if d == 0:
            return None
        n += 1
    return v if 3 <= n <= SHORT_CONNECT_CALLSIGN_MAX else None


@dataclass
class Frame:
    """One ARQ frame."""

    type: FrameType
    seq: int = 0
    ack_seq: int = 0
    rate_idx: int = 0
    snr_q: int = 0                 # quantized reverse-path SNR (see quantize_snr), information
    cmd_rung: int = 0              # the rung commanded for the reverse direction (stamped by `AdaptiveLink.transmit`)
    cmd_count: int = 0             # its frame count, the wire code (`COUNT_CODES`; 0 = one frame)
    cmd_tier: int = 0              # the control tier commanded (`arq.link.control_tier`: 0 coherent .. 3 rung 6)
    session_id: int = 0            # connection identity (see the module docstring)
    more_fragments: bool = False
    compressed: bool = False       # the reassembled message stream is compressed
    end_of_turn: bool = False      # last frame of this burst — the explicit handoff
    more_queued: bool = False      # the sender has more data after this turn
    # v4 (F1): set only on the truly final frame of a message (last chunk + end_of_turn); the
    # receiver's delivery is complete iff it decoded a frame with this set. Defaults False so a
    # v3-equivalent (non-final) frame is unchanged. `docs/reference/prd_frame_v4.md` §2.5.
    stream_complete: bool = False
    # v4: frames in THIS burst (1..63 since v9; 0 = unannounced/legacy). Defaults 0 so a caller that
    # does not announce is v3-equivalent (the receiver falls back to end_of_turn). §2.4.
    burst_len: int = 0
    # Python-side only, never serialized: the session marks recovery-path traffic so the
    # link sends it at the anchor (prd_turn_protocol.md M7 review B). Not a wire field —
    # to_bits/from_bits ignore it, so the format is unchanged.
    robust: bool = False
    # Python-side only, never serialized: the detected-ACK code (`modem.detected_ack`) this frame
    # is to be keyed as instead of being coded, set by the session (`TurnSession._maybe_detect_ack`)
    # -- or, on a frame the session RECONSTRUCTED from a detected code, the code it came from, so
    # `_consume_ack` suppresses rather than retires. Not a wire field. PRD ack/IR 2026-09-29.
    detected_ack: int | None = None
    # Python-side only, never serialized: this frame was PARSED from the compact deep DATA layout
    # (module docstring), so its ack_seq / snr_q / rate_idx / burst_len are absent
    # from the wire, not values. The session reads acknowledgements and reports from other frames.
    compact: bool = False
    # Python-side only, never serialized: this CONNECT / CONNECT_ACK was PARSED from the short robust form (4b, above).
    # Every field the session reads is a value (the form is lossless), so it is not ``compact``; the link stamps
    # ``rate_idx`` with the rung decoded on, which the form leaves off the wire.
    short_form: bool = field(default=False, compare=False)
    payload: bytes = b""
    # Python-side only, never serialized: the Doppler the session measured when it stamped ``snr_q`` (v8's
    # ``doppler_q``, which v9 took off the wire). `AdaptiveLink.transmit` commands with it, so the command a frame
    # carries is the rung the report and its Doppler map to; a detected ACK holds its last full frame's. Not compared:
    # a parsed frame never has it.
    report_doppler_q: int = field(default=DOPPLER_UNKNOWN, compare=False)

    def _header_bytes(self) -> bytes:
        length = len(self.payload)
        if length > 1023:
            raise ValueError("payload too long (max 1023 bytes)")
        if _VERSION in _RESERVED_VERSIONS:  # defence-in-depth; _VERSION is 10, never reserved
            raise ValueError(f"version {_VERSION} is reserved and must never be emitted")
        # Every narrow field raises rather than masks. Masking them silently (`& 0x1F`) turned a caller bug into a
        # WRONG number on the wire: a rung past the field would fly as another and an over-wide burst would announce a
        # wrong count, which the receiver uses to size its window and to spot a re-cut (§2.4, todo 2.4).
        # `TurnSession._build_burst` normalises an over-wide burst to unannounced (0), so this asserts that invariant.
        self._check_command()
        if not 0 <= self.rate_idx <= 0xF:
            raise ValueError(
                f"rate_idx {self.rate_idx} does not fit the 4-bit wire field (0..15)")
        if not 0 <= self.burst_len <= 0x3F:
            raise ValueError(
                f"burst_len {self.burst_len} does not fit the 6-bit wire field (0..63)")
        data = self.type is FrameType.DATA
        n = _DATA_HEADER_BITS if data else _CONTROL_HEADER_BITS
        val = (_VERSION & 0xF) << (n - 4)
        val |= (int(self.type) & 0x7) << (n - 7)
        val |= self.rate_idx << (n - 11)
        val |= _snr_to_wire(self.snr_q) << (n - 18)
        val |= self._command_bits() << (n - 27)
        val |= (self.session_id & 0xFF) << (n - 35)
        val |= self._flag_bits() << (n - 40)
        val |= self.burst_len << (n - 46)
        val |= (length & 0x3FF) << (n - 56)
        # Wider values are masked: the session keeps absolute positions and puts their low bits on the wire.
        val |= ((self.seq & 0xFFFF) if data else (self.seq & 0xFF)) << 16
        val |= self.ack_seq & 0xFFFF
        return val.to_bytes(n // 8, "big")

    def _check_command(self) -> None:
        if not 0 <= self.cmd_rung <= 0xF:
            raise ValueError(f"cmd_rung {self.cmd_rung} does not fit the 4-bit wire field (0..15)")
        if not 0 <= self.cmd_count <= 0x7:
            raise ValueError(f"cmd_count {self.cmd_count} is a 3-bit code (0..7)")
        if not 0 <= self.cmd_tier <= 0x3:
            raise ValueError(f"cmd_tier {self.cmd_tier} is a 2-bit tier (0..3)")

    def _command_bits(self) -> int:
        """cmd_rung (4), cmd_count (3), cmd_tier (2): the full frame's command, 9 bits."""
        return (self.cmd_rung << 5) | (self.cmd_count << 2) | self.cmd_tier

    def _compact_byte(self) -> int:
        """The compact frame's byte: cmd_rung (4), cmd_tier (2), the 2-bit count. A count that is not one of
        :data:`COMPACT_COUNTS` raises: the link stamps a compact frame's count already rounded up
        (`AdaptiveLink.transmit`), so both ends record the command that flies."""
        c = compact_count_code(self.cmd_count)
        if compact_count_full_code(c) != self.cmd_count:
            raise ValueError(f"cmd_count code {self.cmd_count} ({count_from_code(self.cmd_count)} frames) is not a "
                             f"compact count {COMPACT_COUNTS}")
        return (self.cmd_rung << 4) | (self.cmd_tier << 2) | c

    @staticmethod
    def _command_fields(bits: int) -> dict:
        return {"cmd_rung": (bits >> 5) & 0xF, "cmd_count": (bits >> 2) & 0x7, "cmd_tier": bits & 0x3}

    def _flag_bits(self) -> int:
        """The five flags, stream-complete in the most significant bit."""
        return ((0x10 if self.stream_complete else 0) | (0x08 if self.more_queued else 0)
                | (0x04 if self.end_of_turn else 0) | (0x02 if self.compressed else 0)
                | (0x01 if self.more_fragments else 0))

    def to_bytes(self) -> bytes:
        body = self._header_bytes() + self.payload
        return body + _crc16(body).to_bytes(2, "big")

    def to_bits(self, k: int) -> np.ndarray:
        """Serialize to a ``k``-bit array (header+payload+CRC, zero-padded to k)."""
        raw = self.to_bytes()
        bits = np.unpackbits(np.frombuffer(raw, dtype=np.uint8))
        if bits.size > k:
            raise ValueError(f"frame ({bits.size} bits) exceeds PHY block ({k} bits)")
        out = np.zeros(k, dtype=int)
        out[: bits.size] = bits
        return out

    def to_compact_bits(self, k: int = COMPACT_K) -> np.ndarray:
        """Serialize as the compact deep DATA frame (module docstring) into a ``k``-bit block.

        DATA only, in the 96-bit block only, at most 5 payload bytes; the CRC is seeded by this
        frame's ``session_id``. Anything else raises: the emitter decides compact-or-v4 with
        :func:`max_data_payload_bytes`'s rule, so a misfit here is a caller defect."""
        if self.type is not FrameType.DATA:
            raise ValueError(f"only DATA has a compact layout, not {self.type.name}")
        if int(k) != COMPACT_K:
            raise ValueError(f"the compact layout is for the {COMPACT_K}-bit block, not {k}")
        n = len(self.payload)
        if n > COMPACT_MAX_PAYLOAD:
            raise ValueError(f"compact payload is at most {COMPACT_MAX_PAYLOAD} bytes, got {n}")
        self._check_command()
        w = _COMPACT_SEQ_BITS
        hdr = ((COMPACT_VERSION << (w + 10)) | (int(FrameType.DATA) << (w + 7))
               | ((self.seq & ((1 << w) - 1)) << 7))
        hdr |= (0x1 if self.more_fragments else 0x0) << 6
        hdr |= (0x1 if self.compressed else 0x0) << 5
        hdr |= (0x1 if self.end_of_turn else 0x0) << 4
        hdr |= (0x1 if self.stream_complete else 0x0) << 3
        hdr |= n
        body = _int_to_bits(hdr, COMPACT_HEADER_BITS) + _int_to_bits(self._compact_byte(), COMPACT_REPORT_BITS)
        for byte in self.payload:
            body += _int_to_bits(byte, 8)
        crc = _crc16(np.packbits(np.array(body, dtype=np.uint8)).tobytes(),
                     init=session_crc_init(self.session_id))
        out = np.zeros(int(k), dtype=int)
        bits = body + _int_to_bits(crc, 16)
        out[: len(bits)] = bits
        return out

    @classmethod
    def _from_compact(cls, bits: np.ndarray, session_id: int | None,
                      frontier: int | None = None) -> "Frame | None":
        """Parse the compact deep DATA layout, or ``None``: no session to seed the CRC with, a
        block that is not 96 bits, a type other than DATA, a failed CRC, nonzero tail bits, or an
        offset outside :data:`COMPACT_WINDOW` of ``frontier`` (the receiver's byte frontier mod
        2^16; ``None`` skips the test, for tools that parse without a session)."""
        if session_id is None or bits.size != COMPACT_K:
            return None
        hdr = _bits_to_int(bits[:COMPACT_HEADER_BITS])
        w = _COMPACT_SEQ_BITS
        if (hdr >> (w + 7)) & 0x7 != int(FrameType.DATA):
            return None
        n = hdr & 0x7
        if n > COMPACT_MAX_PAYLOAD:
            return None
        start = COMPACT_HEADER_BITS + COMPACT_REPORT_BITS
        end = start + 8 * n
        body = bits[:end]
        crc_rx = _bits_to_int(bits[end:end + 16])
        if np.any(bits[end + 16:]):
            return None
        sid = int(session_id) & 0xFF
        if _crc16(np.packbits(body).tobytes(), init=session_crc_init(sid)) != crc_rx:
            return None
        seq = (hdr >> 7) & ((1 << w) - 1)
        if frontier is not None:
            d = (seq - int(frontier)) % (1 << w)
            if (1 << w) - COMPACT_WINDOW > d >= COMPACT_WINDOW:
                return None
        payload = np.packbits(bits[start:end]).tobytes() if n else b""
        byte = _bits_to_int(bits[COMPACT_HEADER_BITS:start])
        return cls(type=FrameType.DATA, seq=seq, ack_seq=0, rate_idx=0,
                   snr_q=SNR_UNKNOWN, cmd_rung=(byte >> 4) & 0xF, cmd_tier=(byte >> 2) & 0x3,
                   cmd_count=compact_count_full_code(byte & 0x3), session_id=sid,
                   more_fragments=bool((hdr >> 6) & 1), compressed=bool((hdr >> 5) & 1),
                   end_of_turn=bool((hdr >> 4) & 1), stream_complete=bool((hdr >> 3) & 1),
                   burst_len=1, compact=True, payload=payload)

    def short_connect_fits(self) -> bool:
        """Does this CONNECT / CONNECT_ACK re-encode losslessly in the short robust form (the module's 4b block)?

        Exactly the fields a v9 call and answer set (`arq.turn.TurnSession._frame`: one frame, end of turn, nothing
        acknowledged yet) and a payload the form holds: wire revision <= 15, no declared Doppler, and on a CONNECT no
        measurement and a callsign of 3 to 10 characters, on a CONNECT_ACK the measured bytes unmeasured and a named
        caller (the seed binds both ends). Anything else rides the 232-bit block, as before."""
        if self.type not in (FrameType.CONNECT, FrameType.CONNECT_ACK):
            return False
        p = bytes(self.payload)
        if len(p) != _SHORT_CONNECT_PAYLOAD[int(self.type)]:
            return False
        if (self.seq, self.ack_seq, self.burst_len) != (0, 0, 1) or not self.end_of_turn:
            return False
        if self.more_fragments or self.compressed or self.more_queued or self.stream_complete:
            return False
        if p[0] > 0xF or p[2] != DOPPLER_UNKNOWN or not 0 <= self.session_id <= 0xFF:
            return False
        if self.type is FrameType.CONNECT:
            return self.snr_q == SNR_UNKNOWN and _short_callsign_value(p[5:13]) is not None
        return p[13:16] == b"\xff\xff\xff" and int.from_bytes(p[3:5], "big") != 0

    def to_short_connect_bits(self, k: int = COMPACT_K) -> np.ndarray:
        """Serialize as the short robust CONNECT / CONNECT_ACK into the 96-bit block. Raises if it does not fit:
        the link chooses the block with :meth:`short_connect_fits`, so a misfit here is a caller defect."""
        if int(k) != COMPACT_K:
            raise ValueError(f"the short CONNECT is for the {COMPACT_K}-bit block, not {k}")
        if not self.short_connect_fits():
            raise ValueError(f"this {self.type.name} does not fit the short form")
        p = bytes(self.payload)
        hdr = (COMPACT_VERSION << 76) | (int(self.type) << 73) | ((self.session_id & 0xFF) << 65)
        hdr |= (p[1] << 57) | ((p[0] & 0xF) << 53)
        if self.type is FrameType.CONNECT:
            hdr |= _short_callsign_value(p[5:13])
            seed = _short_connect_seed(int.from_bytes(p[3:5], "big"))
        else:
            self._check_command()
            hdr |= (_snr_to_wire(self.snr_q) << 46) | (self._command_bits() << _SHORT_ACK_ZERO_BITS)
            seed = _short_ack_seed(int.from_bytes(p[3:5], "big"), callsign_crc16(unpack_callsign(p[5:13])))
        body = hdr.to_bytes(10, "big")
        raw = body + _crc16(body, init=seed).to_bytes(2, "big")
        return np.unpackbits(np.frombuffer(raw, dtype=np.uint8)).astype(int)

    @classmethod
    def _from_short_connect(cls, bits: np.ndarray, address: "ConnectAddress | None") -> "Frame | None":
        """Parse the short robust CONNECT / CONNECT_ACK, or ``None``: no address to check the CRC with, a block that is
        not 96 bits, a failed CRC under every seed this station answers to, a non-canonical callsign, nonzero ACK
        padding, or an ACK when this end named no one. Returns the frame its 232-bit form would have parsed as."""
        if address is None or bits.size != COMPACT_K:
            return None
        raw = np.packbits(bits).tobytes()
        hdr = int.from_bytes(raw[:10], "big")
        crc_rx = int.from_bytes(raw[10:12], "big")
        ftype = FrameType((hdr >> 73) & 0x7)
        sid = (hdr >> 65) & 0xFF
        caps = (hdr >> 57) & 0xFF
        rev = (hdr >> 53) & 0xF
        if ftype is FrameType.CONNECT:
            v = hdr & ((1 << _SHORT_CALL_BITS) - 1)
            if _short_callsign_value(v.to_bytes(8, "big")) is None:
                return None
            target = next((t for t in (address.own_crc, 0)
                           if _crc16(raw[:10], init=_short_connect_seed(t)) == crc_rx), None)
            if target is None:
                return None
            payload = bytes([rev, caps, DOPPLER_UNKNOWN]) + target.to_bytes(2, "big") + v.to_bytes(8, "big")
            return cls(type=ftype, session_id=sid, snr_q=SNR_UNKNOWN, end_of_turn=True, burst_len=1,
                       short_form=True, payload=payload)
        if address.target_crc == 0 or hdr & ((1 << _SHORT_ACK_ZERO_BITS) - 1):
            return None
        if _crc16(raw[:10], init=_short_ack_seed(address.own_crc, address.target_crc)) != crc_rx:
            return None
        payload = (bytes([rev, caps, DOPPLER_UNKNOWN]) + (address.own_crc & 0xFFFF).to_bytes(2, "big")
                   + bytes(address.target_packed)[:8] + b"\xff\xff\xff")
        return cls(type=ftype, session_id=sid, snr_q=_snr_from_wire((hdr >> 46) & 0x7F),
                   **cls._command_fields((hdr >> _SHORT_ACK_ZERO_BITS) & 0x1FF),
                   end_of_turn=True, burst_len=1, short_form=True, payload=payload)

    @property
    def frame_bits(self) -> int:
        """Total on-air bits of this frame (header+payload+CRC), before padding."""
        hdr = MIN_HEADER_BITS if self.type is not FrameType.DATA else HEADER_BITS
        return hdr + len(self.payload) * 8 + _CRC_BITS

    @classmethod
    def max_payload_bytes(cls, k: int) -> int:
        """Largest payload that fits a ``k``-bit PHY block."""
        return max(0, (k - HEADER_BITS - _CRC_BITS) // 8)

    @classmethod
    def from_bits(cls, bits: np.ndarray, session_id: int | None = None,
                  frontier: int | None = None,
                  address: "ConnectAddress | None" = None) -> "Frame | VersionMismatch | None":
        """Parse a ``k``-bit array back to a Frame.

        ``session_id`` seeds the CRC of a compact deep DATA frame (version nibble
        :data:`COMPACT_VERSION`); without it a compact frame cannot be checked and parses as
        ``None``. ``frontier`` (the receiver's byte frontier mod 2^16) is that frame's
        acceptability window (:data:`COMPACT_WINDOW`). A full-layout frame ignores both. ``address`` checks a
        short robust CONNECT / CONNECT_ACK (the same nibble, told apart by its type); without it one parses as ``None``.

        Returns:
          * a :class:`Frame` on a CRC-valid frame of this version;
          * a :class:`VersionMismatch` when the frame names a version this build does not
            implement — an ATTRIBUTABLE result, so a wrong-protocol peer is not confused with
            channel noise (docs/reference/prd_frame_v4.md §3.2);
          * ``None`` when the CRC fails (a corrupted frame the ARQ layer retransmits) or the
            block is too short.

        Version-first: the top 4 bits (the widened version field) are read BEFORE any other
        field is trusted, then the CRC is checked under the claimed version's layout.
        """
        bits = np.asarray(bits, dtype=np.uint8)
        nbytes = bits.size // 8
        raw = np.packbits(bits[: nbytes * 8]).tobytes()
        # A version is only ATTRIBUTABLE if the buffer could plausibly hold a frame — at least
        # the smallest known header (v3's 8 bytes) + CRC. Below that it is undecodable noise, so
        # return None (the pre-v4 contract for a too-short buffer), not a fabricated mismatch.
        if len(raw) < _V3_HEADER_BYTES + _CRC_BITS // 8:
            return None

        # Read the version FIRST (top 4 bits of byte 0). The field lives at the top of the
        # header and only grows downward, so this is stable across versions (§3.2 step 1).
        version = (raw[0] >> 4) & 0xF

        if version == COMPACT_VERSION:
            if (raw[0] >> 1) & 0x7 in (int(FrameType.CONNECT), int(FrameType.CONNECT_ACK)):
                return cls._from_short_connect(bits, address)
            return cls._from_compact(bits, session_id, frontier)
        # v8's frames: the same lengths, positions of `type` and `length`, and CRCs as v9's (only the prefix's fields
        # between them moved), so each is CRC-checked by our own structure and a passing one reported, never parsed
        # (`prd_wire_v9_2026-11-26.md` §4 item 1). The compact one needs the session's seed, as ours does.
        if version == _V8_VERSION:
            return VersionMismatch(seen=version, ours=_VERSION, crc_ok=True) \
                if cls._from_own_layout(raw) is not None else None
        if version == _V8_COMPACT_VERSION:
            if session_id is None:
                return None          # unseeded, uncheckable: the noise verdict, as v8 gave its own
            return VersionMismatch(seen=version, ours=_VERSION, crc_ok=True) \
                if cls._from_compact(bits, session_id, None) is not None else None

        if version != _VERSION:
            # A foreign version. Attributable where it CAN be attributed, `None` where it
            # cannot (§3.2 steps 2–4, amended 2026-09-06).
            #
            # A lingering v3 frame carries its version in only the TOP 2 BITS (v3's field was
            # 2-bit): the v4 parser reading 4 bits sees v3's `0b11` plus the top 2 bits of the
            # v3 `type` field, so a genuine v3 frame lands in the nibble range {12,13,14,15} —
            # exactly the reserved set (that is WHY 12–15 are reserved forever, §3.2 R2). So a
            # top-2 == 0b11 nibble is the only class that could be a v3 frame: try a v3-layout
            # CRC and, if it passes, report a *decodable* v3 peer (seen=3).
            if (version >> 2) & 0x3 == 0b11:  # nibble ∈ {12..15}: v3's version aliases here
                if cls._v3_crc_ok(raw):
                    return VersionMismatch(seen=_V3_VERSION, ours=_VERSION, crc_ok=True)
                # top-2 = 0b11 but the v3 CRC FAILS: a reserved (never-emitted) version, or —
                # far more often — noise. Nothing is attributable here: the layout is known
                # (v3's) and it did not check out, so this is exactly the "corrupted frame the
                # ARQ layer retransmits" case. Return None.
                return None
            # A v4 or v5 frame: the legacy 72-bit layout, so its CRC CAN be checked. A CRC-valid one is an
            # un-upgraded peer (its Seq is a chunk index, so it must not be parsed as ours): reported, corroborated.
            if version in (_V4_VERSION, _V5_VERSION):
                return VersionMismatch(seen=version, ours=_VERSION, crc_ok=True) \
                    if cls._legacy_layout_crc_ok(raw) else None
            # A v7 frame: v8's layout under v7's ladder table (rung 4's block, the trains), so its CRC is checked as
            # ours and a passing one is reported, never parsed (`prd_v8_flip_2026-11-11.md`).
            if version == _V7_VERSION:
                return VersionMismatch(seen=version, ours=_VERSION, crc_ok=True) \
                    if cls._from_own_layout(raw) is not None else None
            # Nibbles 0..3 are NOT assignable: v0–v3 predate the widened field, and a real v3
            # frame aliases into {12..15} above, so nothing that ever flew can read 0..3 here.
            # Noise can, 4 times in 16. Unattributable → None.
            if version < _V4_VERSION:
                return None
            # v5's compact frame (6, its CRC needs a session seed): the CRC cannot be checked, but the widened field
            # still CARRIES the number. Every nibble 4..11 is now assigned; none is free for a future version. Reported — and, per
            # VersionMismatch's docstring, NOT corroborated: `crc_ok is None` means one frame
            # is not evidence of a foreign peer.
            return VersionMismatch(seen=version, ours=_VERSION, crc_ok=None)

        return cls._from_own_layout(raw)

    @classmethod
    def _from_own_layout(cls, raw: bytes) -> "Frame | None":
        """Parse the version-10 layout (:meth:`_header_bytes`): the type, read from the prefix, fixes the header length,
        then the CRC is checked over header and payload. v8's and v7's frames share the structure, so a CRC-valid one
        of theirs passes here too; :meth:`from_bits` reports those before reaching this."""
        try:
            ftype = FrameType((raw[0] >> 1) & 0x7)
        except ValueError:
            return None
        n = _DATA_HEADER_BITS if ftype is FrameType.DATA else _CONTROL_HEADER_BITS
        nb = n // 8
        if len(raw) < nb + _CRC_BITS // 8:
            return None
        hdr = int.from_bytes(raw[:nb], "big")
        length = (hdr >> (n - 56)) & 0x3FF
        body_len = nb + length
        if body_len + 2 > len(raw):
            return None
        body = raw[:body_len]
        if _crc16(body) != int.from_bytes(raw[body_len:body_len + 2], "big"):
            return None
        flags = (hdr >> (n - 40)) & 0x1F
        return cls(
            type=ftype,
            seq=(hdr >> 16) & (0xFFFF if ftype is FrameType.DATA else 0xFF),
            ack_seq=hdr & 0xFFFF,
            rate_idx=(hdr >> (n - 11)) & 0xF,
            snr_q=_snr_from_wire((hdr >> (n - 18)) & 0x7F),
            **cls._command_fields((hdr >> (n - 27)) & 0x1FF),
            session_id=(hdr >> (n - 35)) & 0xFF,
            more_fragments=bool(flags & 0x01),
            compressed=bool(flags & 0x02),
            end_of_turn=bool(flags & 0x04),
            more_queued=bool(flags & 0x08),
            stream_complete=bool(flags & 0x10),
            burst_len=(hdr >> (n - 46)) & 0x3F,
            payload=body[nb:nb + length],
        )

    @staticmethod
    def _legacy_layout_crc_ok(raw: bytes) -> bool:
        """Does ``raw`` CRC-check under the 9-byte header layout v4 and v5 share?"""
        if len(raw) < _LEGACY_HEADER_BYTES + _CRC_BITS // 8:
            return False
        hdr = int.from_bytes(raw[:_LEGACY_HEADER_BYTES], "big")
        body_len = _LEGACY_HEADER_BYTES + (hdr & 0x3FF)
        if body_len + 2 > len(raw):
            return False
        return _crc16(raw[:body_len]) == int.from_bytes(raw[body_len:body_len + 2], "big")

    @staticmethod
    def _v3_crc_ok(raw: bytes) -> bool:
        """Does ``raw`` CRC-check as a genuine v3 frame (8-byte header, 10-bit length)?

        Used only to distinguish a decodable v3 peer from noise that happens to read v3 in its
        top nibble (docs/reference/prd_frame_v4.md §3.2 step 2). We never *emit* v3, so this is
        parse-side only.
        """
        if len(raw) < _V3_HEADER_BYTES + _CRC_BITS // 8:
            return False
        hdr = int.from_bytes(raw[:_V3_HEADER_BYTES], "big")
        length = hdr & 0x3FF  # v3 length is the low 10 bits of the 8-byte header
        body_len = _V3_HEADER_BYTES + length
        if body_len + 2 > len(raw):
            return False
        body = raw[:body_len]
        crc_rx = int.from_bytes(raw[body_len:body_len + 2], "big")
        return _crc16(body) == crc_rx
