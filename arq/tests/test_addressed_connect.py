"""W-v5 item 4: destination addressing in CONNECT (the protocol since W-v5 B4; PROTOCOL.md §7).

The falsifier written before the build (`prd_wire_v5_2026-10-13.md`, 2026-10-17 Step 0): every valid
callsign of 3-12 characters round-trips the packing and the payload never exceeds v4's 18 B; a CONNECT
naming the responder establishes, one naming another callsign draws no CONNECT_ACK, one naming none
establishes as today. The session legs here are lossless protocol exchanges; protosim covers the matrix."""
from __future__ import annotations

import numpy as np
import pytest

from arq.frame import FrameType
from arq.turn import (ADDRESSED_PAYLOAD_LEN, CALLSIGN_MAX_LEN, CONNECT_ACK_MEASURED_LEN, CONNECT_ACK_PAYLOAD_LEN, TurnConfig,
                      TurnRole, TurnSession, callsign_crc16, pack_callsign, unpack_callsign)

MSG = b"addressed connect test payload " * 4
ALPHA = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/"


def test_every_callsign_round_trips_the_packing():
    rng = np.random.default_rng(4)
    calls = ["JA1CALL", "JA1CALL/1", "VK2/JA1ABC/P", "K1A", "9A1A", "Z" * 12, "/" * 12, "0" * 3]
    calls += ["".join(rng.choice(list(ALPHA), size=int(n))) for n in rng.integers(3, 13, 5000)]
    for c in calls:
        b = pack_callsign(c)
        assert len(b) == 8
        assert unpack_callsign(b) == c


def test_the_address_reserves_zero():
    assert callsign_crc16("") == 0
    assert all(callsign_crc16(c) != 0 for c in ("JA1CALL", "K1A", "JA2CALL"))
    assert callsign_crc16("ja1call") == callsign_crc16("JA1CALL")


def _pair(target, responder_call="JA2CALL", caller="JA1CALL"):
    cfg = TurnConfig()
    a = TurnSession(TurnRole.INITIATOR, data=MSG, session_id=9, config=cfg, compress=False,
                    callsign=caller, target=target)
    b = TurnSession(TurnRole.RESPONDER, session_id=9, config=cfg, callsign=responder_call)
    return a, b


def test_payload_is_thirteen_bytes_and_carries_both_fields():
    """Frame v9: the CONNECT's 13 bytes (no declared turnaround), the CONNECT_ACK's 16 with its three reserved measured
    bytes keyed 0xFF; the target CRC16 at bytes 3-4 in both."""
    a, b = _pair("JA2CALL")
    connect = a.start().frames[0]
    assert connect.type is FrameType.CONNECT
    assert len(connect.payload) == ADDRESSED_PAYLOAD_LEN == 13 <= 6 + CALLSIGN_MAX_LEN
    assert int.from_bytes(connect.payload[3:5], "big") == callsign_crc16("JA2CALL")
    ack = b.on_burst([connect], -5.0, 0.2).frames[0]
    assert ack.type is FrameType.CONNECT_ACK and len(ack.payload) == CONNECT_ACK_PAYLOAD_LEN == 16
    assert ack.payload[ADDRESSED_PAYLOAD_LEN:] == b"\xff" * CONNECT_ACK_MEASURED_LEN
    assert int.from_bytes(ack.payload[3:5], "big") == callsign_crc16("JA1CALL")
    assert b.peer_callsign == "JA1CALL"
    a.on_burst([ack], -5.0, 0.2)
    assert a.peer_callsign == "JA2CALL"


def _run(a, b, max_steps=200):
    act, rx, other = a.start(), b, a
    first_reply = None
    for _ in range(max_steps):
        if a.done and b.done:
            break
        act = rx.on_burst(list(act.frames), -5.0, 0.2)
        if first_reply is None and rx is b:
            first_reply = act
        rx, other = other, rx
    return first_reply


@pytest.mark.parametrize("target", ["JA2CALL", ""])
def test_a_connect_naming_the_responder_or_no_one_establishes(target):
    a, b = _pair(target)
    _run(a, b)
    assert b.received_data() == MSG and a.done
    assert a.connects_not_for_us == 0 and b.connects_not_for_us == 0


def test_a_connect_naming_another_station_draws_no_connect_ack():
    a, b = _pair("JA1ZZZ")
    reply = b.on_burst(a.start().frames, -5.0, 0.2)
    assert not any(f.type is FrameType.CONNECT_ACK for f in reply.frames)
    assert b.connects_not_for_us == 1 and b.received_data() == b""


def test_a_connect_ack_naming_another_caller_is_not_accepted():
    a, b = _pair("JA2CALL")
    other = TurnSession(TurnRole.INITIATOR, data=MSG, session_id=9,
                        config=TurnConfig(), callsign="JA1ZZZ", target="JA2CALL")
    ack = b.on_burst(other.start().frames, -5.0, 0.2).frames
    a.start()
    a.on_burst(ack, -5.0, 0.2)
    assert a.connects_not_for_us == 1 and a.peer_callsign == ""


def test_protocol_connect_payload_vector():
    """PROTOCOL.md §7, byte for byte (frame v9): N0CALL calling N1CALL, wire revision 0, capabilities 0x1F (bit 3 since A13, 2026-12-11; the example's
    calls changed from the author's and a third party's on 2026-12-08, O-pub)."""
    from arq.turn import TurnRole, TurnSession
    a = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=0x2A, callsign="N0CALL", target="N1CALL")
    assert a._connect_payload().hex(" ") == "00 1f ff 5c 28 00 00 00 00 3a 2b 1c 94"
