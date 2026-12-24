"""O5-2 stream sessions (owner 2026-10-23, ARDOP/VARA ARQ's model): a session that carries a host's byte
stream both ways, hands records up as they verify, and closes on a host's request or an idle timeout.

The baseline copied is the incumbents' ARQ byte stream (VARA and ARDOP present one to Pat). The record
framing (magic, length, bytes, CRC-32 per host write) keeps the end-to-end check of 2026-09-28 per write.
"""
from __future__ import annotations

import zlib

import pytest

from arq.frame import FrameType
from arq.turn import STREAM_RECORD_MAGIC, TurnRole, TurnSession, TurnState, _stream_record

MSG = bytes(range(256)) * 12


def _pair(**kw):
    a = TurnSession(TurnRole.INITIATOR, session_id=9, callsign="JA1CALL", target="JA2CALL", stream=True, **kw)
    b = TurnSession(TurnRole.RESPONDER, session_id=9, callsign="JA2CALL", stream=True, **kw)
    return a, b


def _run(a, b, host, drop=lambda step, frames: False, steps=400, k_at=None):
    """Alternate turns between the two sessions; ``host(step, a, b)`` reacts to received bytes.
    ``drop`` loses a burst; ``k_at`` = {step: k} re-cuts both ends' block size mid-stream."""
    act = a.start()
    cur = b
    got = {id(a): b"", id(b): b""}
    for step in range(steps):
        if k_at and step in k_at:
            for s in (a, b):
                s.rechunk(k_at[step])
        if act.done or (not act.frames and act.listen_s is None):
            break
        frames = [] if drop(step, act.frames) else act.frames
        act = cur.on_burst(frames, 10.0, 0.1) if frames else cur._on_timeout()
        for s in (a, b):
            got[id(s)] += s.take_received()
        host(step, a, b, got[id(a)], got[id(b)])
        if a.state is TurnState.DONE and b.state in (TurnState.LINGER, TurnState.DONE):
            break
        cur = a if cur is b else b
    return got[id(a)], got[id(b)]


def _b2f(a, b, msg=MSG):
    """A B2F-shaped host exchange: handshake each way, a message, FQ, close."""
    state = {"pq": False, "fc": False, "fq": False}
    a.append(b"[PAT-0.15-B2FHM$]\r;FW: JA1CALL\r")

    def host(step, a_, b_, got_a, got_b):
        if b"[PAT" in got_b and not state["pq"]:
            state["pq"] = True
            b_.append(b"[WL2K-5.0-B2FHM$]\r;PQ: 1234\rFF\r")
        if b"FF\r" in got_a and not state["fc"]:
            state["fc"] = True
            a_.append(b"FC EM 12345 3000 3000 0\rF> 00\r" + msg)
        if msg in got_b and not state["fq"]:
            state["fq"] = True
            b_.append(b"FQ\r")
        if b"FQ\r" in got_a:
            a_.request_close()
    return host


def test_a_b2f_shaped_exchange_completes_bit_exact_and_closes():
    a, b = _pair()
    got_a, got_b = _run(a, b, _b2f(a, b))
    assert MSG in got_b and got_a == b"[WL2K-5.0-B2FHM$]\r;PQ: 1234\rFF\rFQ\r"
    assert a.state is TurnState.DONE and b.state in (TurnState.LINGER, TurnState.DONE)


def test_a_session_stays_open_until_a_host_closes_it():
    a, b = _pair()
    a.append(b"hello")
    act, cur = a.start(), b
    for _ in range(40):                      # nobody closes: KEEPALIVEs, never a DISCONNECT
        act = cur.on_burst(act.frames, 10.0, 0.1)
        assert all(f.type is not FrameType.DISCONNECT for f in act.frames)
        cur = a if cur is b else b
    assert b.take_received() == b"hello"
    assert a.state is not TurnState.DONE


def test_lost_bursts_and_a_mid_stream_recut_still_deliver_bit_exact():
    a, b = _pair()
    lost = {3, 7, 8, 15}
    _ga, got_b = _run(a, b, _b2f(a, b), drop=lambda step, fr: step in lost, k_at={9: 1458, 20: 972})
    assert MSG in got_b


def test_a_write_landing_on_a_short_chunk_already_on_air_is_recut_not_lost():
    a, b = _pair()
    a.append(b"x")                           # a 1-byte record: one short chunk
    act = a.start()
    act = b.on_burst(act.frames, 10.0, 0.1)  # CONNECT -> CONNECT_ACK
    act = a.on_burst(act.frames, 10.0, 0.1)  # the short chunk goes on air
    assert any(f.type is FrameType.DATA for f in act.frames)
    a.append(b"second write")                # lands while that chunk is in flight
    acts = act
    for _ in range(10):
        acts = b.on_burst(acts.frames, 10.0, 0.1)
        acts = a.on_burst(acts.frames, 10.0, 0.1)
    assert b.take_received() == b"x" + b"second write"


def test_records_are_magic_length_bytes_crc32():
    rec = _stream_record(b"abc")
    assert rec[0] == STREAM_RECORD_MAGIC and rec[1:3] == (3).to_bytes(2, "big") and rec[3:6] == b"abc"
    assert rec[6:] == zlib.crc32(b"abc").to_bytes(4, "big")
    big = _stream_record(bytes(70000))
    assert big.count(bytes([STREAM_RECORD_MAGIC])) >= 2   # split at 65535


def test_a_corrupt_record_gives_the_stream_up():
    _a, b = _pair()
    b._rx_buf = [bytes([STREAM_RECORD_MAGIC]) + (3).to_bytes(2, "big") + b"abc" + bytes(4)]
    b._parse_records()
    assert b.integrity_failed and b.take_received() == b""


def test_the_idle_timeout_closes_a_quiet_session():
    t = [0.0]
    a, b = _pair(idle_close_s=60.0)
    for s in (a, b):
        s.clock = lambda: t[0]
    a.append(b"one line")
    act, cur = a.start(), b
    for _ in range(60):
        t[0] += 5.0
        act = cur.on_burst(act.frames, 10.0, 0.1)
        if act.done or any(f.type is FrameType.DISCONNECT for f in act.frames):
            break
        cur = a if cur is b else b
    assert any(f.type is FrameType.DISCONNECT for f in act.frames)


def test_append_needs_a_stream_session():
    s = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=9)
    with pytest.raises(RuntimeError):
        s.append(b"y")


def test_a_block_change_with_nothing_queued_does_not_skip_sequence_numbers():
    """Liveness fuzzer, 2026-10-24: a stream session's rung moved to a different block size while its
    queue was empty (between host writes); the next append numbered its chunks from 14 where the
    receiver expected 4, and the session stalled with both ends keying KEEPALIVEs."""
    a, b = _pair(k=972)
    a.append(bytes(range(256)) * 2)                    # several chunks at k=972
    got = {"b": b""}

    def host(step, a_, b_, got_a, got_b):
        got["b"] = got_b
        if step == 12:
            a_.rechunk(3888)                           # the queue is empty by now: a block change
        if step == 14:
            a_.append(bytes(range(256)) * 6)           # the next host write, cut at the new size
        if step == 30:
            a_.rechunk(972)
        if step == 32:
            a_.append(b"FQ\r")
    _run(a, b, host, steps=120)
    want = _stream_record(bytes(range(256)) * 2) + _stream_record(bytes(range(256)) * 6) + _stream_record(b"FQ\r")
    assert got["b"] == bytes(range(256)) * 2 + bytes(range(256)) * 6 + b"FQ\r", (len(got["b"]), len(want))


def test_a_desynchronised_stream_ends_instead_of_live_locking():
    """Bench 2026-10-24: chunks numbered past ones never sent sat in the receiver's SACK window, the
    sender suppressed all of them, and both ends exchanged KEEPALIVEs for 14 min. Whatever produced
    it, that state cannot recover by retransmission, so the session must end (the host sees it close).
    Under byte offsets the same disagreement is a sender whose positions skip bytes it never sent."""
    a, b = _pair(k=972)
    a.append(bytes(range(256)))
    state = {"skewed": False}

    def host(step, a_, b_, got_a, got_b):
        if got_b and not state["skewed"] and not a_._tx_queue:
            state["skewed"] = True
            # The misnumbering, in bytes: the next epoch starts 300 bytes past anything the receiver can get.
            a_._epoch_start_idx = a_._final_chunk_idx + 1
            a_._stream += bytes(300)
            a_._epoch_start_byte = len(a_._stream)
            a_.append(bytes(range(200)))
    _run(a, b, host, steps=200)
    assert state["skewed"]
    assert a.desyncs == 1
    assert a.state is TurnState.DONE and b.state in (TurnState.LINGER, TurnState.DONE)


def test_a_sack_suppression_is_reread_when_nothing_is_in_flight():
    """With every queued chunk SACK-held the burst is a KEEPALIVE and nothing is in flight; the next
    ack must still be read, so a peer that dropped its held frames gets them again."""
    a, b = _pair(k=972)
    a.append(bytes(range(256)) * 3)
    act = a.start()
    act = b.on_burst(act.frames, 10.0, 0.1)            # CONNECT_ACK
    act = a.on_burst(act.frames, 10.0, 0.1)            # a's DATA burst
    burst = [f for f in act.frames]
    act = b.on_burst(burst[1:], 10.0, 0.1)             # the first frame lost: b holds the rest
    held_ack = act.frames
    a.on_burst(held_ack, 10.0, 0.1)
    assert a._sack_held
    a._sent = []                                       # a KEEPALIVE turn: nothing in flight
    b._rx_ooo.clear()                                  # b dropped its held frames (a rate change)
    act = b._send_turn()
    a.on_burst(act.frames, 10.0, 0.1)
    assert not a._sack_held, "the suppression was not re-read from the new ack"


def test_the_liveness_fuzzer_completes_a_known_good_exchange():
    """The instrument's own known-good input (`arq.protosim.run_stream_one`, `sim`): a clean +12 dB
    channel carries the B2F exchange to its close, both ways intact, with no long quiet stretch."""
    from arq import protosim as ps
    sc = next(s for s in ps.default_scenarios() if s.name == "static+12")
    r = ps.run_stream_one(sc, 1, msg_bytes=370)
    assert r["completed"] and r["integrity"] and not r["exception"], r
    assert r["max_stall_s"] < 60.0, r


def test_an_idle_turn_carries_bytes_the_host_wrote_after_it_was_built():
    """O5-buf (bench 2026-10-23): the next key-down was built as a KEEPALIVE before Pat's writes were
    appended, so each 889-byte window waited a KEEPALIVE round trip; `refill_idle` sends them now."""
    a, b = _pair(k=972)
    act = a.start()
    act = b.on_burst(act.frames, 10.0, 0.1)            # CONNECT_ACK
    act = a.on_burst(act.frames, 10.0, 0.1)            # nothing queued: an idle KEEPALIVE
    assert [f.type for f in act.frames] == [FrameType.KEEPALIVE] and a.refill_idle_candidate(act)
    a.append(b"FC EM 12345 3000 3000 0\r")
    refilled = a.refill_idle(act)
    # v8 (the turn layer's rule 3): a station that said its queue was empty and has never keyed data announces its
    # first data a turn ahead, since the peer's window is priced for a control reply; once per session.
    assert [f.type for f in refilled.frames] == [FrameType.KEEPALIVE] and refilled.frames[0].more_queued
    act = a.on_burst(b.on_burst(refilled.frames, 10.0, 0.1).frames, 10.0, 0.1)
    assert act.frames and all(f.type is FrameType.DATA for f in act.frames)
    b.on_burst(act.frames, 10.0, 0.1)
    assert b.take_received() == b"FC EM 12345 3000 3000 0\r"


def test_a_recovery_or_detected_ack_keepalive_is_never_refilled():
    a, b = _pair(k=972)
    act = a.start()
    act = b.on_burst(act.frames, 10.0, 0.1)
    act = a.on_burst(act.frames, 10.0, 0.1)
    a.append(b"x" * 50)
    robust = act.frames[0]
    robust.robust = True                                # a recovery / probe KEEPALIVE rides the anchor
    assert a.refill_idle(act) is act
    robust.robust = False
    robust.detected_ack = 1                             # the peer's detector is armed for this one
    assert a.refill_idle(act) is act


def test_a_sender_living_on_detected_acks_solicits_the_full_report_it_never_got():
    """Liveness fuzzer, -15 dB (2026-10-24): the peer's forced full report was lost where its detected
    ACKs were not; a sender with new data never times out into robust recovery, so nothing retired and
    the session gave up while delivering. After `detected_ack_full_every` detected ACKs without a full
    one, the next turn is a robust KEEPALIVE that draws the full report on the anchor."""
    from arq.turn import DetectedAckRx
    a, b = _pair(k=972, detected_ack=True)
    a.append(bytes(range(256)) * 40)                     # ~10 kB: enough for every round below
    act = a.start()
    act = b.on_burst(act.frames, 10.0, 0.1)
    act = a.on_burst(act.frames, 10.0, 0.1)               # first DATA burst, with a full ack behind it
    for _ in range(a.cfg.detected_ack_full_every):
        assert any(f.type is FrameType.DATA for f in act.frames)
        code = a.dack_code(a._dack_tag(a._inflight_end), a.DACK_HOLD)
        act = a.on_burst([DetectedAckRx(code)], 10.0, 0.1)
    assert a._provisional and a._dack_rx_since_full >= a.cfg.detected_ack_full_every
    assert [f.type for f in act.frames] == [FrameType.KEEPALIVE] and act.frames[0].robust
    assert a.full_report_probes == 1


def test_a_host_write_is_split_into_records_of_at_most_128_bytes():
    """Owner 2026-10-25: a record reaches the host only whole; capped, delivery moves chunk by chunk."""
    import zlib
    rec = _stream_record(bytes(range(256)) + b"x" * 44)
    parts, i = [], 0
    while i < len(rec):
        assert rec[i] == STREAM_RECORD_MAGIC
        n = int.from_bytes(rec[i + 1:i + 3], "big")
        assert n <= 128
        body = rec[i + 3:i + 3 + n]
        assert zlib.crc32(body).to_bytes(4, "big") == rec[i + 3 + n:i + 7 + n]
        parts.append(body)
        i += 7 + n
    assert b"".join(parts) == bytes(range(256)) + b"x" * 44 and len(parts) == 3


def test_a_session_talking_without_progress_ends_through_a_disconnect():
    """Owner 2026-10-25: the bench's live-lock kept both ends answering, so no silent-window budget fired.
    With data outstanding and no forward progress for `talk_no_progress_s`, the session ends itself."""
    a, b = _pair(k=972)
    now = [0.0]
    for s in (a, b):
        s.clock = lambda: now[0]
    a.append(bytes(range(256)) * 4)
    act = a.start()
    act = b.on_burst(act.frames, 10.0, 0.1)
    act = a.on_burst(act.frames, 10.0, 0.1)            # in session, DATA in flight; progress stamped
    keepalive = b._send_turn() if not b._tx_queue else None
    now[0] = a.cfg.talk_no_progress_s - 1.0
    a._sent = []
    held = a.on_burst(keepalive.frames, 10.0, 0.1)      # the peer answers, nothing retires
    assert a.talk_watchdog_ends == 0
    now[0] = a.cfg.talk_no_progress_s + 1.0
    out = a.on_burst(keepalive.frames, 10.0, 0.1)
    assert a.talk_watchdog_ends == 1 and a.gave_up
    assert [f.type for f in out.frames] == [FrameType.DISCONNECT]
