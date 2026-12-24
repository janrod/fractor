"""End-to-end message integrity (owner gate 2026-09-28, item 3(a)).

`docs/bench_results/integrity_2026-09-28.md`. The frame layer checks each frame with CRC-16;
before this gate nothing checked the MESSAGE, so a frame whose header survived and whose
payload did not passed at 2^-16 and its corrupt bytes were delivered every time it did
(`false_accept_2026-09-27.md`, session leg: 100 %). The stream now carries a CRC-32 trailer,
negotiated by `CAP_STREAM_CRC32`, and the receiver delivers a message whole or not at all.

The falsifiers these tests pin, written before the code (the doc lists them):

* I1 -- a CRC-valid DATA frame with a corrupted payload, injected into a live session, never
  reaches ``received_data()``; with the check withdrawn (the paired "before" arm) it does.
* I2 -- the check detects every single-bit error, every burst <= 32 bits and every 2- and
  3-bit pattern tried, over a message the size this link carries (the CRC-32 guarantees).
* I3 -- no correct transfer is lost to the check: clean and lossy sessions, a lost
  CONNECT_ACK, a corrupt FINAL chunk (repaired by the resend) all deliver bit-exact.
* I4 -- a peer without the capability interoperates exactly as before, and the pair says so.
"""

from __future__ import annotations

import zlib
from dataclasses import replace

import numpy as np
import pytest

from arq.compression import (STREAM_CRC_BYTES, StreamIntegrityError, open_stream,
                             seal_stream)
from arq.frame import Frame, FrameType
from arq.turn import (CAP_STREAM_CRC32, CAP_V4, DISCONNECT_REASON_INTEGRITY,
                      STREAM_INTEGRITY_ATTEMPTS, TurnConfig, TurnRole, TurnSession, TurnState)

MSG = bytes(np.random.default_rng(5).integers(0, 256, 1000, dtype=np.uint8))  # 10 chunks


def _pair(data=MSG, a_crc=True, b_crc=True, cfg=None):
    cfg = cfg or TurnConfig(max_burst_frames=4, adaptive_burst=False)
    return (TurnSession(TurnRole.INITIATOR, data=data, session_id=7, config=cfg,
                        compress=False, end_to_end_crc=a_crc),
            TurnSession(TurnRole.RESPONDER, session_id=7, config=cfg, end_to_end_crc=b_crc))


def _run(A, B, tamper=None, drop=None, max_steps=400):
    """Ping-pong; ``tamper(step, frame) -> Frame`` rewrites a frame in flight (CRC-valid by
    construction: a ``Frame`` object is what ``Frame.from_bits`` returns for a block whose
    CRC-16 checked), ``drop(step, i, frame) -> bool`` loses one."""
    act = A.start()
    tx, rx = A, B
    for step in range(max_steps):
        if A.done and B.done:
            break
        heard = []
        for i, f in enumerate(act.frames):
            if drop and drop(step, i, f):
                heard.append(None)
                continue
            if tamper:
                f = tamper(step, f)
            heard.append(f)
        act = rx.on_burst(heard, 10.0, 0.2)
        tx, rx = rx, tx
    return step


def _corrupt(f: Frame, byte: int = 3) -> Frame:
    pay = bytearray(f.payload)
    pay[byte % len(pay)] ^= 0x5A
    g = replace(f, payload=bytes(pay))
    # The wire round trip: the tampered frame is exactly what the parser returns for a block
    # whose header survived and whose payload did not -- CRC-16 recomputed over the new bytes.
    back = Frame.from_bits(g.to_bits(max(972, g.frame_bits)))
    assert isinstance(back, Frame) and back.payload == g.payload
    return back


# ---- the codec ------------------------------------------------------------------------------ #

def test_the_trailer_is_crc32_iso_hdlc_big_endian():
    """The standard check value: CRC-32/ISO-HDLC("123456789") = 0xCBF43926."""
    assert seal_stream(b"123456789") == b"123456789" + bytes.fromhex("cbf43926")
    assert open_stream(seal_stream(b"123456789")) == b"123456789"
    assert STREAM_CRC_BYTES == 4
    assert seal_stream(b"") == b"", "no message, no trailer"


def test_every_single_bit_error_is_detected():
    """I2: exhaustive over a 1000-byte message plus its trailer (8032 flips)."""
    sealed = bytearray(seal_stream(MSG))
    misses = 0
    for bit in range(len(sealed) * 8):
        sealed[bit // 8] ^= 1 << (bit % 8)
        try:
            open_stream(bytes(sealed))
            misses += 1
        except StreamIntegrityError:
            pass
        sealed[bit // 8] ^= 1 << (bit % 8)
    assert misses == 0


def test_every_burst_up_to_32_bits_is_detected():
    """I2: a burst of length L <= 32 (first and last bit set) at every start position of a
    100-byte message, a sampled pattern per (L, start)."""
    msg = MSG[:100]
    sealed = seal_stream(msg)
    n = len(sealed) * 8
    rng = np.random.default_rng(0)
    as_int = int.from_bytes(sealed, "big")
    misses = 0
    for length in range(1, 33):
        for start in range(0, n - length + 1):
            inner = int(rng.integers(0, 1 << max(0, length - 2))) if length > 2 else 0
            pat = (1 << (length - 1)) | (inner << 1) | 1 if length > 1 else 1
            bad = (as_int ^ (pat << (n - start - length))).to_bytes(len(sealed), "big")
            try:
                open_stream(bad)
                misses += 1
            except StreamIntegrityError:
                pass
    assert misses == 0


@pytest.mark.parametrize("weight", [2, 3])
def test_low_weight_errors_are_detected(weight):
    """I2: 20 000 random 2- and 3-bit patterns over a 1000-byte message (HD >= 4 there)."""
    sealed = bytearray(seal_stream(MSG))
    rng = np.random.default_rng(weight)
    n = len(sealed) * 8
    misses = 0
    for _ in range(20000):
        bits = rng.choice(n, weight, replace=False)
        bad = bytearray(sealed)
        for b in bits:
            bad[b // 8] ^= 1 << (b % 8)
        try:
            open_stream(bytes(bad))
            misses += 1
        except StreamIntegrityError:
            pass
    assert misses == 0


# ---- negotiation and interop ----------------------------------------------------------------- #

def test_both_ends_advertise_and_agree():
    assert CAP_V4 & CAP_STREAM_CRC32
    A, B = _pair()
    _run(A, B)
    assert A.stream_crc_agreed and B.stream_crc_agreed
    assert A.stream_crc_confirmed and B.stream_crc_confirmed
    assert A._stream == seal_stream(MSG), "the sender sealed what it chunked"
    assert B.received_data() == MSG and B.delivery_complete
    assert len(b"".join(B._rx_buf)) == len(MSG) + STREAM_CRC_BYTES


@pytest.mark.parametrize("a_crc,b_crc", [(True, False), (False, True), (False, False)])
def test_a_peer_without_the_capability_gets_the_old_stream(a_crc, b_crc):
    """I4: either end withdrawn -> neither seals nor verifies, the stream is byte-for-byte the
    pre-gate one, and both ends REPORT that the check is off rather than implying it."""
    A, B = _pair(a_crc=a_crc, b_crc=b_crc)
    _run(A, B)
    assert not A.stream_crc_agreed and not B.stream_crc_agreed
    assert A._stream == MSG
    assert B.received_data() == MSG and B.delivery_complete


def test_a_lost_connect_ack_does_not_split_the_two_ends():
    """I3: the initiator proceeds on any frame of the session when its CONNECT_ACK is lost, so
    it never hears the responder's capability byte. It must still seal, because the responder
    heard the CONNECT and verifies. (The first implementation sealed only on a HEARD byte and
    rejected a clean transfer here -- `test_turn.py`'s random-loss seed 11.)"""
    A, B = _pair()
    lost = {"n": 0, "connects": 0}

    def drop(step, i, f):
        # Every CONNECT_ACK is lost, and so is every CONNECT retry after the first: the
        # responder's recovery KEEPALIVE is then the first frame the initiator hears, and it
        # proceeds on it (the shape `test_turn.py`'s random-loss seed 11 took).
        if f.type is FrameType.CONNECT_ACK:
            lost["n"] += 1
            return True
        if f.type is FrameType.CONNECT:
            lost["connects"] += 1
            return lost["connects"] > 1
        return False
    _run(A, B, drop=drop)
    assert lost["n"] >= 1
    assert not A.stream_crc_confirmed and A.stream_crc_agreed, "presumed, not heard"
    assert B.received_data() == MSG and B.integrity_rejections == 0


@pytest.mark.parametrize("seed", range(16))
@pytest.mark.parametrize("loss", [0.3, 0.5])
def test_lossy_transfers_still_deliver_bit_exact(seed, loss):
    """I3 on the protocol's own random-loss grid: the check never rejects a clean message."""
    rng = np.random.default_rng(seed)
    A, B = _pair(cfg=TurnConfig())
    _run(A, B, drop=lambda s, i, f: rng.random() < loss, max_steps=600)
    assert B.integrity_rejections == 0
    assert B.received_data() in (MSG, b""), "delivered bytes are the message or nothing"
    if B.delivery_complete:
        assert B.received_data() == MSG


# ---- the gate's case: a corrupt payload behind a valid header --------------------------------- #

def _first_data(step, f, state, which):
    if f.type is FrameType.DATA and not state["done"] and which(f):
        state["done"] = True
        return _corrupt(f)
    return f


def test_a_corrupt_payload_with_a_valid_header_is_never_delivered():
    """I1, the gate's own case. A mid-message DATA frame arrives CRC-valid with its payload
    corrupted. It is committed (nothing can tell yet), the message completes, the CRC-32 over
    the whole stream fails twice, and the receiver aborts: nothing is delivered, and the
    SENDER learns it -- a give-up, not a success -- from the DISCONNECT's reason byte."""
    A, B = _pair()
    state = {"done": False}
    _run(A, B, tamper=lambda s, f: _first_data(s, f, state, lambda g: g.seq > 0 and not g.stream_complete))
    assert state["done"]
    assert B.received_data() == b""
    assert not B.delivery_complete
    assert B.integrity_failed and B.integrity_rejections == STREAM_INTEGRITY_ATTEMPTS
    assert A.peer_integrity_abort and A.gave_up, "the sender must not report a delivery"
    assert A.done and B.done


def test_the_same_corruption_is_delivered_without_the_check():
    """I1's paired "before" arm: the identical tamper with the check withdrawn at both ends is
    delivered, corrupt, as a complete message -- the 100 % row of false_accept_2026-09-27."""
    A, B = _pair(a_crc=False, b_crc=False)
    state = {"done": False}
    _run(A, B, tamper=lambda s, f: _first_data(s, f, state, lambda g: g.seq > 0 and not g.stream_complete))
    got = B.received_data()
    assert B.delivery_complete and len(got) == len(MSG) and got != MSG
    assert not A.gave_up


def test_a_corrupt_final_chunk_is_repaired_by_the_resend():
    """The first failure rejects the completing frame uncommitted, so the cumulative ack asks
    for it again; if the corruption was in that frame the clean resend completes the message."""
    A, B = _pair()
    state = {"done": False}
    _run(A, B, tamper=lambda s, f: _first_data(s, f, state, lambda g: g.stream_complete))
    assert state["done"]
    assert B.received_data() == MSG and B.delivery_complete
    assert B.integrity_rejections == 1 and not B.integrity_failed
    assert not A.gave_up


def test_a_corrupt_final_chunk_held_past_a_hole_is_rejected_on_drain():
    """The completion can commit through `_drain_ooo` (held past a hole); the check runs there
    too. Lose seq 0 once and corrupt the completing frame the first time it flies."""
    A, B = _pair(data=MSG[:300])                        # 3 chunks + trailer -> 4 frames, one burst
    state = {"done": False, "lost": False}

    def drop(step, i, f):
        if f.type is FrameType.DATA and f.seq == 0 and not state["lost"]:
            state["lost"] = True
            return True
        return False
    _run(A, B, drop=drop,
         tamper=lambda s, f: _first_data(s, f, state, lambda g: g.stream_complete))
    assert state["lost"] and state["done"]
    assert B.received_data() == MSG[:300]
    assert B.integrity_rejections == 1


def test_an_integrity_reason_on_a_finished_transfer_is_not_a_give_up():
    """The reason byte counts only while our data is undelivered, so a stray one cannot turn a
    completed transfer into a failure."""
    A, B = _pair()
    _run(A, B)
    assert not A.gave_up and A.pending == 0
    A.state = TurnState.SENDING
    A.on_burst([Frame(type=FrameType.DISCONNECT, session_id=7, end_of_turn=True,
                      payload=bytes([DISCONNECT_REASON_INTEGRITY]))])
    assert not A.gave_up and not A.peer_integrity_abort


# ---- the check covers the DELIVERED message, not the wire stream ------------------------------ #

_TEXT = (b"Field day report from the coastal site. Conditions were marginal through the "
         b"morning with heavy QSB on twenty metres, improving after local noon. ") * 8


def test_a_compressed_stream_is_sealed_over_the_plaintext():
    from arq.compression import compress
    A = TurnSession(TurnRole.INITIATOR, data=_TEXT, session_id=7)
    assert A._compressed
    assert A._stream == compress(_TEXT) + zlib.crc32(_TEXT).to_bytes(4, "big")
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    _run(A, B)
    assert B.received_data() == _TEXT and B.delivery_complete


def test_a_stream_that_does_not_decompress_fails_the_check():
    from arq.compression import compress, decompress
    with pytest.raises(StreamIntegrityError):
        open_stream(b"\x01not-deflate" + zlib.crc32(_TEXT).to_bytes(4, "big"), decompress)
    ok = compress(_TEXT) + zlib.crc32(_TEXT).to_bytes(4, "big")
    assert open_stream(ok, decompress) == _TEXT


def test_a_corrupt_compressed_frame_is_never_delivered():
    """I1 on the compressed path: the corruption may break decompression or change the text;
    either way nothing corrupt is delivered and the sender is told."""
    words = [b"report", b"field", b"marginal", b"QSB", b"twenty", b"metres", b"noon",
             b"contacts", b"Pacific", b"vertical", b"ground", b"seawater", b"logged"]
    rng = np.random.default_rng(4)
    prose = b" ".join(words[int(i)] for i in rng.integers(0, len(words), 400))
    A = TurnSession(TurnRole.INITIATOR, data=prose, session_id=7,
                    config=TurnConfig(max_burst_frames=4, adaptive_burst=False))
    B = TurnSession(TurnRole.RESPONDER, session_id=7,
                    config=TurnConfig(max_burst_frames=4, adaptive_burst=False))
    assert len(A._tx_queue) >= 3
    state = {"done": False}
    _run(A, B, tamper=lambda s, f: _first_data(s, f, state, lambda g: g.seq == 0))
    assert state["done"]
    assert A._compressed
    assert B.received_data() == b"" and B.integrity_failed and A.gave_up
