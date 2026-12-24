"""Tests for the ARQ frame format — version 7 (`docs/reference/prd_data_unit_2026-10-11.md` §6; v4's
`docs/reference/prd_frame_v4.md` before it).

v4 widened the version to 4 bits and added ``burst_len``, ``stream_complete`` (F1) and the ``snr_q``
"no measurement" sentinel. Version 7 names data by byte position: a 16-bit DATA offset and a 16-bit byte
frontier, 88-bit DATA headers and 80-bit control headers. The parser is version-first and returns an
attributable :class:`~arq.frame.VersionMismatch` on a foreign version rather than a silent ``None`` (§3.2).
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.frame import (DOPPLER_UNKNOWN, HEADER_BITS, SNR_UNKNOWN, Frame,
                       FrameType, VersionMismatch, dequantize_doppler,
                       dequantize_snr, quantize_doppler, quantize_snr)
from arq.frame import _RESERVED_VERSIONS, _V3_HEADER_BYTES, _VERSION, _crc16

K = 972  # 802.11n rate-1/2 LDPC dimension


def _legacy_bytes(f: Frame, version: int) -> bytes:
    """``f`` in the 72-bit chunk-index layout v4 and v5 shared, under ``version`` (version 7 cannot emit it)."""
    val = (version & 0xF) << 68 | (int(f.type) & 7) << 65 | (f.seq & 0xFF) << 57 | (f.ack_seq & 0xFF) << 49
    val |= f.rate_idx << 44 | (f.snr_q & 0xFF) << 36 | (f.session_id & 0xFF) << 20
    val |= f._flag_bits() << 15 | f.burst_len << 10 | len(f.payload)
    body = val.to_bytes(9, "big") + f.payload
    return body + _crc16(body).to_bytes(2, "big")


# --------------------------------------------------------------------------- #
# §6.1 — framing round-trip, every field bit-exact                            #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("ftype", list(FrameType))
def test_roundtrip_all_types(ftype):
    f = Frame(type=ftype, seq=42, ack_seq=17, rate_idx=12, snr_q=quantize_snr(-3.5),
              cmd_rung=13, cmd_count=5, cmd_tier=3, more_fragments=True, compressed=True,
              end_of_turn=True, more_queued=True, stream_complete=True, burst_len=7,
              session_id=99, payload=b"hello world")
    g = Frame.from_bits(f.to_bits(K))
    assert isinstance(g, Frame)
    assert (g.type, g.seq, g.ack_seq, g.rate_idx, g.snr_q, g.cmd_rung, g.cmd_count, g.cmd_tier, g.session_id,
            g.more_fragments, g.compressed, g.end_of_turn, g.more_queued,
            g.stream_complete, g.burst_len, g.payload) == \
           (f.type, f.seq, f.ack_seq, f.rate_idx, f.snr_q, f.cmd_rung, f.cmd_count, f.cmd_tier, f.session_id,
            f.more_fragments, f.compressed, f.end_of_turn, f.more_queued,
            f.stream_complete, f.burst_len, f.payload)


def test_the_data_header_is_88_bits_and_control_80():
    """Version 7: DATA carries a 16-bit offset (88-bit header, 11 bytes), every other type an 8-bit SACK
    (80 bits, 10 bytes); v4/v5 had one 72-bit header and v3 64."""
    assert HEADER_BITS == 88
    assert len(Frame(type=FrameType.DATA).to_bytes()) == 11 + 2
    assert len(Frame(type=FrameType.ACK).to_bytes()) == 10 + 2


@pytest.mark.parametrize("bl", [0, 1, 15, 16, 31])
def test_burst_len_roundtrips_full_range(bl):
    """§2.4 / R1: burst_len is 5 bits — 16 must survive (a 4-bit field truncated it)."""
    f = Frame(type=FrameType.DATA, burst_len=bl, payload=b"x")
    g = Frame.from_bits(f.to_bits(K))
    assert isinstance(g, Frame) and g.burst_len == bl


@pytest.mark.parametrize("sc", [False, True])
def test_stream_complete_roundtrips(sc):
    """§2.5 (F1): the completion bit round-trips both values, independent of other flags."""
    f = Frame(type=FrameType.DATA, end_of_turn=True, stream_complete=sc, payload=b"tail")
    g = Frame.from_bits(f.to_bits(K))
    assert isinstance(g, Frame) and g.stream_complete is sc and g.end_of_turn is True


def test_flags_are_independent():
    """Each of the five flag bits round-trips without cross-talk."""
    for i, name in enumerate(
            ["more_fragments", "compressed", "end_of_turn", "more_queued", "stream_complete"]):
        f = Frame(type=FrameType.DATA, **{name: True})
        g = Frame.from_bits(f.to_bits(K))
        assert isinstance(g, Frame)
        for j, other in enumerate(
                ["more_fragments", "compressed", "end_of_turn", "more_queued",
                 "stream_complete"]):
            assert getattr(g, other) is (i == j), f"flag bit {name} leaked into {other}"


def test_property_random_frames_roundtrip():
    """§6.1 property test: from_bits(to_bits(f)) == f over random fields."""
    rng = np.random.default_rng(20260829)
    for _ in range(500):
        f = Frame(
            type=FrameType(int(rng.integers(0, 8))),
            seq=int(rng.integers(0, 256)),
            ack_seq=int(rng.integers(0, 256)),
            rate_idx=int(rng.integers(0, 16)),
            snr_q=int(rng.choice([SNR_UNKNOWN, int(rng.integers(-63, 64)) & 0xFF])),
            cmd_rung=int(rng.integers(0, 16)), cmd_count=int(rng.integers(0, 8)),
            cmd_tier=int(rng.integers(0, 4)),
            session_id=int(rng.integers(0, 256)),
            more_fragments=bool(rng.integers(0, 2)),
            compressed=bool(rng.integers(0, 2)),
            end_of_turn=bool(rng.integers(0, 2)),
            more_queued=bool(rng.integers(0, 2)),
            stream_complete=bool(rng.integers(0, 2)),
            burst_len=int(rng.integers(0, 64)),
            payload=bytes(rng.integers(0, 256, size=int(rng.integers(0, 40))).tolist()),
        )
        g = Frame.from_bits(f.to_bits(K))
        assert isinstance(g, Frame)
        assert (g.type, g.seq, g.ack_seq, g.rate_idx, g.snr_q, g.cmd_rung, g.cmd_count, g.cmd_tier, g.session_id,
                g.more_fragments, g.compressed, g.end_of_turn, g.more_queued,
                g.stream_complete, g.burst_len, g.payload) == \
               (f.type, f.seq, f.ack_seq, f.rate_idx, f.snr_q, f.cmd_rung, f.cmd_count, f.cmd_tier, f.session_id,
                f.more_fragments, f.compressed, f.end_of_turn, f.more_queued,
                f.stream_complete, f.burst_len, f.payload)


# --------------------------------------------------------------------------- #
# §6.2 — snr_q sentinel                                                        #
# --------------------------------------------------------------------------- #

def test_snr_quantization_roundtrips():
    for snr in (-26.0, -20.5, -3.0, 0.0, 8.5, 20.0):
        assert dequantize_snr(quantize_snr(snr)) == pytest.approx(snr, abs=0.5)
    assert dequantize_snr(quantize_snr(-20.0)) == pytest.approx(-20.0, abs=0.5)


def test_snr_unknown_sentinel():
    """§2.3: quantize_snr(None) -> 0x80; dequantize_snr(0x80) -> None ("no measurement")."""
    assert SNR_UNKNOWN == 0x80
    assert quantize_snr(None) == SNR_UNKNOWN
    assert dequantize_snr(SNR_UNKNOWN) is None
    # It survives a full frame round-trip as "unknown".
    f = Frame(type=FrameType.KEEPALIVE, snr_q=quantize_snr(None))
    g = Frame.from_bits(f.to_bits(K))
    assert isinstance(g, Frame) and g.snr_q == SNR_UNKNOWN and dequantize_snr(g.snr_q) is None


def test_snr_sentinel_does_not_collide_with_a_real_measurement():
    """§2.3 review attack 4: 0x80 = −64 dB is reachable-but-meaningless (deepest decodable HF
    point ≈ −20 dB@4k), so reserving it loses NO operating point. Every SNR in the reachable
    range (down to −63.5 dB) dequantizes to a real number, never None; only None → sentinel."""
    # Sweep the whole decodable-and-then-some range on the half-dB grid: none maps to unknown.
    for tenth in range(-1270, 1280):  # −63.5 .. +63.9 dB, finer than the grid
        snr = tenth / 20.0
        q = quantize_snr(snr)
        assert q != SNR_UNKNOWN, f"real SNR {snr} dB collided with the unknown sentinel"
        assert dequantize_snr(q) is not None
    # And a nonsensically deep SNR is clamped to the 7-bit field's −31.5 (frame v9), still a number, never "unknown".
    assert quantize_snr(-100.0) != SNR_UNKNOWN
    assert dequantize_snr(quantize_snr(-100.0)) == -31.5 and dequantize_snr(quantize_snr(100.0)) == 31.5


def test_every_report_the_quantizer_gives_round_trips_the_7_bit_field():
    """Frame v9 (one decider per direction): ``snr_q`` gave a bit to ``cmd_tier``. Every code ``quantize_snr`` can give
    survives the wire; a byte it cannot give is refused, not masked."""
    for half_db in range(-63, 64):
        f = Frame(type=FrameType.ACK, snr_q=half_db & 0xFF)
        assert Frame.from_bits(f.to_bits(K)).snr_q == half_db & 0xFF
    for bad in (64 & 0xFF, -64 & 0xFF, 0x7F):
        with pytest.raises(ValueError):
            Frame(type=FrameType.ACK, snr_q=bad).to_bits(K)


def test_the_commanded_tier_is_h_ctl_s_rule_on_every_report_code():
    """The tier the receiver commands for every report code (one decider, 2026-11-27): robust below the anchor's own
    floor (+1.0 dB@4k since 2026-11-28, `CONTROL_COHERENT_LINE_DB`; 1.5 dB higher once commanded robust, Mercury's
    return), the short frame at or above -11, rung 6 below -17."""
    from arq.link import (CONTROL_COHERENT_LINE_DB, CONTROL_TIER_HYSTERESIS_DB, TIER_COHERENT, TIER_DEEP, TIER_LEAN,
                          TIER_SHORT, control_tier)
    assert control_tier(None) is None and control_tier(float("nan")) is None
    for robust_before in (False, True):
        line = CONTROL_COHERENT_LINE_DB + (CONTROL_TIER_HYSTERESIS_DB if robust_before else 0.0)
        for half_db in range(-63, 64):
            snr = dequantize_snr(half_db & 0xFF)
            robust = snr < line
            short = snr >= -11.0
            deep = snr < -17.0
            want = TIER_COHERENT if not robust else TIER_SHORT if short else TIER_DEEP if deep else TIER_LEAN
            assert control_tier(snr, robust_before) == want, (snr, robust_before)


def test_the_coherent_control_line_is_the_anchor_s_floor():
    """H-ctl's coherent line is rung 3's declared floor (the anchor's FER 0.11 on `moderate`), not the AWGN
    single-look -5 dB: a truthful -4.4 dB report commanded the anchor, whose control no peer heard
    (`docs/bench_results/rc_alpha_2026-11-28.md`, protosim static -4 dB seed 6)."""
    from arq.link import CONTROL_COHERENT_LINE_DB, TIER_SHORT, AdaptiveLink, control_tier
    from arq.rate_control import DEFAULT_LADDER
    link = AdaptiveLink(robust_control=True)
    assert CONTROL_COHERENT_LINE_DB == DEFAULT_LADDER[link.anchor].snr_floor_db
    assert control_tier(-4.4) == TIER_SHORT


def test_a_robust_tier_returns_to_coherent_only_past_the_margin():
    """The commander's hysteresis: once a command named a robust tier, the next reports between the line and the line
    plus the margin keep it robust; above the margin it returns (Mercury: down below -7.5, back at -6.0)."""
    from arq.frame import DOPPLER_UNKNOWN, quantize_snr
    from arq.link import CONTROL_COHERENT_LINE_DB, CONTROL_TIER_HYSTERESIS_DB, TIER_COHERENT, TIER_SHORT, AdaptiveLink
    link = AdaptiveLink(robust_control=True)
    mid = CONTROL_COHERENT_LINE_DB + CONTROL_TIER_HYSTERESIS_DB / 2.0
    assert link.command_for(quantize_snr(mid), DOPPLER_UNKNOWN)[2] == TIER_COHERENT          # never robust: the plain line
    link._note_report(-3.0, link._rung_for(-3.0, keyer="peer"))                   # a robust tier commanded
    assert link.command_for(quantize_snr(mid), DOPPLER_UNKNOWN)[2] == TIER_SHORT
    above = CONTROL_COHERENT_LINE_DB + CONTROL_TIER_HYSTERESIS_DB + 0.5
    assert link.command_for(quantize_snr(above), DOPPLER_UNKNOWN)[2] == TIER_COHERENT


def test_the_clamp_changes_no_decision():
    """Falsifier 2's third clause: the rung and the tier a report commands at ±31.5 dB@4k equal those at ±40 and
    ±63.5 (the old field's ends), so clamping the report to the 7-bit field moves no decision."""
    from arq.link import AdaptiveLink, control_tier
    link = AdaptiveLink(robust_control=True)
    for edge, beyond in ((-31.5, (-40.0, -63.5)), (31.5, (40.0, 63.5))):
        for b in beyond:
            assert control_tier(edge) == control_tier(b)
            for dop in (None, 0.1, 2.0):
                assert link._rung_for(edge, dop, keyer="peer") == link._rung_for(b, dop, keyer="peer"), (edge, b, dop)


# --------------------------------------------------------------------------- #
# §6.5 — version mismatch diagnosability + reserve-12–15 invariant            #
# --------------------------------------------------------------------------- #

def _v3_frame_bytes(payload: bytes = b"hi") -> bytes:
    """Hand-build a genuine v3 frame (2-bit version=3, 8-byte header, 10-bit length) + CRC —
    the format this build no longer emits but must still DIAGNOSE (§3.2)."""
    length = len(payload)
    val = (3 & 0x3) << 62
    val |= (int(FrameType.DATA) & 0x7) << 59
    val |= (1 & 0xFF) << 51          # seq
    val |= (length & 0x3FF)
    body = val.to_bytes(8, "big") + payload
    return body + _crc16(body).to_bytes(2, "big")


def _bytes_to_bits(raw: bytes, k: int = K) -> np.ndarray:
    bits = np.unpackbits(np.frombuffer(raw, dtype=np.uint8))
    out = np.zeros(k, dtype=int)
    out[: bits.size] = bits
    return out


def test_v3_frame_returns_attributable_version_mismatch():
    """§3.2 step 2/3: a genuine v3 frame handed to the v4 parser returns a VersionMismatch
    (seen=3), NOT a silent None — and crc_ok=True flags it as a decodable v3 peer."""
    got = Frame.from_bits(_bytes_to_bits(_v3_frame_bytes()))
    assert isinstance(got, VersionMismatch)
    assert got.seen == 3 and got.ours == _VERSION == 10
    assert got.crc_ok is True   # a real, decodable v3 frame, not noise


def test_an_unchecked_version_is_attributable():
    """§3.2 step 4: a nibble-6 frame (v5's compact layout, whose CRC needs a seed) returns VersionMismatch(seen=6)
    with crc_ok=None — the widened field CARRIES the number even when the layout can't be checked. Frame v9 took
    10 and 11, the last free nibbles, so 6 is the only unchecked one left."""
    raw = bytearray(_v3_frame_bytes())  # any well-formed length is fine; we just set the nibble
    raw[0] = (6 << 4) | (raw[0] & 0x0F)
    got = Frame.from_bits(_bytes_to_bits(bytes(raw)))
    assert isinstance(got, VersionMismatch)
    assert got.seen == 6 and got.ours == 10 and got.crc_ok is None


@pytest.mark.parametrize("version", [4, 5])
def test_a_v4_or_v5_frame_returns_attributable_version_mismatch(version):
    """v4 and v5 share the 72-bit chunk-index layout, so a peer's frame CRC-checks under it and is
    reported as ``seen=4/5, crc_ok=True`` (an un-upgraded peer); a corrupted one is ``None``."""
    f = Frame(type=FrameType.DATA, seq=5, burst_len=3, payload=b"from an old peer")
    raw = _legacy_bytes(f, version)
    assert Frame.from_bits(_bytes_to_bits(raw)) == VersionMismatch(seen=version, ours=10, crc_ok=True)
    broken = bytearray(raw)
    broken[9] ^= 0xFF
    assert Frame.from_bits(_bytes_to_bits(bytes(broken))) is None
    # Our own frame still round-trips.
    assert Frame.from_bits(_bytes_to_bits(f.to_bytes())).payload == b"from an old peer"



@pytest.mark.parametrize("version", [4, 5])
def test_every_v4_or_v5_frame_type_is_rejected_attributably_never_silently(version):
    """W-v5 B3's falsifier (PRD §4), extended to v5 by version 7: across every frame type, payload size
    and the header's extreme field values, a CRC-valid legacy frame is ``VersionMismatch(crc_ok=True)``,
    never ``None`` and never a Frame, with or without the session id given."""
    cases = []
    for t in FrameType:
        for payload in (b"", b"x", bytes(range(200))):
            for sid, seq, rate in ((0, 0, 0), (255, 255, 15), (7, 3, 3)):
                cases.append(Frame(type=t, seq=seq, ack_seq=seq, rate_idx=rate, session_id=sid,
                                   burst_len=1, payload=payload))
    stamped = []
    for f in cases:
        bits = np.zeros(2048, dtype=np.uint8)
        raw = np.unpackbits(np.frombuffer(_legacy_bytes(f, version), dtype=np.uint8))
        bits[:raw.size] = raw
        stamped.append((f, bits))
    for f, bits in stamped:
        for sid in (None, f.session_id):
            got = Frame.from_bits(bits, session_id=sid)
            assert got == VersionMismatch(seen=version, ours=10, crc_ok=True), (f.type, len(f.payload))


def test_protocol_test_vector():
    """PROTOCOL.md §5.6, byte for byte (version 10, frame v9 with one decider per direction, since 2026-11-27; checked by
    hand against the §6 layout: 1010 010 0011 0011001 0011 011 00 00101010 00100 000100 0000000010 ->
    a4 66 4d 85 44 10 02), and the ACK beside it. Cmd Rung 3, as the document's vector states (the test keyed 13 before
    2026-11-27, so its bytes were not the document's)."""
    f = Frame(type=FrameType.DATA, seq=5, ack_seq=3, rate_idx=3, snr_q=quantize_snr(12.5),
              cmd_rung=3, cmd_count=3, cmd_tier=0, session_id=0x2A, end_of_turn=True, burst_len=4,
              payload=b"CQ")
    assert f.to_bytes().hex(" ") == "a4 66 4d 85 44 10 02 00 05 00 03 43 51 b2 8b"
    a = Frame(type=FrameType.ACK, seq=0b101, ack_seq=3, rate_idx=3, snr_q=quantize_snr(12.5),
              cmd_rung=3, cmd_count=3, cmd_tier=0, session_id=0x2A, end_of_turn=True, burst_len=1)
    assert a.to_bytes().hex(" ") == "a6 66 4d 85 44 04 00 05 00 03 a1 dc"


def test_protocol_compact_frame_vector():
    """PROTOCOL.md §5.7, byte for byte (nibble 11, one decider per direction since 2026-11-27): the compact deep DATA
    frame on the 96-bit block, its byte the commanded rung 13 (1101), tier 3, rung 6's (11), and the full turn (count
    code 31, 11): 0xDF at header bits 30-37 (checked by hand: 1011 010 0000000000000101 0010 010 1101 11 11)."""
    from arq.frame import COUNT_CODES
    f = Frame(type=FrameType.DATA, seq=5, session_id=0x2A, end_of_turn=True, cmd_rung=13, cmd_tier=3,
              cmd_count=len(COUNT_CODES) - 1, payload=b"CQ")
    bits = f.to_compact_bits(96)
    assert np.packbits(bits).tobytes().hex(" ") == "b4 00 0a 4b 7d 0d 44 fa 98 00 00 00"
    back = Frame.from_bits(bits, session_id=0x2A)
    assert back.compact and (back.seq, back.payload, back.end_of_turn) == (5, b"CQ", True)
    assert (back.cmd_rung, back.cmd_count, back.cmd_tier, back.snr_q) == (13, len(COUNT_CODES) - 1, 3, SNR_UNKNOWN)

def test_v4_is_safe_against_a_lingering_v3_parser_by_value():
    """§3.2 corrected invariant (R2): the field-dangerous direction is a v3 parser reading a
    v4+ frame — it sees only the TOP 2 BITS of the widened version. v8 = 0b1000, top-2 = 0b10 =
    2 ≠ 3, so a v3-layout parse drops it cleanly BY VALUE, not by a CRC gamble."""
    f = Frame(type=FrameType.DATA, seq=5, burst_len=3, payload=b"payload here")
    raw = f.to_bytes()
    # Simulate the surviving v3 parser: it reads the top 2 bits as its version.
    v3_seen_version = (raw[0] >> 6) & 0x3
    assert v3_seen_version != 3, "a v3 parser must NOT read a v8 frame's version as its own"
    assert v3_seen_version == 2  # 0b10, by the value 8
    # And a v3-layout CRC over the v4 bytes must not accidentally pass (defence in depth).
    assert not Frame._v3_crc_ok(raw)


def test_reserved_versions_12_to_15_are_the_only_v3_aliasing_class():
    """§3.2 hard invariant: versions with top-2 bits 0b11 (=3, a v3 parser's own value) are
    exactly {12,13,14,15} — the reserved set. No assignable version can alias v3-layout."""
    assert _RESERVED_VERSIONS == frozenset({12, 13, 14, 15})
    for v in range(16):
        top2 = (v >> 2) & 0x3
        assert (top2 == 0b11) == (v in _RESERVED_VERSIONS), \
            f"version {v}: top-2={top2:02b} vs reserved-membership mismatch"
    # v4 itself (and every non-reserved version) does NOT alias v3.
    assert ((_VERSION >> 2) & 0x3) != 0b11


def test_reserved_versions_are_never_emitted():
    """§3.2: the emitter must refuse a reserved version. _VERSION is 5 (safe), but the guard
    exists so a future bump can never assign 12–15."""
    import arq.frame as fr
    original = fr._VERSION
    try:
        for v in (12, 13, 14, 15):
            fr._VERSION = v
            with pytest.raises(ValueError, match="reserved"):
                Frame(type=FrameType.DATA).to_bytes()
    finally:
        fr._VERSION = original


# --------------------------------------------------------------------------- #
# existing behavioural contracts, ported to v4                                 #
# --------------------------------------------------------------------------- #

def test_doppler_quantization_roundtrips():
    for fd in (0.0, 0.05, 0.1, 0.15, 0.5, 1.0, 5.0):
        assert dequantize_doppler(quantize_doppler(fd)) == pytest.approx(fd, abs=0.05)
    assert quantize_doppler(None) == DOPPLER_UNKNOWN
    assert dequantize_doppler(quantize_doppler(None)) is None
    assert dequantize_doppler(quantize_doppler(-1.0)) == pytest.approx(0.0)


def test_empty_payload_roundtrip():
    f = Frame(type=FrameType.ACK, seq=1, ack_seq=200)
    g = Frame.from_bits(f.to_bits(K))
    assert isinstance(g, Frame) and g.type == FrameType.ACK and g.ack_seq == 200
    assert g.payload == b""


def test_crc_rejects_corruption():
    f = Frame(type=FrameType.DATA, seq=7, payload=b"important data")
    bits = f.to_bits(K)
    bits[20] ^= 1  # flip a header bit (below the version nibble, bits 0..3)
    assert Frame.from_bits(bits) is None
    bits2 = f.to_bits(K)
    bits2[80] ^= 1  # flip a payload bit
    assert Frame.from_bits(bits2) is None


def test_padding_does_not_break_parse():
    f = Frame(type=FrameType.DATA, seq=3, payload=b"abc")
    bits = f.to_bits(K)
    assert np.all(bits[f.frame_bits:] == 0)  # padding is zeros
    assert isinstance(Frame.from_bits(bits), Frame)


# --------------------------------------------------------------------------- #
# §6.8 — CostModel / max_payload cross-assert (the FD1 leg)                    #
# --------------------------------------------------------------------------- #

def test_max_payload_fits_block():
    mx = Frame.max_payload_bytes(K)
    f = Frame(type=FrameType.DATA, payload=bytes(mx))
    assert f.to_bits(K).size == K
    with pytest.raises(ValueError):
        Frame(type=FrameType.DATA, payload=bytes(mx + 1)).to_bits(K)


def test_max_payload_drops_by_two_bytes_at_the_deployed_rungs():
    """Version 7's 16 more DATA header bits cost exactly 2 bytes of payload at the anchor (k=972: 110→108)
    and rung 0 (k=1458: 171→169); v4's +1 byte cost one (111→110, 172→171)."""
    assert Frame.max_payload_bytes(972) == 108
    assert Frame.max_payload_bytes(1458) == 169
    # Derived from HEADER_BITS, so the model and emitter cannot drift (FD1).
    assert Frame.max_payload_bytes(972) == (972 - HEADER_BITS - 16) // 8
    assert Frame.max_payload_bytes(1458) == (1458 - HEADER_BITS - 16) // 8


def test_emitter_produces_an_11_byte_data_header():
    """§6.8: the emitter actually produces the header CostModel must charge: 11 bytes on DATA."""
    assert HEADER_BITS // 8 == 11
    f = Frame(type=FrameType.DATA, payload=b"")
    assert len(f.to_bytes()) - 2 == 11  # minus the 2-byte CRC


def test_too_short_bits_returns_none():
    """A buffer too short to hold any known frame is undecodable noise → None, not a
    fabricated VersionMismatch (§3.2: a version is only attributable on a plausible frame)."""
    assert Frame.from_bits(np.zeros(16, dtype=int)) is None
    # Just under the v3-minimum (8-byte header + 2 CRC = 10 bytes) is still None.
    assert Frame.from_bits(np.zeros((_V3_HEADER_BYTES + 2) * 8 - 8, dtype=int)) is None


def test_pack_refuses_a_rate_idx_that_does_not_fit_the_wire_field():
    """`& 0x1F` made an over-wide field a *wrong number on the wire*, not an error.

    Rung 32 would have flown as rung 0 and a 33-frame burst would have announced 1 — both
    read by the receiver as real facts (the re-chunk guard, the listen ceiling). The mask is
    replaced by a raise beside the payload-length and reserved-version guards (§2.4).
    """
    for bad in (16, 33, 255, -1):
        with pytest.raises(ValueError, match="rate_idx"):
            Frame(type=FrameType.DATA, rate_idx=bad).to_bytes()
    for bad in (64, 255, -1):
        with pytest.raises(ValueError, match="burst_len"):
            Frame(type=FrameType.DATA, burst_len=bad).to_bytes()
    # The whole legal range still packs and round-trips.
    for good in (0, 1, 15):
        f = Frame(type=FrameType.DATA, rate_idx=good, burst_len=good, payload=b"z")
        back = Frame.from_bits(f.to_bits(K))
        assert isinstance(back, Frame)
        assert back.rate_idx == good and back.burst_len == good
    for good in (31, 32, 63):
        f = Frame(type=FrameType.DATA, burst_len=good, payload=b"z")
        back = Frame.from_bits(f.to_bits(K))
        assert isinstance(back, Frame) and back.burst_len == good


# --------------------------------------------------------------------------- #
# §3.2 amended (P2 D-2): attributable vs merely reported
# --------------------------------------------------------------------------- #

def test_random_bits_never_produce_a_crc_corroborated_mismatch():
    """Noise must never be reported as a *decodable* foreign peer.

    Over 20 000 random 972-bit blocks, no result may carry ``crc_ok is True`` — that verdict
    means a v3-layout CRC actually checked, which noise clears at ~2^-16 and which is the
    only class a station could act on. (Before this, a v3-CRC *failure* still returned a
    VersionMismatch, so 93.9% of pure noise came back truthy.)
    """
    rng = np.random.default_rng(0)
    corroborated = 0
    for _ in range(20000):
        out = Frame.from_bits(rng.integers(0, 2, size=972))
        if isinstance(out, VersionMismatch) and out.crc_ok is True:
            corroborated += 1
    assert corroborated == 0, f"{corroborated}/20000 noise blocks read as a decodable v3 peer"


def test_an_unknown_future_version_is_reported_but_not_corroborated():
    """Nibble 6 (v5's compact frame) is still REPORTED — that is what widening the field
    bought — but no CRC is checked, so the report is uncorroborated.

    The consequence, stated so no reader mistakes the report for evidence: a random block lands in
    nibble 6 once in 16 (frame v9 took 10 and 11; v8 had 3 in 16), so the truthy fraction over noise
    is bounded near 0.06, not near zero. Nibbles 4, 5 and 7 (v4's, v5's and v7's layouts) are CRC-checked, so a random block with any is
    ``None``. Nibble 9 is version 8's compact deep DATA frame: its layout is known, so it parses,
    and without a session id to seed its CRC it is ``None``, the ordinary corrupted-frame verdict. A station may only act on this class after
    corroborating it across receptions, and that corroboration is not built (see
    :class:`VersionMismatch`).
    """
    for nibble in (6,):
        raw = bytearray(20)
        raw[0] = (nibble << 4) | 0x5
        bits = np.unpackbits(np.frombuffer(bytes(raw), dtype=np.uint8))
        out = Frame.from_bits(bits)
        assert isinstance(out, VersionMismatch), nibble
        assert out.seen == nibble and out.crc_ok is None

    for nibble in (9, 11):        # the compact layouts (v8's, ours): unseeded, the noise verdict
        raw = bytearray(20)
        raw[0] = (nibble << 4) | 0x5
        assert Frame.from_bits(np.unpackbits(np.frombuffer(bytes(raw), dtype=np.uint8))) is None

    for nibble in (4, 5, 7, 8, 10):   # v4/v5/v7/v8 (CRC-checked) and our own: noise is None
        raw = bytearray(20)
        raw[0] = (nibble << 4) | 0x5
        assert Frame.from_bits(np.unpackbits(np.frombuffer(bytes(raw), dtype=np.uint8))) is None

    # Nibbles 0..3 are not assignable — nothing that ever flew can carry them.
    for nibble in range(0, 4):
        raw = bytearray(20)
        raw[0] = (nibble << 4) | 0x5
        bits = np.unpackbits(np.frombuffer(bytes(raw), dtype=np.uint8))
        assert Frame.from_bits(bits) is None, nibble

    # And the noise fraction is what the docstring says it is.
    rng = np.random.default_rng(7)
    truthy = sum(1 for _ in range(4000)
                 if Frame.from_bits(rng.integers(0, 2, size=972)) is not None)
    assert 0.045 <= truthy / 4000 <= 0.08, truthy / 4000   # 1/16 = 0.0625 (nibble 6 alone since v9; v8 had 3/16)


def test_a_v3_frame_is_still_attributable():
    """The one corroborated class survives: a genuine v3 frame CRC-checks under v3's layout
    and is reported as ``seen=3, crc_ok=True`` (§3.2 step 2). Passes today; a pin.

    Its twin is the new rule: the same nibble range with a FAILING v3 CRC is now ``None``,
    because there the layout IS known and it did not check out.
    """
    out = Frame.from_bits(_bytes_to_bits(_v3_frame_bytes()))
    assert out == VersionMismatch(seen=3, ours=_VERSION, crc_ok=True)
    # Flip one payload bit: same nibble class, CRC now fails -> unattributable.
    broken = bytearray(_v3_frame_bytes())
    broken[9] ^= 0xFF
    assert Frame.from_bits(_bytes_to_bits(bytes(broken))) is None
