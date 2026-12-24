"""The short robust CONNECT / CONNECT_ACK (4b, `docs/reference/prd_compact_connect_2026-11-29.md`).

The form re-encodes the v9 payload losslessly into rung 7's 96-bit block, the target in the CRC seed. These pin the
lossless claim against the 232-bit form's own parse, the address checks, the fit rule, a wire vector, the link's choice
of geometry and the noise false-accept bound the PRD's S7 registers.
"""
from __future__ import annotations

import numpy as np
import pytest

from arq.frame import (COMPACT_K, SNR_UNKNOWN, ConnectAddress, Frame, FrameType, callsign_crc16, pack_callsign,
                       quantize_snr)
from arq.link import (_ROBUST_CONNECT_BITS, _SHORT_CONTROL_BITS, _SHORT_CONTROL_RUNG, AdaptiveLink,
                      _robust_ctl_class_matches)

CALLER, CALLEE = "JA1CALL", "JA2CALL"


def _connect(call=CALLER, target=CALLEE, sid=0x42, caps=0x9F, rev=0, doppler=0xFF, snr_q=SNR_UNKNOWN):
    p = bytes([rev, caps, doppler]) + callsign_crc16(target).to_bytes(2, "big") + pack_callsign(call)
    return Frame(type=FrameType.CONNECT, session_id=sid, snr_q=snr_q, end_of_turn=True, burst_len=1, payload=p)


def _ack(callee=CALLEE, caller=CALLER, sid=0x42, caps=0x9F, snr_q=None, rung=7, count=2, tier=1, measured=b"\xff" * 3):
    p = (bytes([0, caps, 0xFF]) + callsign_crc16(caller).to_bytes(2, "big") + pack_callsign(callee) + measured)
    return Frame(type=FrameType.CONNECT_ACK, session_id=sid, snr_q=quantize_snr(3.5) if snr_q is None else snr_q,
                 cmd_rung=rung, cmd_count=count, cmd_tier=tier, end_of_turn=True, burst_len=1, payload=p)


def _wire_fields(f: Frame) -> tuple:
    """What the session reads off a CONNECT / CONNECT_ACK (rate_idx is the decoded rung on both forms)."""
    return (f.type, f.session_id, f.snr_q, f.cmd_rung, f.cmd_count, f.cmd_tier, f.seq, f.ack_seq, f.burst_len,
            f.end_of_turn, f.more_fragments, f.compressed, f.more_queued, f.stream_complete, f.payload)


@pytest.mark.parametrize("make,addr", [
    (_connect, ConnectAddress.of(CALLEE)),
    (_ack, ConnectAddress.of(CALLER, CALLEE)),
])
def test_short_form_parses_as_the_232_bit_form_does(make, addr):
    f = make()
    assert f.short_connect_fits()
    full = Frame.from_bits(f.to_bits(_ROBUST_CONNECT_BITS))
    short = Frame.from_bits(f.to_short_connect_bits(), address=addr)
    assert isinstance(short, Frame) and short.short_form and not short.compact
    assert _wire_fields(short) == _wire_fields(full)


def test_a_call_to_anyone_is_heard_by_any_station():
    f = _connect(target="")
    got = Frame.from_bits(f.to_short_connect_bits(), address=ConnectAddress.of("W1AW"))
    assert isinstance(got, Frame) and got.payload[3:5] == b"\x00\x00"


@pytest.mark.parametrize("addr", [ConnectAddress.of("JA7TTU"), None])
def test_a_call_to_another_station_or_without_an_address_parses_as_nothing(addr):
    assert Frame.from_bits(_connect().to_short_connect_bits(), address=addr) is None


@pytest.mark.parametrize("addr", [ConnectAddress.of(CALLER, "JA7TTU"), ConnectAddress.of("JL1EFY", CALLEE),
                                  ConnectAddress.of(CALLER)])
def test_an_answer_parses_only_at_the_caller_from_the_station_it_named(addr):
    assert Frame.from_bits(_ack().to_short_connect_bits(), address=addr) is None


@pytest.mark.parametrize("frame", [
    _connect(call="VP2E/JA1ABC"),          # 11 characters
    _connect(call="K1"),                   # under 3
    _connect(doppler=12),                  # a declared Doppler operand
    _connect(rev=16),                      # a revision the nibble cannot hold
    _connect(snr_q=quantize_snr(4.0)),     # a call carrying a measurement
    _ack(caller=""),                       # an answer to an unaddressed call
    _ack(measured=b"\x10\xff\xff"),        # a measured byte filled
])
def test_what_the_short_form_cannot_hold_rides_the_232_bit_block(frame):
    assert not frame.short_connect_fits()
    with pytest.raises(ValueError):
        frame.to_short_connect_bits()


def test_the_wire_vector():
    """Frozen: version 11, CONNECT, session 0x42, caps 0x9F, revision 0, JA1CALL, seeded by JA2CALL's CRC. Re-cut
    2026-12-13 night from the owner's calls to placeholders (no code change: the old vectors held on the old calls)."""
    raw = np.packbits(_connect().to_short_connect_bits().astype(np.uint8)).tobytes()
    assert raw.hex() == VECTOR_CONNECT
    raw = np.packbits(_ack().to_short_connect_bits().astype(np.uint8)).tobytes()
    assert raw.hex() == VECTOR_ACK


VECTOR_CONNECT = "b0853e000008a26641b8ea0b"
VECTOR_ACK = "b2853e01dd2000000000ddd2"


def test_noise_rarely_passes_the_short_form_s7():
    """S7's structure leg: before the CRC, a uniform block passes version, type and a canonical callsign about 2^-8 of
    the time (the CRC then 2^-15 for two seeds); no uniform block in 2e5 parses."""
    rng = np.random.default_rng(7)
    addr = ConnectAddress.of(CALLEE, CALLER)
    blocks = rng.integers(0, 2, size=(200_000, COMPACT_K))
    blocks[:, :4] = (1, 0, 1, 1)                      # the compact nibble, so every block reaches the short parser
    assert sum(isinstance(Frame.from_bits(b, address=addr), Frame) for b in blocks) == 0


def test_the_class_rule_admits_a_connect_in_96_bits_only_in_the_short_form():
    assert _robust_ctl_class_matches(FrameType.CONNECT, _SHORT_CONTROL_BITS, short_form=True)
    assert not _robust_ctl_class_matches(FrameType.CONNECT, _SHORT_CONTROL_BITS)
    assert _robust_ctl_class_matches(FrameType.CONNECT, _ROBUST_CONNECT_BITS)
    assert not _robust_ctl_class_matches(FrameType.KEEPALIVE, _SHORT_CONTROL_BITS, short_form=True)


def test_rung_7_carries_the_short_form_where_it_fits():
    short = AdaptiveLink._short_form_geom((_SHORT_CONTROL_RUNG, _ROBUST_CONNECT_BITS), _connect())
    assert short == (_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS)
    full = AdaptiveLink._short_form_geom((_SHORT_CONTROL_RUNG, _ROBUST_CONNECT_BITS), _connect(call="VP2E/JA1ABC"))
    assert full == (_SHORT_CONTROL_RUNG, _ROBUST_CONNECT_BITS)
    # an answer to a short call that does not fit falls back to rung 7's 232-bit block, not the 96-bit one heard
    assert AdaptiveLink._short_form_geom((_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS), _ack(caller="")) == \
        (_SHORT_CONTROL_RUNG, _ROBUST_CONNECT_BITS)
    assert AdaptiveLink._short_form_geom((5, _ROBUST_CONNECT_BITS), _connect()) == (5, _ROBUST_CONNECT_BITS)


def test_an_answer_to_a_call_to_anyone_rides_the_232_bit_block():
    """Found by the PRD's S1 on stack-sim (2026-11-29, `wgnm9`, 0 of 5 first calls): a caller that named no one cannot
    rebuild the callee's callsign or check the seed, so the callee answers such a call in the 232-bit block."""
    link = AdaptiveLink.__new__(AdaptiveLink)
    link._connect_rx_geom = (_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS)
    link._connect_rx_named = False
    assert link._robust_control_target(FrameType.CONNECT_ACK, _ack()) == (_SHORT_CONTROL_RUNG, _ROBUST_CONNECT_BITS)
    link._connect_rx_named = True
    assert link._robust_control_target(FrameType.CONNECT_ACK, _ack()) == (_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS)
