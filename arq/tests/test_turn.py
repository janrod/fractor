"""Tests for the burst-mode turn protocol (docs/reference/prd_turn_protocol.md M2).

The gate for M2 is adversarial, not happy-path: the protocol exists because a *field*
session failed to close, so these tests are built around the ways a half-duplex link goes
wrong — a lost handoff, a lost final acknowledgement, one-directional loss, and the two
stations trying to seize the channel at the same moment.

Two properties must hold for every one of them, and they are the whole point of the module:
**no reachable deadlock** and **bounded retransmission**.
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame, FrameType, dequantize_snr
from arq.compression import seal_stream
from arq.turn import (ADDRESSED_PAYLOAD_LEN, CONNECT_ACK_PAYLOAD_LEN, WIRE_REVISION, TurnAction, TurnConfig, TurnRole,
                      TurnSession, TurnState)

MSG = b"CQ DE FRACTOR BURST MODE " * 12   # ~300 B -> several chunks

# One anchor (k=972) payload chunk. Derived from the frame format so a header-size change
# (e.g. the v3->v4 +1 byte, 111->110 B) reshuffles chunk boundaries in one place, not in
# every "* 111" literal that pins a chunk COUNT. `CLAUDE.md`: one number, one home.
CHUNK = Frame.max_payload_bytes(972)


def _pair(data=MSG, cfg=None, sid=7, compress=False):
    """A session pair. ``compress`` defaults **off** here on purpose.

    Most tests in this file pin a chunk COUNT ("~9 chunks at 111 B") to exercise burst
    structure, selective repeat or sequence wrap. Their payloads are deliberately
    repetitive, so compression collapses them to one or two frames and the test stops
    measuring what it was written to measure. The compression tests at the bottom of this
    file turn it on explicitly.
    """
    cfg = cfg or TurnConfig()
    return (TurnSession(TurnRole.INITIATOR, data=data, session_id=sid, config=cfg,
                        compress=compress),
            TurnSession(TurnRole.RESPONDER, session_id=sid, config=cfg))


def run(A, B, drop=None, max_steps=400, snr=-10.0, dop=0.2):
    """Ping-pong two stations. ``drop(step, frame_index, frame) -> bool`` loses a frame.

    An empty burst reaches the peer as an empty ``heard`` list, which is exactly what a
    listen window that expired with nothing looks like — so timeouts are modelled, not
    special-cased.
    """
    act = A.start()
    tx, rx = A, B
    steps = 0
    while steps < max_steps:
        steps += 1
        if A.done and B.done:
            break
        heard = []
        for i, f in enumerate(act.frames):
            heard.append(None if (drop and drop(steps, i, f)) else f)
        act = rx.on_burst(heard, snr, dop)
        tx, rx = rx, tx
    return steps


# --------------------------------------------------------------------------- #
# Baseline
# --------------------------------------------------------------------------- #

def test_clean_session_delivers_and_closes():
    A, B = _pair()
    run(A, B)
    assert B.received_data() == MSG
    assert A.done
    assert A.retransmits == 0


def test_burst_amortises_turnaround():
    """The point of the protocol: many frames per key-down, not one.

    Stop-and-wait spends one turnaround per frame; a burst spends one per burst, which is
    where the measured goodput gain comes from. Exactly one frame carries the handoff.
    """
    # Pin the burst size rather than relying on the default: this test is about the burst
    # STRUCTURE, so it must not change meaning when the measured default does.
    cfg = TurnConfig(max_burst_frames=4, adaptive_burst=False)
    A, B = _pair(data=b"x" * 900, cfg=cfg)     # ~9 chunks at 111 B -> more than one burst
    connect = A.start()                        # CONNECT
    connect_ack = B.on_burst(connect.frames)   # CONNECT_ACK
    first_data = A.on_burst(connect_ack.frames)

    data_frames = [f for f in first_data.frames if f.type is FrameType.DATA]
    assert len(data_frames) > 1, "a burst must carry more than one frame"
    assert data_frames[-1].end_of_turn, "the last frame of a burst is the handoff"
    assert not any(f.end_of_turn for f in data_frames[:-1]), "only the last frame hands off"
    assert data_frames[-1].more_queued, "more data remains, and the peer is told so"


# --------------------------------------------------------------------------- #
# The field failure: a lost final acknowledgement must not storm
# --------------------------------------------------------------------------- #

def test_lost_final_ack_closes_bounded_not_storming():
    """The 400 m field failure, as a passing test.

    The message is delivered and the responder answers, but every acknowledgement of the
    teardown is lost. The initiator must stop within its retry budget rather than
    retransmitting into a channel nobody is listening to.
    """
    A, B = _pair()

    def drop(step, i, f):
        return f.type is FrameType.ACK      # every teardown ack vanishes

    steps = run(A, B, drop=drop)
    assert B.received_data() == MSG, "data still delivers"
    assert A.done, "the initiator must terminate, not spin"
    assert A.tx_frames < 60, f"unbounded retransmission: {A.tx_frames} frames"
    assert steps < 400


def test_duplicate_disconnect_is_reanswered_during_linger():
    """ARDOP's rule: after tearing down, re-answer a duplicate DISCONNECT on the old id."""
    A, B = _pair(data=b"short")
    run(A, B)
    assert B.state.name in ("LINGER", "DONE")
    if B.state.name == "LINGER":
        dup = Frame(type=FrameType.DISCONNECT, session_id=B.session_id, end_of_turn=True)
        act = B.on_burst([dup])
        assert act.frames and act.frames[0].type is FrameType.ACK


def test_linger_is_bounded():
    """Linger must expire, or a station never goes quiet."""
    A, B = _pair(data=b"short")
    run(A, B)
    for _ in range(TurnConfig().linger_turns + 2):
        if B.done:
            break
        B.on_burst([])
    assert B.done


# --------------------------------------------------------------------------- #
# Turn ownership under loss
# --------------------------------------------------------------------------- #

def test_lost_handoff_recovers():
    """If the frame carrying end-of-turn is lost, the link must not both-listen forever.

    This is defect F2: with strict alternation a dropped frame desynchronises ownership and
    both stations wait. The recovery timeout has to break it.
    """
    hit = {"n": 0}

    def drop(step, i, f):
        if f.end_of_turn and f.type is FrameType.DATA and hit["n"] < 2:
            hit["n"] += 1
            return True
        return False

    A, B = _pair()
    run(A, B, drop=drop)
    assert hit["n"] > 0, "the test did not actually drop a handoff"
    assert B.received_data() == MSG
    assert A.done


def test_asymmetric_loss_still_delivers():
    """One direction much worse than the other — the common HF case."""
    rng = np.random.default_rng(3)

    def drop(step, i, f):
        # Lose 40% of what the responder sends; the forward path is clean.
        return f.type in (FrameType.ACK, FrameType.CONNECT_ACK, FrameType.KEEPALIVE) \
            and rng.random() < 0.4

    A, B = _pair()
    run(A, B, drop=drop)
    assert B.received_data() == MSG
    assert A.done


@pytest.mark.parametrize("loss", [0.3, 0.5])
@pytest.mark.parametrize("seed", range(12))
def test_delivers_under_random_loss(seed, loss):
    """The load-bearing property, and it must assert *delivery*, not just termination.

    An earlier version of this test checked only that the session ended and that nothing
    deadlocked. It passed while two seeds delivered **zero bytes** — the stations were
    live-locked, trading a BREAK for silence until the retry budget ran out. Terminating is
    not the same as working, and a protocol test that cannot tell them apart is worthless.
    """
    rng = np.random.default_rng(seed)
    A, B = _pair()
    steps = run(A, B, drop=lambda s, i, f: rng.random() < loss, max_steps=400)
    assert B.received_data() == MSG, "terminated without delivering"
    assert steps < 400, "ran to the step cap — a stall"
    assert A.done, "the initiator must always terminate"
    assert A.retransmits < 200, "retransmission must stay bounded"


def test_idle_not_break_answers_a_timeout_with_an_empty_queue():
    """Regression: the live-lock above.

    A station with nothing to send must answer a silent window with IDLE — "the channel is
    yours" — not with BREAK, which means "I want the channel" and which the peer answers by
    going quiet. Two stations doing that wait for each other forever without ever being
    deadlocked in the state-machine sense.
    """
    B = TurnSession(TurnRole.RESPONDER, data=b"", session_id=7)
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True)])
    act = B.on_burst([])                       # a listen window that heard nothing
    assert act.frames, "a timeout must produce a transmission, not silence"
    assert act.frames[0].type is not FrameType.BREAK
    assert act.frames[0].type is FrameType.KEEPALIVE
    assert act.frames[0].end_of_turn, "IDLE hands the channel over"


def test_total_blackout_terminates():
    """If nothing ever gets through, both ends must give up rather than transmit forever."""
    A, B = _pair()
    steps = run(A, B, drop=lambda s, i, f: True, max_steps=200)
    assert A.done
    assert A.tx_frames <= (TurnConfig().max_burst_retries + 2) * TurnConfig().max_burst_frames


# --------------------------------------------------------------------------- #
# The one place symmetry would be fatal
# --------------------------------------------------------------------------- #

def test_recovery_timeouts_are_asymmetric_by_role():
    """Both stations must never seize the channel at the same instant.

    A half-duplex radio cannot hear a collision, so nothing would detect it and nothing
    would recover except another timeout. The two recovery windows are unequal *by
    construction* rather than unlikely by chance.
    """
    A, B = _pair()
    assert A._recovery_listen() != B._recovery_listen()
    assert B._recovery_listen() > A._recovery_listen()


def test_listen_window_is_derived_not_fixed():
    """Defect F1: the field station recorded for a fixed 5 s regardless of the peer.

    The window must scale with what the peer announced it would send.
    """
    A, _ = _pair()
    short, long = A._listen_for(1), A._listen_for(8)
    assert long > short
    assert long - short == pytest.approx(7 * A.cfg.frame_airtime_s)


# --------------------------------------------------------------------------- #
# Session identity, timing negotiation, burst bounds
# --------------------------------------------------------------------------- #

def test_foreign_session_frames_are_ignored():
    """A second pair within earshot must not be able to drive our state machine."""
    A, B = _pair(sid=7)
    connect = A.start()
    B.on_burst(connect.frames)
    state_before = A.state
    intruder = Frame(type=FrameType.DISCONNECT, session_id=99, end_of_turn=True)
    A.on_burst([intruder])
    assert not A.done, "a foreign DISCONNECT must not tear us down"
    assert A.state is state_before, "a foreign frame must not move our state at all"

    # And a foreign ACK must not retire frames we are still waiting on.
    A2, B2 = _pair(sid=7)
    A2.on_burst(B2.on_burst(A2.start().frames).frames)     # into data transfer
    pending_before = A2.pending
    A2.on_burst([Frame(type=FrameType.ACK, session_id=99, ack_seq=200, end_of_turn=True)])
    assert A2.pending == pending_before, "a foreign ACK must not acknowledge our data"


def test_the_turnaround_is_measured_not_negotiated():
    """Frame v9 (owner 2026-11-28, "measure, don't declare"): the CONNECT declares no turnaround, so each end keeps its
    own cold value through the handshake, and adopts the peer's as its receiver measured it (`absorb_window`, the link's
    `measured_turnaround_s`), not the slower of two declarations (ARDOP's A5 byte, deleted)."""
    from arq.link import AdaptiveLink, absorb_window
    slow = TurnConfig(turnaround_s=2.0)
    fast = TurnConfig(turnaround_s=0.3)
    A = TurnSession(TurnRole.INITIATOR, data=b"hi", session_id=5, config=fast)
    B = TurnSession(TurnRole.RESPONDER, session_id=5, config=slow)
    connect = A.start()
    connect_ack = B.on_burst(connect.frames)
    A.on_burst(connect_ack.frames)
    assert B.turnaround_s == pytest.approx(2.0) and A.turnaround_s == pytest.approx(0.3), "a declaration crossed"
    link = AdaptiveLink()
    link.measured_turnaround_s = 1.37                   # the receiver measured its peer's replies
    absorb_window(link, A, [None], float("nan"), None, None)
    assert A.turnaround_s == pytest.approx(1.37)


def test_burst_is_bounded_by_airtime_not_just_frame_count():
    """A long key-down stakes more on one channel realisation and is a duty-cycle concern."""
    cfg = TurnConfig(max_burst_frames=32, max_burst_s=6.0, frame_airtime_s=1.5)
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * 5000, session_id=1, config=cfg)
    assert A._max_frames() == 4, "6 s budget / 1.5 s frames = 4, not the 32-frame cap"


def test_sequence_numbers_wrap_past_255():
    """A long transfer must not break when the mod-256 sequence space wraps."""
    big = bytes(range(256)) * 130                 # ~33 kB -> >256 chunks
    A, B = _pair(data=big, cfg=TurnConfig(max_burst_frames=8))
    run(A, B, max_steps=2000)
    assert B.received_data() == big
    assert A.done


# --------------------------------------------------------------------------- #
# Coherence-sized bursts (docs/reference/prd_turn_protocol.md M4)
# --------------------------------------------------------------------------- #

def test_burst_size_tracks_the_measured_coherence_time():
    """The improvement no surveyed protocol makes: burst follows the path, not the spec.

    VARA's data frame is a fixed 5225 ms, ARDOP's fixed ~2 s / ~4 s, PACTOR a fixed 1.25 s
    cycle — none of them estimates Doppler. The rule (5.6 coherence times) is fitted to
    ``scripts/run_burst_sizing.py`` and reproduces the measured optimum exactly at 0.5, 1.0
    and 2.0 Hz.
    """
    cfg = TurnConfig(frame_airtime_s=0.353, max_burst_s=120.0, adaptive_burst=True)
    got = {}
    for dop in (0.5, 1.0, 2.0):
        s = TurnSession(TurnRole.INITIATOR, data=b"x" * 99999, config=cfg)
        s._last_doppler = dop
        got[dop] = s._max_frames()
    assert got == {0.5: 32, 1.0: 16, 2.0: 8}, got
    # ...and it must be monotonic: a faster path never earns a longer burst.
    assert got[0.5] > got[1.0] > got[2.0]


def test_unknown_doppler_falls_back_to_the_safe_fixed_cap():
    """A large burst on a fast path is the expensive mistake, so unknown means conservative."""
    cfg = TurnConfig(frame_airtime_s=0.353, max_burst_s=120.0, adaptive_burst=True,
                     max_burst_frames=16)
    s = TurnSession(TurnRole.INITIATOR, data=b"x" * 99999, config=cfg)
    assert s._last_doppler is None
    assert s._max_frames() == 16


def test_adaptive_burst_still_respects_the_airtime_budget():
    """Doppler may ask for a long key-down; duty cycle still gets the final say."""
    cfg = TurnConfig(frame_airtime_s=1.5, max_burst_s=6.0, adaptive_burst=True)
    s = TurnSession(TurnRole.INITIATOR, data=b"x" * 99999, config=cfg)
    s._last_doppler = 0.1          # Tc = 10 s -> would want ~37 frames
    assert s._max_frames() == 4, "6 s budget / 1.5 s frames = 4, whatever Doppler wants"


# --------------------------------------------------------------------------- #
# burst_len — the announced-count stop (frame v4, docs/reference/prd_frame_v4.md §2.4/§4)
# --------------------------------------------------------------------------- #

def test_burst_len_announces_the_frame_count_on_every_data_frame():
    """§8-B: the sender stamps burst_len = the burst's frame count on EVERY DATA frame.

    Robust to a CRC-failed first/last frame — any decoded frame of the burst tells the
    receiver how many to expect. The count is what ``_max_frames`` returned for this burst
    (one number, one source — the model-vs-emitter drift class cannot open here).
    """
    cfg = TurnConfig(max_burst_frames=4, adaptive_burst=False)
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * (CHUNK * 9), session_id=7, compress=False,
                    config=cfg)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    data = [f for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert len(data) == 4, "the burst is 4 frames at this cap"
    assert all(f.burst_len == 4 for f in data), \
        f"every DATA frame announces the count, got {[f.burst_len for f in data]}"


def test_control_frames_announce_their_own_tiny_count():
    """§2.4: control bursts (CONNECT/CONNECT_ACK/IDLE) announce their own count, usually 1."""
    A = TurnSession(TurnRole.INITIATOR, data=b"", session_id=7)
    connect = A.start().frames
    assert connect[0].type is FrameType.CONNECT
    assert connect[0].burst_len == 1, "a single CONNECT announces 1"


def test_r1_top_rung_16_frame_burst_announces_16_not_15():
    """R1 regression (the 4-bit hole): a 16-frame burst announces 16, the receiver does not
    stop at 15.

    The v4-review R1 hole: the deployed station runs ``adaptive_burst_cap = 16`` and at the top
    rung ``by_time`` is large, so ``_max_frames`` returns the full 16 on a low-Doppler path. A
    4-bit ``burst_len`` maxes at 15 → a genuine 16-frame burst would announce 15 → the receiver
    stops one frame early → truncation (WS2 disclosed). 5 bits (max 31) closes it: the stamped
    ``burst_len`` reads 16 and survives the wire round-trip unchanged.
    """
    # Station geometry: cap 16, top-rung airtime, low Doppler -> _max_frames == 16.
    cfg = TurnConfig(max_burst_frames=16, adaptive_burst_cap=16, adaptive_burst=True,
                     frame_airtime_s=0.369, max_burst_s=15.0)
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * (CHUNK * 40), session_id=7, compress=False,
                    config=cfg)
    A._last_doppler = 0.5          # Tc = 2 s -> wants many; by_time = 15/0.369 = 40 -> cap 16
    assert A._max_frames() == 16, "the top-rung low-Doppler path drives a full 16-frame burst"
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    data = [f for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert len(data) == 16
    assert all(f.burst_len == 16 for f in data), \
        f"a 16-frame burst must announce 16, got {[f.burst_len for f in data]}"
    # The announced count survives the wire round-trip (5 bits holds 0..31, so 16 is exact).
    rt = Frame.from_bits(data[0].to_bits(1458))
    assert rt.burst_len == 16, "burst_len=16 must round-trip the wire, not truncate to 15"


def test_burst_larger_than_31_announces_zero_not_a_wrapped_count():
    """§2.4: a burst > 31 frames announces 0 (unannounced), never a wrapped `n & 0x1F`.

    5 bits hold 1..31. A burst of 40 must NOT announce 40 & 0x1F = 8 (which would truncate the
    receiver's window to 8) — it announces 0 and falls back to end_of_turn/ceiling.
    """
    cfg = TurnConfig(max_burst_frames=40, adaptive_burst=False, max_burst_s=999.0,
                     frame_airtime_s=1.0)
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * (CHUNK * 45), session_id=7, compress=False,
                    config=cfg)
    assert A._max_frames() == 40, "the cap allows a 40-frame burst here"
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    data = [f for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert len(data) == 40
    assert all(f.burst_len == 0 for f in data), \
        f"a >31 burst must announce 0, not a wrapped count, got {set(f.burst_len for f in data)}"


def test_peer_burst_frames_reads_the_announced_count_not_the_last_heard():
    """§4: ``_peer_burst_frames`` reads the announced ``burst_len``, not the retrospective
    last-heard DATA count.

    The pre-v4 heuristic set the window size from the number of DATA frames that DECODED this
    turn — so a lossy burst under-sized the next window. The announced count is a-priori: even
    when only a prefix of the burst decodes, the receiver learns the true burst length.
    """
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True)])
    # Only two DATA frames of an announced-5 burst decode (the tail was lost), but both carry
    # burst_len=5. The window guess must be 5, not the 2 that decoded.
    heard = [Frame(type=FrameType.DATA, session_id=7, seq=s, payload=bytes([s]),
                   burst_len=5, end_of_turn=False) for s in (0, 1)]
    B.on_burst(heard)
    assert B._peer_burst_frames == 5, \
        f"the announced count (5) must win over the last-heard count (2), got {B._peer_burst_frames}"


def test_unannounced_burst_falls_back_to_the_last_heard_count():
    """A legacy/degraded frame with ``burst_len=0`` falls back to the retrospective count —
    the announced count is the middle signal, not the only one (§2.4)."""
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True)])
    heard = [Frame(type=FrameType.DATA, session_id=7, seq=s, payload=bytes([s]),
                   burst_len=0, end_of_turn=(s == 2)) for s in (0, 1, 2)]
    B.on_burst(heard)
    assert B._peer_burst_frames == 3, "no announcement -> the last-heard DATA count (3)"


# --------------------------------------------------------------------------- #
# stream_complete — the honest delivery verdict (frame v4 §2.5, fuzz F1)
# --------------------------------------------------------------------------- #

def test_stream_complete_rides_only_the_final_frame_of_the_message():
    """§2.5: ``stream_complete`` is set ONLY on the truly final frame (last chunk + handoff).

    Not on every ``end_of_turn`` frame (a mid-message burst hands off but the stream is not
    done), and not on mid-burst frames. The whole message here is 3 chunks; a burst cap of 4
    delivers all three in one burst, so only the third (last) frame sets the bit.
    """
    cfg = TurnConfig(max_burst_frames=4, adaptive_burst=False)
    # end_to_end_crc=False: this pins the chunk boundaries of the raw message against a hand-driven peer
    # that never sends a capability byte, so the CRC-32 trailer (owner gate 2026-09-28) would add a
    # chunk the test is not about. The trailer has its own tests in test_stream_integrity.py.
    A = TurnSession(TurnRole.INITIATOR,
                    data=b"a" * CHUNK + b"b" * CHUNK + b"c" * CHUNK,
                    session_id=7, compress=False, config=cfg, end_to_end_crc=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    data = [f for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert [f.stream_complete for f in data] == [False, False, True], \
        f"only the final chunk sets stream_complete, got {[f.stream_complete for f in data]}"
    assert data[-1].end_of_turn, "the final frame is also the handoff"


def test_stream_complete_not_set_on_a_mid_message_handoff():
    """A burst that ends the TURN but not the MESSAGE must not set ``stream_complete``.

    ``end_of_turn`` (burst boundary) and ``stream_complete`` (message boundary) are distinct
    (§2.5). Two chunks with a 1-frame burst cap: the first burst hands off (``end_of_turn``)
    with the message not yet done, so it must not claim completion.
    """
    cfg = TurnConfig(max_burst_frames=1, adaptive_burst=False)
    A = TurnSession(TurnRole.INITIATOR, data=b"a" * CHUNK + b"b" * CHUNK,
                    session_id=7, compress=False, config=cfg)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    first = [f for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert len(first) == 1 and first[0].end_of_turn, "a 1-frame burst hands off after one chunk"
    assert first[0].more_queued, "more data remains"
    assert not first[0].stream_complete, "a mid-message handoff must NOT claim completion"


def test_receiver_reports_complete_only_after_the_stream_complete_frame():
    """The receiver's delivery verdict: complete iff it decoded a ``stream_complete`` frame."""
    A, B = _pair()
    # Drive the CONNECT handshake and the whole transfer to a clean close.
    run(A, B)
    assert B.received_data() == MSG
    assert B.delivery_complete, "a fully-delivered transfer is COMPLETE (the marker was seen)"
    assert A.done and B.done


def test_receiver_reports_incomplete_on_a_truncated_prefix():
    """F1: a transfer that delivers only a prefix (the marker never arrives) is INCOMPLETE.

    Drop every frame carrying ``stream_complete`` so the receiver only ever holds a prefix; its
    verdict must be incomplete, not a silent success. This is the honest verdict the station's
    exit code reads (F1) — closing DONE is not the same as delivering everything.
    """
    A, B = _pair()

    def drop(step, i, f):
        return f.type is FrameType.DATA and f.stream_complete

    run(A, B, drop=drop)
    # The receiver holds a prefix and never saw the completion marker.
    assert not B.delivery_complete, \
        "a prefix delivery with no stream_complete frame must report INCOMPLETE, not silent DONE"
    assert MSG.startswith(B.received_data()), "what it has is a correct prefix"
    assert B.received_data() != MSG, "but not the whole message"


def test_lost_final_stream_complete_frame_stays_incomplete_no_false_complete():
    """§2.5 note: if the frame carrying ``stream_complete`` is lost, the receiver is genuinely
    missing that chunk and correctly stays INCOMPLETE — never a false-complete."""
    A, B = _pair(data=b"x" * (CHUNK * 2))
    dropped = {"n": 0}

    def drop(step, i, f):
        # Drop the completing frame the first two times it is offered — the receiver never gets
        # the last chunk, so it must not report complete off a stale earlier state.
        if f.type is FrameType.DATA and f.stream_complete and dropped["n"] < 2:
            dropped["n"] += 1
            return True
        return False

    run(A, B, drop=drop)
    assert dropped["n"] > 0, "the test must actually drop the completing frame"
    # Eventually a retransmit of the final frame gets through, so this transfer DOES complete —
    # the point is it is only complete once that frame is actually decoded, never before.
    if B.delivery_complete:
        assert B.received_data() == b"x" * (CHUNK * 2), \
            "complete is only reported when the whole message (incl. the final chunk) is in"


def test_selective_ack_rides_the_unused_seq_field():
    """Selective repeat costs zero bits: an acknowledgement never uses ``seq``. Its bits count strides of one
    frame's payload past the frontier (PROTOCOL.md §8.4)."""
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True)])
    # Deliver frames 1 and 2 but not 0 -> a hole at byte 0, with frames 1 and 2 held past it.
    held = [Frame(type=FrameType.DATA, session_id=7, seq=s * CHUNK, payload=bytes([s]) * CHUNK,
                  end_of_turn=(s == 2)) for s in (1, 2)]
    act = B.on_burst(held)
    ack = act.frames[0]
    assert ack.ack_seq == 0, "cumulative ack still points at the hole"
    assert ack.seq & 0b11 == 0b11, "bits for frames 1 and 2 must be set"


def test_selectively_acked_frames_are_not_resent():
    """The 1.5-1.7x saving: a frame the peer is holding must never go on air again."""
    # compress=False: this pins three specific chunks so the SACK bitmap can be checked
    # against known sequence numbers; compressing them would collapse the payload to one.
    # end_to_end_crc=False: this pins the chunk boundaries of the raw message against a hand-driven peer
    # that never sends a capability byte, so the CRC-32 trailer (owner gate 2026-09-28) would add a
    # chunk the test is not about. The trailer has its own tests in test_stream_integrity.py.
    A = TurnSession(TurnRole.INITIATOR, data=b"a" * CHUNK + b"b" * CHUNK + b"c" * CHUNK,
                    session_id=7, compress=False, end_to_end_crc=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    first = A._send_turn().frames
    seqs = [f.seq for f in first if f.type is FrameType.DATA]
    assert seqs[:3] == [0, CHUNK, 2 * CHUNK]
    # Peer reports: still missing frame 0, but holding 1 and 2.
    ack = Frame(type=FrameType.ACK, session_id=7, ack_seq=0, seq=0b11, end_of_turn=True)
    A.on_burst([ack])
    resent = [f.seq for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert resent == [0], f"only the hole should be resent, got {resent}"


def test_out_of_order_frames_are_held_not_dropped():
    """A frame we selectively acknowledge MUST have been kept, or the ack loses data."""
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True)])
    B.on_burst([Frame(type=FrameType.DATA, session_id=7, seq=1, payload=b"B",
                      end_of_turn=True)])
    assert B.received_data() == b"", "nothing is deliverable behind a hole"
    B.on_burst([Frame(type=FrameType.DATA, session_id=7, seq=0, payload=b"A",
                      end_of_turn=True)])
    assert B.received_data() == b"AB", "filling the hole must drain what was held"


# --------------------------------------------------------------------------- #
# Compression. These exist because it was LOST once, silently.
#
# `arq/compression.py` was wired into the stop-and-wait `ArqSession` and, when the turn
# protocol was written as a new module beside it, was simply never carried across -- the
# PRD does not mention compression at all. Retiring v0.01/v0.02 then took it off the air
# without a single test failing, costing the ~1.8x text multiplier on the deployable.
# Nothing asserted that the live path compressed, so nothing noticed for months.
# --------------------------------------------------------------------------- #

_PROSE = (b"Field day report from the coastal site. Conditions were marginal through the "
          b"morning with heavy QSB on twenty metres, improving after local noon once the "
          b"ionosphere settled. We logged forty-one contacts, mostly search and pounce, "
          b"including three across the Pacific which surprised everyone given the antenna "
          b"was a compromise vertical against a seawater ground.")


def _deliver(payload, *, compress=True, k=972):
    """Run a whole session to completion and return (responder, initiator)."""
    cfg = TurnConfig(frame_airtime_s=1.5)
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=k,
                    config=cfg, compress=compress)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=k, config=cfg)
    action, tx, rx = A.start(), A, B
    for _ in range(600):
        if A.done and B.done:
            break
        nxt = rx.on_burst(action.frames, 12.0, 0.3)
        action, tx, rx = nxt, rx, tx
    return A, B


def test_the_turn_protocol_compresses_the_payload():
    """The deployable must compress. This is the assertion whose absence lost the feature."""
    A_on, B_on = _deliver(_PROSE, compress=True)
    A_off, B_off = _deliver(_PROSE, compress=False)

    assert B_on.received_data() == _PROSE, "compressed transfer must be bit-exact"
    assert B_off.received_data() == _PROSE
    # Fewer frames on the wire is the whole point; on real prose this is ~1.7x.
    assert A_on.tx_frames < A_off.tx_frames


def test_compression_flag_rides_the_data_frames():
    """The receiver learns to decompress from the wire, not from configuration.

    `Frame.compressed` is bit 1 of the header and is set on every DATA frame, so a receiver
    that lost the first frame to a hole still decodes the stream correctly.
    """
    A = TurnSession(TurnRole.INITIATOR, data=_PROSE, session_id=8,
                    config=TurnConfig(frame_airtime_s=1.5), compress=True)
    A.start()
    burst = A._build_burst()
    data = [f for f in burst if f.type is FrameType.DATA]
    assert data, "expected DATA frames"
    assert all(f.compressed for f in data)


def test_incompressible_payload_is_sent_stored():
    """Random bytes must not be inflated: the sender declines a compressed form that grew."""
    blob = bytes(np.random.default_rng(3).integers(0, 256, 400, dtype=np.uint8))
    A, B = _deliver(blob, compress=True)
    assert B.received_data() == blob
    assert A._compressed is False


def test_a_truncated_compressed_stream_reports_nothing_rather_than_garbage():
    """A stalled transfer leaves a truncated blob; decompressing it must not surface junk."""
    B = TurnSession(TurnRole.RESPONDER, session_id=9,
                    config=TurnConfig(frame_airtime_s=1.5))
    B._rx_compressed = True
    B._rx_buf = [b"\x01not-a-valid-deflate-stream"]
    assert B.received_data() == b""


# --------------------------------------------------------------------------- #
# Re-chunking across a rate change. This is what unlocks the top rung: rung 0 carries
# k=1458 against every other rung's 972, so a session that cut its payload once at
# construction could never use it -- costing 5554 bps against 4344, the difference
# between beating PACTOR-4's 5512 raw and missing it.
# --------------------------------------------------------------------------- #

K_SMALL, K_BIG = 972, 1458


def test_rechunk_preserves_the_byte_stream():
    """Re-cutting at a new block size must not lose, duplicate or reorder a single byte."""
    data = bytes(np.random.default_rng(1).integers(0, 256, 3000, dtype=np.uint8))
    A = TurnSession(TurnRole.INITIATOR, data=data, session_id=7, k=K_SMALL,
                    config=TurnConfig(frame_airtime_s=1.5), compress=False)
    # The stream is the message sealed with its end-to-end CRC-32 (owner gate 2026-09-28).
    stream = seal_stream(data)
    assert A._stream == stream
    assert b"".join(p for _i, p in A._tx_queue) == stream

    assert A.rechunk(K_BIG) is True
    assert b"".join(p for _i, p in A._tx_queue) == stream, "re-chunk corrupted the stream"
    assert A.k == K_BIG
    assert all(len(p) <= Frame.max_payload_bytes(K_BIG) for _i, p in A._tx_queue)


def test_rechunk_resumes_from_the_unacked_boundary():
    """After partial delivery, the re-cut covers exactly what is still owed -- no more."""
    data = bytes(np.random.default_rng(2).integers(0, 256, 3000, dtype=np.uint8))
    A = TurnSession(TurnRole.INITIATOR, data=data, session_id=7, k=K_SMALL,
                    config=TurnConfig(frame_airtime_s=1.5), compress=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    sent = A._send_turn().frames
    n_sent = len([f for f in sent if f.type is FrameType.DATA])
    chunk = Frame.max_payload_bytes(K_SMALL)
    delivered = n_sent * chunk
    # Cumulatively acknowledge everything just sent: the byte frontier.
    A.on_burst([Frame(type=FrameType.ACK, session_id=7, ack_seq=delivered & 0xFFFF,
                      end_of_turn=True)])

    A.rechunk(K_BIG)
    assert b"".join(p for _i, p in A._tx_queue) == seal_stream(data)[delivered:]


def test_rechunk_is_a_noop_at_the_same_block_size():
    """Called every turn, so it must be free when nothing changed."""
    A = TurnSession(TurnRole.INITIATOR, data=b"z" * 900, session_id=7, k=K_SMALL,
                    config=TurnConfig(frame_airtime_s=1.5), compress=False)
    before = list(A._tx_queue)
    assert A.rechunk(K_SMALL) is False
    assert A._tx_queue == before


def test_a_rate_change_keeps_held_out_of_order_frames():
    """A frame held past a hole names its bytes by offset, so a rate change leaves it valid (v7; v5's chunk index
    dropped the hold on every block-size change, `prd_data_unit_2026-10-11.md` §6.3)."""
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=K_SMALL,
                    config=TurnConfig(frame_airtime_s=1.5, k_of_rate=lambda r: {0: K_BIG}.get(r, K_SMALL)))
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True)])
    B.on_burst([Frame(type=FrameType.DATA, session_id=7, seq=10, rate_idx=12,
                      payload=b"held", end_of_turn=True)])
    assert B._rx_ooo == {10: b"held"}, "a frame past the hole must be held, not dropped"
    # Same stream, a rung with another block size: the held frame stays.
    B.on_burst([Frame(type=FrameType.DATA, session_id=7, seq=20, rate_idx=0,
                      payload=b"new", end_of_turn=True)])
    assert B._rx_ooo == {10: b"held", 20: b"new"}
    B.on_burst([Frame(type=FrameType.DATA, session_id=7, seq=0, rate_idx=0,
                      payload=b"0123456789", end_of_turn=True)])
    assert B.received_data() == b"0123456789held", "the hole filled, the held frame delivers"


def test_a_session_delivers_across_a_block_size_change():
    """End to end: change k mid-transfer and the message still arrives bit-exact."""
    data = bytes(np.random.default_rng(4).integers(0, 256, 4000, dtype=np.uint8))
    cfg = TurnConfig(frame_airtime_s=1.5)
    A = TurnSession(TurnRole.INITIATOR, data=data, session_id=7, k=K_SMALL, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=K_SMALL, config=cfg)
    action, tx, rx = A.start(), A, B
    for step in range(600):
        if A.done and B.done:
            break
        # Flip block size partway, the way a rung change would.
        if step == 6:
            A.rechunk(K_BIG)
        nxt = rx.on_burst(action.frames, 18.0, 0.3)
        action, tx, rx = nxt, rx, tx
    assert B.received_data() == data
    assert A.done and B.done


# --------------------------------------------------------------------------- #
# THE SLOT IS THE BUDGET (design stance, 2026-08-28).
#
# The turnaround is a fixed protocol constant both ends ship; processing is engineered to
# fit it, never the reverse. A runtime-adaptive turnaround (monotone-growing windows fed by
# measured decode time, timing bytes on every control frame) was built, committed (2c2f539)
# and reverted the same day: widening windows to accommodate slow code optimises the wrong
# thing -- turnaround dominates goodput (792 -> 109 bps as it goes 0 -> 3 s, RESULTS.md) --
# and it is the opposite of the branch every HF incumbent took. These tests pin the stance
# so the elastic behaviour cannot silently creep back.
# --------------------------------------------------------------------------- #

def test_the_slot_is_a_session_constant():
    """A whole session, delivered and closed, must never move turnaround_s off the config."""
    cfg = TurnConfig(frame_airtime_s=1.5)
    A = TurnSession(TurnRole.INITIATOR, data=b"y" * 500, session_id=7, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, config=cfg)
    action, tx, rx = A.start(), A, B
    for _ in range(40):
        if A.done and B.done:
            break
        action, tx, rx = rx.on_burst(action.frames), rx, tx
    assert A.done and B.done and B.received_data() == b"y" * 500
    assert A.turnaround_s == cfg.turnaround_s, "the slot adapted -- the stance forbids that"
    assert B.turnaround_s == cfg.turnaround_s


def test_non_handshake_control_frames_carry_no_timing_bytes():
    """Only CONNECT/CONNECT_ACK exchange the constant; nothing else carries timing.

    Guards the revert: the elastic design put timing bytes on every control frame, and this
    is the assertion that fails if they creep back.
    """
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * 200, session_id=7,
                    config=TurnConfig(frame_airtime_s=1.5), compress=False)
    for ftype in (FrameType.ACK, FrameType.KEEPALIVE, FrameType.DISCONNECT):
        assert A._frame(ftype, end_of_turn=True).payload == b"", ftype.name


def test_idle_responder_never_transmits_on_silence():
    """A fresh responder hearing nothing must stay silent and never give up.

    Regression for the 2026-08-28 live failure: `_on_timeout` applied the mid-session
    "silence -> seize the turn" recovery rule in IDLE too, so a responder started on a
    quiet frequency keyed unsolicited KEEPALIVEs, burned max_burst_retries, and exited —
    v0.01's listen-only responder loop was structurally immune. IDLE silence means
    "nobody is calling yet": keep listening, indefinitely.
    """
    B = TurnSession(TurnRole.RESPONDER, session_id=9)
    for _ in range(200):   # far past any retry budget
        act = B.on_burst([], 0.0, None)
        assert act.frames == [], "IDLE responder transmitted on a silent window"
        assert not act.done, "IDLE responder gave up instead of listening"
        assert act.listen_s > 0.0
    assert B.retries == 0


# ---- M7/M8 (prd_turn_protocol.md §9): control-at-anchor + bit-identical retransmits --- #

def test_retransmitted_single_frame_burst_is_bit_identical():
    """M8: a repeat must be the SAME codeword or Chase combining sums different codewords
    (15 combines, 0 bytes at -5 dB). Single-frame bursts replay verbatim from the cache."""
    cfg = TurnConfig(max_burst_frames=1)
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * 50, session_id=3, config=cfg)
    A.start()
    act = A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=3, end_of_turn=True)])
    assert act.frames and act.frames[0].type is FrameType.DATA
    first = act.frames[0].to_bits(972).copy()
    act2 = A.on_burst([])                         # timeout -> retransmit
    assert act2.frames and act2.frames[0].type is FrameType.DATA
    second = act2.frames[0].to_bits(972)
    assert (first == second).all(), "retransmit re-encoded a different codeword"


def test_the_no_verbatim_rungs_are_exactly_the_crawl_family():
    """`arq.turn` names the rungs by index (the protocol layer does not import the ladder), so the
    two definitions are cross-asserted here rather than left to drift."""
    from modem.split_baud import ROBUST_CRAWL_RUNGS

    from arq.turn import NO_VERBATIM_REPEAT_RUNGS
    assert NO_VERBATIM_REPEAT_RUNGS == frozenset(ROBUST_CRAWL_RUNGS)


def test_a_crawl_retransmit_is_rebuilt_with_a_live_report_and_the_same_payload():
    """Owner gate 2026-09-18: on a CRAWL rung a repeat carries the current `snr_q`/`doppler_q`.

    The verbatim repeat above exists for Chase combining, which the crawl family does not do
    (`arq.phy.RungLink._receive_floor` returns no channel LLR). What it does carry there is a stale
    report, and since the peer picks its transmit rung from that report, a sender stuck
    retransmitting keeps commanding a rung it can no longer decode — the deadlock behind all 5
    sessions the surface-priced crawl ladder lost where the head delivered (`sim`,
    `docs/bench_results/ws2_on_air_2026-09-14.md`). Everything except the telemetry must still be
    the same frame: same chunk, same payload, same position flags.
    """
    cfg = TurnConfig(max_burst_frames=1)
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * 50, session_id=13, config=cfg,
                    k=96, rate_idx=4)
    A.start()
    act = A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=13, end_of_turn=True)], -12.0)
    first = act.frames[0]
    assert first.type is FrameType.DATA
    # The window went silent, so the receive-side outer loop steps the report DOWN by
    # `olla_step_db` per silent window (`arq.link.AdaptiveLink.observe_silence`, folded into
    # `snr_report_offset_db` by `absorb_window`). That is the correction the peer must see.
    A.snr_report_offset_db = -2.0
    act2 = A.on_burst([])
    second = act2.frames[0]
    assert second.snr_q != first.snr_q, "the repeat replayed a stale report"
    assert dequantize_snr(second.snr_q) == pytest.approx(dequantize_snr(first.snr_q) - 2.0,
                                                         abs=0.5)
    assert (second.seq, second.payload, second.end_of_turn, second.more_fragments,
            second.more_queued, second.stream_complete, second.burst_len) == \
           (first.seq, first.payload, first.end_of_turn, first.more_fragments,
            first.more_queued, first.stream_complete, first.burst_len)


@pytest.mark.parametrize("rate_idx,k", [(0, 972), (3, 972), (10, 972)])
def test_a_coherent_retransmit_stays_bit_identical(rate_idx, k):
    """The crawl exemption is CRAWL ONLY: every other family keeps the Chase-combinable repeat
    (M4/M8, prd_turn_protocol.md) even when the report has moved since."""
    cfg = TurnConfig(max_burst_frames=1)
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * 50, session_id=14, config=cfg,
                    k=k, rate_idx=rate_idx)
    A.start()
    act = A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=14, end_of_turn=True)], 12.0)
    first = act.frames[0].to_bits(k).copy()
    A.snr_report_offset_db = -2.0                 # the report moved; the repeat must not
    act2 = A.on_burst([])
    assert (act2.frames[0].to_bits(k) == first).all()


def test_multiframe_retransmit_refreshes_only_the_last_frame():
    """M8 review H: the end_of_turn frame carries the ack/telemetry the peer reads, so it
    is always fresh; earlier frames replay verbatim so their combining still works."""
    cfg = TurnConfig(max_burst_frames=4)
    rng = np.random.default_rng(4)
    A = TurnSession(TurnRole.INITIATOR,
                    data=bytes(rng.integers(0, 256, 400, dtype=np.uint8)),
                    session_id=4, config=cfg, compress=False)
    A.start()
    act = A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=4, end_of_turn=True)])
    assert len(act.frames) >= 3
    imgs = [f.to_bits(972).copy() for f in act.frames]
    # simulate progress on the receiver side of *nothing* (total loss) -> retransmit
    act2 = A.on_burst([])
    imgs2 = [f.to_bits(972) for f in act2.frames]
    assert len(imgs2) == len(imgs)
    for i in range(len(imgs) - 1):
        assert (imgs[i] == imgs2[i]).all(), f"non-final frame {i} was re-encoded"


def test_300_chunk_transfer_with_losses_survives_seq_wrap():
    """M8 review E: the wire seq is mod-256; any content cache keyed by it silently
    corrupts past 256 chunks. The cache keys by absolute index — this transfer crosses
    the wrap under loss and must deliver bit-exact."""
    rng = np.random.default_rng(9)
    payload = bytes(rng.integers(0, 256, 34_000, dtype=np.uint8))   # ~300 chunks at k=972
    cfg = TurnConfig(max_burst_frames=8, max_burst_retries=40)
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=5, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=5, config=cfg)
    drop = lambda step, i, f: (step % 7 == 3 and i % 3 == 0)        # periodic loss
    run(A, B, drop=drop, max_steps=2000)
    assert B.received_data() == payload, "silent corruption across the seq wrap"


def test_rechunk_between_send_and_retransmit_stays_exact():
    """M8 review F: a re-cut renames absolute indices to different byte spans; a stale
    cached frame replayed across it would corrupt silently. rechunk flushes the cache."""
    rng = np.random.default_rng(11)
    payload = bytes(rng.integers(0, 256, 3000, dtype=np.uint8))
    cfg = TurnConfig(max_burst_frames=4, max_burst_retries=30)
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=6, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=6, config=cfg)

    step_box = {"n": 0}

    def drop(step, i, f):
        step_box["n"] = step
        if step == 4 and f.type is FrameType.DATA:
            # lose a burst, then force a re-cut before the retransmit lands
            if i == 0:
                A.rechunk(1458)
            return True
        return False

    run(A, B, drop=drop, max_steps=800)
    assert B.received_data() == payload, "stale cached frame crossed a re-chunk"


def test_control_frames_replay_verbatim_on_their_retry_paths():
    """M8 review I: CONNECT/DISCONNECT retries replay the cached frame so the peer's
    combiner can stack them (the deep-SNR session-open case)."""
    A = TurnSession(TurnRole.INITIATOR, data=b"z" * 10, session_id=7)
    c1 = A.start().frames[0]
    c2 = A.on_burst([]).frames[0]                # CONNECT retry
    assert (c1.to_bits(972) == c2.to_bits(972)).all()


# --------------------------------------------------------------------------- #
# Task 1.2 (review T3): SACK NO-RENEGE. The TCP-SACK rule.
#
# The sender used to RETIRE selectively-acknowledged chunks irrevocably, while the
# receiver may DROP the same frames from its out-of-order buffer on a rate/k change
# (:meth:`rechunk` invalidates the held frames whose byte boundaries no longer exist).
# The two together lose data silently: the sender has forgotten the chunk, the receiver
# has thrown it away, and both ends close DONE with a truncated transfer (measured:
# 333/1300 B delivered, bit_exact False, both done True).
#
# The fix is TCP's: SACK is ADVISORY. It suppresses RETRANSMISSION of the named chunks
# while they remain outstanding, but the sender KEEPS every payload until the CUMULATIVE
# ack passes it. The receiver dropping its ooo buffer then becomes harmless -- the sender
# still holds the data and re-sends it once the SACK no longer names it.
# --------------------------------------------------------------------------- #

def _stamp(frames, rung):
    """Stamp every frame's rate_idx, exactly as AdaptiveLink.transmit does per key-down."""
    for f in frames:
        f.rate_idx = rung
    return frames


def test_sack_does_not_retire_chunks_from_the_queue():
    """A selectively-acked chunk is SUPPRESSED from retransmission, not retired.

    Directly pins the no-renege invariant: after a SACK the queue must still CONTAIN the
    SACKed chunk (so a later ooo-drop cannot lose it), while the next burst must not RESEND
    it (that is the airtime saving the SACK buys).
    """
    # end_to_end_crc=False: this pins the chunk boundaries of the raw message against a hand-driven peer
    # that never sends a capability byte, so the CRC-32 trailer (owner gate 2026-09-28) would add a
    # chunk the test is not about. The trailer has its own tests in test_stream_integrity.py.
    A = TurnSession(TurnRole.INITIATOR,
                    data=b"a" * CHUNK + b"b" * CHUNK + b"c" * CHUNK + b"d" * CHUNK,
                    session_id=7, compress=False, end_to_end_crc=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    first = A._send_turn().frames
    seqs = [f.seq for f in first if f.type is FrameType.DATA]
    assert seqs[:4] == [0, CHUNK, 2 * CHUNK, 3 * CHUNK]
    # Peer: hole at 0; holding 1, 2, 3.
    ack = Frame(type=FrameType.ACK, session_id=7, ack_seq=0, seq=0b111, end_of_turn=True)
    A.on_burst([ack])
    queued = {i for i, _ in A._tx_queue}
    assert {1, 2, 3} <= queued, "SACKed chunks must stay in the queue (no renege)"
    assert 0 in queued, "the hole is obviously still owed"
    resent = [f.seq for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert resent == [0], f"only the hole should be resent while the SACK holds, got {resent}"


def test_sack_no_renege_survives_a_same_k_rate_change():
    """Review T3 repro #1 (sim-gate config, k_of_rate=None): a same-k rung change makes the
    receiver drop its held ooo frames; with no-renege the sender still delivers all 1300 B.

    On CURRENT code this delivers 333/1300 with both ends DONE (silent loss)."""
    cfg = TurnConfig(frame_airtime_s=1.3, max_burst_frames=6, adaptive_burst=False,
                     k_of_rate=None)
    payload = bytes(range(10)) * 130               # 1300 B -> 12 chunks of 111 B
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=972, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=972, config=cfg, compress=False)

    act = A.start()
    act_b = B.on_burst(_stamp(act.frames, 8), 10.0, None)
    act_a = A.on_burst(_stamp(act_b.frames, 8), 10.0, None)

    burst1 = _stamp(act_a.frames, 3)
    heard = list(burst1)
    heard[2] = None                                # s2 lost mid-burst
    act_b = B.on_burst(heard, 10.0, None)          # KEEPALIVE ack=2 + SACK{3,4,5}
    act_a = A.on_burst(act_b.frames, 10.0, None)   # burst2, rung about to change 3 -> 4
    burst2 = _stamp(act_a.frames, 4)
    act_b = B.on_burst(burst2, 10.0, None)         # B drops held {3,4,5} on the rung change

    rung = 11
    for _ in range(60):
        if A.done and B.done:
            break
        act_a = (A.on_burst(_stamp(act_b.frames, rung), 10.0, None) if act_b.frames
                 else A.on_burst([], 10.0, None))
        act_b = (B.on_burst(_stamp(act_a.frames, rung), 10.0, None) if act_a.frames
                 else B.on_burst([], 10.0, None))

    assert B.received_data() == payload, "silent loss: SACK reneged on a same-k rung change"
    assert A.done and B.done


def test_sack_no_renege_survives_a_k_crossing_rate_change():
    """Review T3 repro #2 (station config, k_of_rate wired): a k-crossing rung change
    (k 972 -> 1458) after a SACK. No-renege keeps every byte across the change.

    Faithful to the FIXED station (Tasks 1.2 + 1.5 together): the re-cut intent is recorded
    every turn and lands at once, so a burst always flies at the k it was cut
    for. The frame's rate_idx therefore always names a rung whose k matches the payload cut
    -- which v5's receiver used to clear its hold on. The hold now survives, and the sender
    still holds the SACKed chunks and re-cuts them into the new chunking.
    """
    K_BIG = 1458
    kof = lambda r: {0: K_BIG}.get(r, 972)
    # A rung whose k matches the session's current cut -- what the station would stamp.
    rung_for = lambda k: 0 if k == K_BIG else 1
    cfg = TurnConfig(frame_airtime_s=1.3, max_burst_frames=6, adaptive_burst=False,
                     k_of_rate=kof)
    payload = bytes(range(10)) * 130
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=972, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=972, config=cfg, compress=False)

    act = A.start()
    act_b = B.on_burst(_stamp(act.frames, 8), 10.0, None)
    act_a = A.on_burst(_stamp(act_b.frames, 8), 10.0, None)

    burst1 = _stamp(act_a.frames, rung_for(A.k))   # cut at 972 -> stamped rung 1
    heard = list(burst1)
    heard[2] = None                                # s2 lost
    act_b = B.on_burst(heard, 10.0, None)          # ack=2 + SACK{3,4,5}, B holds {3,4,5}

    # The station wants rung 0 (k=1458): the queue re-cuts at once -- and still HOLDS 3,4,5 (no renege).
    A.rechunk(K_BIG)
    step = 0
    while not (A.done and B.done) and step < 60:
        step += 1
        act_a = (A.on_burst(_stamp(act_b.frames, rung_for(A.k)), 10.0, None)
                 if act_b.frames else A.on_burst([], 10.0, None))
        A.rechunk(K_BIG)                           # station calls it every turn
        act_b = (B.on_burst(_stamp(act_a.frames, rung_for(A.k)), 10.0, None)
                 if act_a.frames else B.on_burst([], 10.0, None))

    assert A.k == K_BIG, "the k change never landed"
    assert B.received_data() == payload, "silent loss: SACK reneged across a k change"
    assert A.done and B.done


def test_sack_held_chunks_retire_on_a_later_cumulative_ack():
    """No-renege must still DRAIN: a SACK-held chunk retires when a later cumulative ack
    passes it, even though it was suppressed (not resent) so is absent from _sent that turn.

    Without whole-queue cumulative retirement the queue never empties and the transfer never
    completes -- the failure mode of retiring only from the current _sent.
    """
    payload = b"".join(bytes([i]) * CHUNK for i in range(6))
    # end_to_end_crc=False: this pins the chunk boundaries of the raw message against a hand-driven peer
    # that never sends a capability byte, so the CRC-32 trailer (owner gate 2026-09-28) would add a
    # chunk the test is not about. The trailer has its own tests in test_stream_integrity.py.
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, compress=False,
                    end_to_end_crc=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    A._send_turn()                                 # sends 0..5
    # Peer: hole at 0, holding 1..5.
    A.on_burst([Frame(type=FrameType.ACK, session_id=7, ack_seq=0, seq=0b11111,
                      end_of_turn=True)])
    assert A._sack_held == {1, 2, 3, 4, 5}
    A._send_turn()                                 # resends only the hole, 0
    # Peer fills the hole, drains 1..5 -> cumulative ack past everything. 1..5 are NOT in
    # this turn's _sent, but they are delivered and must retire.
    A.on_burst([Frame(type=FrameType.ACK, session_id=7, ack_seq=6 * CHUNK, seq=0,
                      end_of_turn=True)])
    assert A.pending == 0, "SACK-held chunks did not retire on the cumulative ack"
    assert A._sack_held == set()


def test_sack_suppression_lifts_when_the_peer_stops_holding():
    """If the peer drops a held frame (its next ack no longer SACKs it), the sender must
    make it eligible to send again -- suppression is per-ack, not sticky."""
    # end_to_end_crc=False: this pins the chunk boundaries of the raw message against a hand-driven peer
    # that never sends a capability byte, so the CRC-32 trailer (owner gate 2026-09-28) would add a
    # chunk the test is not about. The trailer has its own tests in test_stream_integrity.py.
    A = TurnSession(TurnRole.INITIATOR,
                    data=b"a" * CHUNK + b"b" * CHUNK + b"c" * CHUNK,
                    session_id=7, compress=False, end_to_end_crc=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    A._send_turn()                                 # sends 0,1,2
    # Peer held 1 and 2 past the hole at 0.
    A.on_burst([Frame(type=FrameType.ACK, session_id=7, ack_seq=0, seq=0b11,
                      end_of_turn=True)])
    resent = [f.seq for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert resent == [0], "while held, 1 and 2 stay suppressed"
    # Peer dropped its ooo buffer (a restart on its side): next ack still hole at 0, but
    # SACK is now empty. 1 and 2 must go back on air.
    A.on_burst([Frame(type=FrameType.ACK, session_id=7, ack_seq=0, seq=0b0,
                      end_of_turn=True)])
    resent2 = [f.seq for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert resent2 == [0, CHUNK, 2 * CHUNK], f"dropped SACK must un-suppress the chunks, got {resent2}"


# --------------------------------------------------------------------------- #
# Task 1.5 (review T5): rechunk starvation + downshift crash.
#
# rechunk() used to DEFER whenever _sent was non-empty, and the deployed call order
# (on_burst refills _sent before the station calls rechunk) starved it forever -- rung 0's
# k=1458 chunks never flew. Worse, a downshift (to a SMALLER k) that deferred left a burst
# cut at the LARGER k to be transmitted at the smaller k's block, and Frame.to_bits raised
# 'exceeds PHY block' -- a crash.
#
# The fix recorded the DESIRED tx k as intent and applied it at the ack safe point. Since v7
# (byte offsets, 2026-11-09) a re-cut is safe in flight and lands at once, so no caller
# ordering can starve it and a burst is never keyed at a smaller k than it was cut for.
# --------------------------------------------------------------------------- #

def test_rechunk_lands_with_data_in_flight():
    """The starvation fix, now trivially: the deployed order calls rechunk with _sent full, and
    the re-cut lands at once, carrying the in-flight span across (v7, byte offsets)."""
    K_SMALL, K_BIG = 972, 1458
    data = bytes(np.random.default_rng(7).integers(0, 256, 3000, dtype=np.uint8))
    cfg = TurnConfig(frame_airtime_s=1.5, max_burst_frames=4, adaptive_burst=False)
    A = TurnSession(TurnRole.INITIATOR, data=data, session_id=7, k=K_SMALL, config=cfg,
                    compress=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    sent = [f for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert A._sent
    assert A.rechunk(K_BIG) is True and A.k == K_BIG
    assert all(len(p) <= Frame.max_payload_bytes(K_BIG) for _i, p in A._tx_queue)
    assert b"".join(p for _i, p in A._tx_queue) == seal_stream(data), "the re-cut lost or reordered bytes"
    # The in-flight bytes crossed as a span: a whole-burst ack retires exactly them.
    end = sum(len(f.payload) for f in sent)
    A.on_burst([Frame(type=FrameType.ACK, session_id=7, ack_seq=end, end_of_turn=True)])
    assert b"".join(p for _i, p in A._tx_queue) == seal_stream(data)[end:]


def test_rechunk_returns_applied_or_noop():
    """rechunk(k) reports whether it re-cut (True) or was a no-op (False); in flight it re-cuts."""
    K_SMALL, K_BIG = 972, 1458
    A = TurnSession(TurnRole.INITIATOR, data=b"z" * 3000, session_id=7, k=K_SMALL,
                    config=TurnConfig(frame_airtime_s=1.5), compress=False)
    assert A.rechunk(K_BIG) is True
    assert A.k == K_BIG
    assert A.rechunk(K_BIG) is False
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    A._send_turn()
    assert A._sent
    assert A.rechunk(K_SMALL) is True


def test_downshift_after_a_landed_recut_does_not_crash_the_burst():
    """Review T5 crash: a burst cut at a LARGER k transmitted at a SMALLER k raises in
    Frame.to_bits. With intent-applied-at-safe-point the burst is always cut at the k it
    will fly at, so it always serialises.

    Reproduces the station order: build the burst, move the rung DOWN (k 1458 -> 972),
    then serialise at the new rung's k.
    """
    kof = lambda r: {0: 1458, 1: 972}.get(r, 972)
    cfg = TurnConfig(frame_airtime_s=1.3, max_burst_frames=6, adaptive_burst=False,
                     k_of_rate=kof)
    payload = bytes(range(10)) * 400
    # Session running at the BIG k (rung 0).
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=1458, config=cfg,
                    compress=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    sent = A._send_turn().frames
    n = len([f for f in sent if f.type is FrameType.DATA])
    # The downshift (station order: after on_burst, with _sent full) re-cuts at once.
    A.rechunk(972)
    assert A.k == 972
    A.on_burst([Frame(type=FrameType.ACK, session_id=7,
                      ack_seq=sum(len(f.payload) for f in sent if f.type is FrameType.DATA),
                      end_of_turn=True)])
    # The next burst is cut at k=972 and must serialise at k=972 without raising.
    burst = A._send_turn().frames
    for f in burst:
        f.to_bits(972)   # must not raise 'exceeds PHY block'
    assert all(len(p) <= Frame.max_payload_bytes(972)
               for _i, p in A._tx_queue), "queue re-cut to the smaller block"


def test_clean_transfer_flies_the_big_k_at_rung_zero():
    """T5 acceptance: a clean transfer with a healthy report ends up flying k=1458 chunks.

    Emulates the station: each turn ``on_burst`` builds the next burst, the station would move
    tx_rung to rung 0 (k=1458), then ``rechunk(1458)`` re-cuts. Subsequent data bursts carry
    1458-sized chunks. When ``rechunk`` deferred while ``_sent`` was full (always, in the
    station's call order) rung 0's k was never reached -- exactly review T5.
    """
    K_SMALL, K_BIG = 972, 1458
    kof = lambda r: {0: K_BIG}.get(r, K_SMALL)
    rung_for = lambda k: 0 if k == K_BIG else 1       # stamp the rung whose k matches the cut
    cfg = TurnConfig(frame_airtime_s=1.5, max_burst_frames=8, adaptive_burst=False,
                     k_of_rate=kof)
    payload = bytes(range(10)) * 200                  # 2000 B
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=K_SMALL, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=K_SMALL, config=cfg, compress=False)

    act, tx, rx = A.start(), A, B
    saw_big_k_chunk = False
    for _ in range(80):
        if A.done and B.done:
            break
        stamped = _stamp(act.frames, rung_for(tx.k))  # cut by the sender, stamp its k's rung
        # Did the initiator just fly a k=1458 chunk? (payload larger than any k=972 chunk).
        if tx is A:
            for f in act.frames:
                if f.type is FrameType.DATA and len(f.payload) > Frame.max_payload_bytes(K_SMALL):
                    saw_big_k_chunk = True
        nxt = rx.on_burst(stamped, 16.0, None)
        if rx is A:                                   # the station records the intent each turn
            A.rechunk(K_BIG)
        act, tx, rx = nxt, rx, tx

    assert B.received_data() == payload, "the transfer must still deliver bit-exact"
    assert A.done and B.done
    assert A.k == K_BIG, "the session never re-cut to rung 0's block"
    assert saw_big_k_chunk, "rung 0 never flew a k=1458 chunk -- rechunk still starved"


# --------------------------------------------------------------------------- #
# Task 1.3 (review T4): the ON_BURST SNR CONTRACT (turn side).
#
# ON_BURST SNR CONTRACT: the station passes the measured SNR to on_burst UNCHANGED,
# including NaN from a silent window. TurnSession must ignore (not store, not report) any
# measurement that is non-finite OR comes from a window where zero frames decoded; wire
# frames then carry the last REAL measurement. No layer may fabricate a numeric SNR that
# was not measured (review T4: a fabricated snr_q=0.0 collapsed the peer's rate).
# --------------------------------------------------------------------------- #

def test_all_lost_window_does_not_overwrite_the_last_real_snr():
    """After an all-lost window, the next frame carries the LAST REAL snr, not 0."""
    from arq.frame import dequantize_snr
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * 50, session_id=7, compress=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)],
               12.0, 0.3)
    assert A._last_snr == pytest.approx(12.0)
    # An all-lost window. The station passes its raw measurement -- 0.0 today (a fabricated
    # NaN->0.0 map). The contract: a zero-frames window must not move _last_snr.
    A.on_burst([], 0.0, None)
    ka = A._frame(FrameType.KEEPALIVE, end_of_turn=True)
    assert dequantize_snr(ka.snr_q) == pytest.approx(12.0), \
        "an empty window fabricated snr_q=0.0 -- the T4 defect"


def test_nan_snr_from_a_silent_window_is_ignored_not_stored():
    """The contract path: the station passes NaN UNCHANGED for a silent window. The session
    must ignore it -- and never crash quantizing NaN (current code raises ValueError)."""
    from arq.frame import dequantize_snr
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * 50, session_id=7, compress=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)],
               9.5, 0.3)
    A.on_burst([], float("nan"), None)             # NaN passed unchanged, per the contract
    ka = A._frame(FrameType.KEEPALIVE, end_of_turn=True)   # must not raise on NaN
    assert dequantize_snr(ka.snr_q) == pytest.approx(9.5), "NaN must not overwrite the real SNR"


def test_a_decoded_window_still_updates_the_snr():
    """The guard must not freeze telemetry: a window that DID decode frames updates it."""
    from arq.frame import dequantize_snr
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * 50, session_id=7, compress=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)],
               3.0, 0.3)
    # A real reception at a new SNR must be adopted.
    A.on_burst([Frame(type=FrameType.ACK, session_id=7, ack_seq=0, end_of_turn=True)],
               7.5, 0.2)
    ka = A._frame(FrameType.KEEPALIVE, end_of_turn=True)
    assert dequantize_snr(ka.snr_q) == pytest.approx(7.5)


# --------------------------------------------------------------------------- #
# WS1 1.3 completed at the wire (frame v4 §2.3): the snr_q UNKNOWN sentinel.
# WS1 fixed the code side (never overwrite _last_snr from a zero-decode window). v4 gives the
# wire a genuine "no measurement" codepoint (SNR_UNKNOWN=0x80), so a recovery frame after a
# silent window carries None, not a fabricated/stale number, and the peer keeps its rung.
# --------------------------------------------------------------------------- #

def test_no_measurement_yet_sends_the_snr_unknown_sentinel():
    """Before any real SNR is measured, the wire carries SNR_UNKNOWN, not a fabricated 0.0.

    A fresh session has no measurement of its path. The T4 defect stamped a fabricated snr_q for
    0.0 dB, which crashed the peer's rate to the anchor. v4's sentinel says "I have no SNR for
    your path" — the peer reads it as None and keeps its current rung (§2.3, WS1 1.3's wire half).
    """
    from arq.frame import dequantize_snr, SNR_UNKNOWN
    A = TurnSession(TurnRole.INITIATOR, data=b"", session_id=7)
    connect = A.start().frames[0]
    assert connect.snr_q == SNR_UNKNOWN, \
        "a session with no measurement must send the sentinel, not a fabricated 0.0"
    assert dequantize_snr(connect.snr_q) is None, "the peer reads it back as None (keep the rung)"


def test_all_lost_window_before_any_real_measurement_stays_unknown():
    """An all-lost window with no prior real measurement carries the sentinel, not 0.0."""
    from arq.frame import dequantize_snr, SNR_UNKNOWN
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * 50, session_id=7, compress=False)
    A.on_burst([], 0.0, None)          # a silent window, no real measurement ever taken
    ka = A._frame(FrameType.KEEPALIVE, end_of_turn=True)
    assert ka.snr_q == SNR_UNKNOWN, "no real measurement -> the wire says unknown, never 0.0"
    assert dequantize_snr(ka.snr_q) is None


def test_a_real_measurement_replaces_the_sentinel_with_a_real_value():
    """Once a window decodes, the wire carries the real snr_q, not the sentinel."""
    from arq.frame import dequantize_snr, SNR_UNKNOWN
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * 50, session_id=7, compress=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)], 11.0, 0.3)
    ka = A._frame(FrameType.KEEPALIVE, end_of_turn=True)
    assert ka.snr_q != SNR_UNKNOWN, "a real measurement must carry a real snr_q"
    assert dequantize_snr(ka.snr_q) == pytest.approx(11.0)


def test_peer_reads_the_sentinel_as_no_report_and_does_not_rate_crash():
    """The peer receiving an unknown-SNR frame reads None (keep the current rung), not 0.0.

    The consuming end: a station whose peer sends a sentinel-SNR frame must see
    ``peer_snr_db is None`` — the value ``AdaptiveLink.on_peer_report`` reads as "no report",
    keeping the current rung, rather than a fabricated 0.0 that would crash the TX rate to the
    anchor (§2.3, review T4).
    """
    from arq.frame import SNR_UNKNOWN
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    # An admitted CONNECT whose sender has no measurement carries the sentinel.
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True,
                      snr_q=SNR_UNKNOWN)])
    assert B.heard_from_peer, "the CONNECT was heard"
    assert B.peer_snr_db is None, \
        "a sentinel snr_q must read back as None (keep the rung), never a fabricated 0.0"


# --------------------------------------------------------------------------- #
# Task 1.13 (review, turn.py:533/662): session hygiene.
#
# IDLE bypassed the session-id filter for ALL frame types, so a foreign DATA/DISCONNECT
# was absorbed and answered, and its payload contaminated the next real transfer. And
# CONNECT did not clear the receive state, so pre-session contamination -- or a mid-session
# reconnect -- concatenated transfers. IDLE must admit ONLY CONNECT through the bypass, and
# CONNECT must reset all transfer-scoped receive state.
# --------------------------------------------------------------------------- #

def test_idle_admits_only_connect_through_the_session_bypass():
    """A foreign DATA/DISCONNECT in IDLE must not be absorbed or answered."""
    # sid 42 = the IDLE station's own placeholder id: a false frame that happens to carry it
    # must be refused too (false_accept_2026-09-27.md -- it used to push IDLE into LINGER).
    for ftype, sid in [(t, s) for t in (FrameType.DATA, FrameType.DISCONNECT,
                                        FrameType.KEEPALIVE, FrameType.ACK)
                       for s in (99, 42)]:
        B = TurnSession(TurnRole.RESPONDER, session_id=42)
        stray = Frame(type=ftype, session_id=sid, seq=0, payload=b"STRAY",
                      end_of_turn=True)
        act = B.on_burst([stray])
        assert B.state is TurnState.IDLE, f"{ftype.name} moved us out of IDLE"
        assert B._rx_buf == [], f"{ftype.name} contaminated the receive buffer"
        assert act.frames == [], f"a foreign {ftype.name} in IDLE was answered"


def test_stray_data_then_connect_delivers_a_clean_payload():
    """Task 1.13 failing-then-green: stray DATA before a CONNECT must not contaminate."""
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    # Stray foreign DATA arrives on a shared frequency while we sit IDLE.
    B.on_burst([Frame(type=FrameType.DATA, session_id=99, seq=0, payload=b"STRAY",
                      end_of_turn=True)])
    # Now a legitimate session opens and sends its own DATA.
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True)])
    B.on_burst([Frame(type=FrameType.DATA, session_id=7, seq=0, payload=b"CLEAN",
                      end_of_turn=True)])
    assert B.received_data() == b"CLEAN", "pre-session stray contaminated the delivery"


def test_connect_clears_all_receive_state():
    """CONNECT resets _rx_buf, _rx_ooo, _rx_compressed, _rx_rate_idx and _rx_expected."""
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True)])
    # Contaminate every transfer-scoped field. seq 0 delivers (fills _rx_buf); seq 5 is held
    # past the hole at 1 (fills _rx_ooo). Both carry compressed=True and rate_idx=5.
    B.on_burst([Frame(type=FrameType.DATA, session_id=7, seq=0, payload=b"OLD",
                      compressed=True, rate_idx=12, end_of_turn=True)])
    B.on_burst([Frame(type=FrameType.DATA, session_id=7, seq=5, payload=b"OOO",
                      compressed=True, rate_idx=12, end_of_turn=True)])   # held past hole at 1
    assert B._rx_buf and B._rx_ooo and B._rx_compressed and B._rx_rate_idx is not None
    # A fresh CONNECT (peer restarted) must wipe all of it.
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True)])
    assert B._rx_buf == []
    assert B._rx_ooo == {}
    assert B._rx_compressed is False
    assert B._rx_rate_idx is None
    assert B._rx_expected == 0


def test_reconnect_mid_transfer_delivers_only_the_second_transfer():
    """A mid-session CONNECT with the same id = peer restarted = full rx reset; the two
    transfers must not concatenate.

    On CURRENT code this delivers b'XFER1-AXFER2'."""
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True)])
    B.on_burst([Frame(type=FrameType.DATA, session_id=7, seq=0, payload=b"XFER1-A",
                      end_of_turn=True)])
    # Peer restarts and re-CONNECTs on the same id.
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True)])
    B.on_burst([Frame(type=FrameType.DATA, session_id=7, seq=0, payload=b"XFER2",
                      end_of_turn=True)])
    assert B.received_data() == b"XFER2", "reconnect concatenated the two transfers"


# --------------------------------------------------------------------------- #
# Fable adversarial review 2026-08-29 (the WS1 changes): three MUST-FIX defects.
#
# ISSUE 1  The pending re-cut applied at an UNSOUND safe point. A timeout clears _sent
#          WITHOUT an ack, and on a lost-ack turn the peer may have DELIVERED the burst, so
#          the ends disagree on the byte count. Re-cutting there restarts the stream behind
#          the receiver's _rx_expected -> silent corruption (repro: k 972->1458, burst
#          delivered, ack lost -> 1642/2008 B, only a 666 B correct prefix, both DONE). Fix
#          then: only _consume_ack's clear is a safe point. Since v7 (byte offsets) every
#          re-cut is safe and the receiver places each frame by its offset.
# ISSUE 2  The stale-ack guard scaled with QUEUE LENGTH, so a long queue failed open: a
#          queue of 260 with an 8-chunk stale ack spuriously retired 248 undelivered chunks.
#          Stale ack_seq is DESIGNED (M8 verbatim replay carries a cached ack_seq). Fix:
#          bound genuine forward progress by the in-flight span -- the peer cannot have
#          received a chunk we never sent.
# ISSUE 3  The ON_BURST SNR store was gated on the UNFILTERED heard list, so a decoded
#          FOREIGN-session frame updated _last_snr with the other pair's signal. Covered by
#          test_foreign_session_snr_is_not_stored below (and the IDLE case).
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("drop", [
    lambda step, i, f: (step % 7 == 3 and i % 3 == 0),      # periodic, correlated within a turn
    lambda step, i, f: ((step * 5 + i * 3) % 11 == 0),      # a different, denser pattern
])
def test_300_chunk_transfer_past_the_wrap_delivers_bit_exact(drop):
    """Addition 5a (review 2026-08-29): a long transfer under two loss patterns must deliver
    bit-exact with a clean close. Crosses the 16-bit offset wrap (v7; v5's was the mod-256 chunk
    index) while exercising the stale-ack guard (issue 2)."""
    rng = np.random.default_rng(2029)
    payload = bytes(rng.integers(0, 256, 70_000, dtype=np.uint8))   # past 2^16 bytes at k=972
    cfg = TurnConfig(max_burst_frames=12, max_burst_retries=60)
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=5, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=5, config=cfg)
    run(A, B, drop=drop, max_steps=4000)
    assert B.received_data() == payload, "silent loss/corruption across the seq wrap"
    assert A.done and B.done, "the session did not close cleanly"


def test_stale_ack_on_a_long_queue_retires_nothing():
    """Addition 5b, issue 2: a long queue plus a wrapped stale ack must retire NOTHING.

    Genuine forward progress is bounded by the in-flight span, not the queue length. Only a
    small first burst is on air; a stale ack whose forward distance exceeds that span (but
    fits under the OLD `len(queue)+SACK_WIDTH` bound) must be rejected as a wrapped old ack.
    On CURRENT (pre-fix) code this spuriously retired ~200 undelivered chunks."""
    payload = bytes((i % 256) for i in range(CHUNK * 260))   # exactly 260 chunks, a long queue
    # end_to_end_crc=False: this pins the chunk boundaries of the raw message against a hand-driven peer
    # that never sends a capability byte, so the CRC-32 trailer (owner gate 2026-09-28) would add a
    # chunk the test is not about. The trailer has its own tests in test_stream_integrity.py.
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, compress=False,
                    end_to_end_crc=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    first = A._send_turn().frames                      # a small first burst (airtime-bounded)
    n_sent = len([f for f in first if f.type is FrameType.DATA])
    assert A.pending == 260 and n_sent < 260, "queue must be long, burst small"
    before = A.pending
    # A wrapped stale ack: 200 chunks' worth of bytes forward from lo=0. That is far past the
    # in-flight span (~10 chunks), but under the discredited len(queue)+8 bound. It must retire 0.
    stale = Frame(type=FrameType.ACK, session_id=7, ack_seq=200 * CHUNK, seq=0, end_of_turn=True)
    A.on_burst([stale])
    assert A.pending == before, \
        f"stale ack retired {before - A.pending} chunks the peer never received"


def test_a_recut_on_a_timeout_keeps_the_transfer_exact():
    """Addition 5c, issue 1: a delivered-but-ack-lost turn followed by a re-cut.

    Faithful to the reviewer's repro: burst 1 is delivered to B in full, but B's ack is lost.
    The station records a k-change (rung moved to 0, k=1458) that same turn, then the initiator
    times out and resends. Under v5's chunk index a re-cut here restarted the stream behind B's
    frontier (1642/2008 B delivered with only a 666 B correct prefix, both ends DONE), so it had
    to defer. Under byte offsets it lands at once and B discards what it already holds."""
    K_BIG = 1458
    kof = lambda r: {0: K_BIG}.get(r, 972)
    rung_for = lambda k: 0 if k == K_BIG else 1
    cfg = TurnConfig(frame_airtime_s=1.3, max_burst_frames=6, adaptive_burst=False,
                     k_of_rate=kof)
    payload = bytes(range(251)) * 8                    # 2008 B
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=972, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=972, config=cfg, compress=False)

    act = A.start()
    act_b = B.on_burst(_stamp(act.frames, 8), 10.0, None)
    act_a = A.on_burst(_stamp(act_b.frames, 8), 10.0, None)     # burst 1, cut at k=972

    # Burst 1 delivered to B in full...
    act_b = B.on_burst(_stamp(act_a.frames, rung_for(A.k)), 10.0, None)
    assert B._rx_expected == 6 * Frame.max_payload_bytes(972), "burst 1 must be delivered to B in full"
    # ...but B's ack is LOST, and the station recorded a k-change this turn.
    A.rechunk(K_BIG)
    act_a = A.on_burst([], 10.0, None)                 # TIMEOUT: _sent cleared, resend
    assert A.k == K_BIG, "a re-cut is safe in flight and lands at once"

    act_b = B.on_burst(_stamp(act_a.frames, rung_for(A.k)), 10.0, None)
    for _ in range(80):
        if A.done and B.done:
            break
        act_a = (A.on_burst(_stamp(act_b.frames, rung_for(A.k)), 10.0, None)
                 if act_b.frames else A.on_burst([], 10.0, None))
        A.rechunk(K_BIG)
        act_b = (B.on_burst(_stamp(act_a.frames, rung_for(A.k)), 10.0, None)
                 if act_a.frames else B.on_burst([], 10.0, None))

    assert B.received_data() == payload, "silent corruption from a timeout-path re-cut"
    assert A.done and B.done


def test_foreign_session_snr_is_not_stored():
    """Issue 3: a decoded FOREIGN-session frame must not update _last_snr.

    The SNR store is gated on the FILTERED own-session frames, not the raw heard list. A
    decoded foreign frame (different session id) is dropped by the filter, so it must not move
    our telemetry -- mid-session (12.0 stays 12.0, not 25.0) nor in IDLE (an unmeasured session
    stays unmeasured -- None -- never a fabricated number, frame v4 §2.3)."""
    from arq.frame import dequantize_snr
    A = TurnSession(TurnRole.INITIATOR, data=b"x" * 50, session_id=7, compress=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)], 12.0, 0.3)
    assert A._last_snr == pytest.approx(12.0)
    # A foreign pair's frame decodes in our window at 25 dB; it is filtered out by id.
    A.on_burst([Frame(type=FrameType.DATA, session_id=99, seq=0, payload=b"FOREIGN",
                      end_of_turn=True)], 25.0, 0.9)
    assert A._last_snr == pytest.approx(12.0), "a foreign frame overwrote our SNR (issue 3)"
    ka = A._frame(FrameType.KEEPALIVE, end_of_turn=True)
    assert dequantize_snr(ka.snr_q) == pytest.approx(12.0), "the foreign SNR reached the wire"

    # IDLE: a decoded foreign frame must not set _last_snr either (no CONNECT admitted). An
    # unmeasured session stays None -- the wire then carries the SNR_UNKNOWN sentinel, not a
    # fabricated 0.0 from a foreign pair's signal (frame v4 §2.3).
    from arq.frame import SNR_UNKNOWN
    B = TurnSession(TurnRole.RESPONDER, session_id=42)
    B.on_burst([Frame(type=FrameType.DATA, session_id=99, seq=0, payload=b"X",
                      end_of_turn=True)], 30.0, 1.0)
    assert B.state is TurnState.IDLE
    assert B._last_snr is None, "a foreign frame set SNR in IDLE (issue 3)"
    assert B._frame(FrameType.KEEPALIVE).snr_q == SNR_UNKNOWN, \
        "an unmeasured session must send the sentinel, not a foreign pair's fabricated value"


def test_action_exposes_the_k_a_burst_was_built_at():
    """Addition 4: TurnAction.built_k names the block size the DATA in the burst was cut at.

    The ladder can move between the turn that builds a burst and the turn that keys it, so the
    transmitter reads the built k from the action rather than assume it equals the session's
    current k. A control-only / IDLE burst carries no ladder-cut payload, so built_k is 0 there."""
    K_BIG = 1458
    kof = lambda r: {0: K_BIG}.get(r, 972)
    cfg = TurnConfig(frame_airtime_s=1.3, max_burst_frames=6, adaptive_burst=False,
                     k_of_rate=kof)
    payload = bytes(range(200)) * 10                   # 2000 B
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=972, config=cfg,
                    compress=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])

    act = A._send_turn()                               # first DATA burst, cut at k=972
    assert any(f.type is FrameType.DATA for f in act.frames)
    assert act.built_k == 972, "built_k must name the cut this burst flew at"

    # Drain the queue to force an IDLE burst; built_k must then be 0 (no ladder-cut payload).
    A._tx_queue = []
    idle = A._send_turn()
    assert all(f.type is not FrameType.DATA for f in idle.frames)
    assert idle.built_k == 0, "an IDLE/control burst carries no ladder-cut payload"

    # A default-constructed action (control-only path) also reports 0.
    assert TurnAction().built_k == 0

    # After a re-cut, built_k tracks the NEW cut, and it can differ from the burst already built:
    # build at k=972, re-cut to 1458 with that burst in flight, and build again.
    B = TurnSession(TurnRole.INITIATOR, data=payload, session_id=8, k=972, config=cfg,
                    compress=False)
    B.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=8, end_of_turn=True)])
    first = B._send_turn()                             # k=972 burst in flight
    assert B.rechunk(K_BIG) is True and B.k == K_BIG, "a re-cut is safe in flight and lands at once"
    assert first.built_k == 972, "the burst already built keeps the k it was cut at"
    act2 = B._send_turn()
    if any(f.type is FrameType.DATA for f in act2.frames):
        assert act2.built_k == K_BIG, "built_k must follow the landed re-cut"


# --------------------------------------------------------------------------- #
# The two transitions v5's quiet probe existed for (F2 stage 2, deleted 2026-11-09 with the
# chunk index): a downshift off a rung-0 burst the receiver cannot decode, and stale acks while
# data flies. Under byte offsets neither needs a probe: the re-cut lands at once, and an ack
# behind the sender's frontier retires nothing. Both must still deliver bit-exact.
# --------------------------------------------------------------------------- #

def test_a_downshift_off_an_undecodable_burst_recuts_at_once_and_delivers():
    """A rung-0 burst the receiver cannot decode, then a downshift. v5 deadlocked here without
    its quiet probe (444/10040 B, `radio/tests/test_station_transition.py`)."""
    K_SMALL, K_BIG = 972, 1458
    kof = lambda r: {0: K_BIG}.get(r, K_SMALL)
    rung_for = lambda k: 0 if k == K_BIG else 1
    cfg = TurnConfig(frame_airtime_s=1.3, max_burst_frames=6, adaptive_burst=False,
                     k_of_rate=kof)
    payload = bytes(range(251)) * 8                    # 2008 B
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=K_BIG, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=K_SMALL, config=cfg, compress=False)

    act = A.start()
    act_b = B.on_burst(act.frames, 10.0, None)
    act_a = A.on_burst(act_b.frames, 10.0, None)       # burst 1, cut at k=1458 (rung 0)
    assert act_a.built_k == K_BIG and any(f.type is FrameType.DATA for f in act_a.frames)
    act_b = B.on_burst([None] * len(act_a.frames), 10.0, None)   # B cannot decode rung 0
    assert A.rechunk(K_SMALL) is True and A.k == K_SMALL, "the re-cut lands with the burst in flight"
    act_a = A.on_burst(act_b.frames, 10.0, None)
    data = [f for f in act_a.frames if f.type is FrameType.DATA]
    assert data and all(len(f.payload) <= Frame.max_payload_bytes(K_SMALL) for f in data), \
        "the next DATA flies the new cut, not a probe"
    for _ in range(80):
        if A.done and B.done:
            break
        act_b = B.on_burst(_stamp(act_a.frames, rung_for(A.k)), 10.0, None)
        act_a = A.on_burst(act_b.frames, 10.0, None)
        A.rechunk(K_SMALL)
    assert A.done and B.done
    assert B.received_data() == payload


def test_stale_acks_while_data_flies_never_corrupt_a_recut():
    """The directed depth-1 attack on v5's escape: B commits 4 chunks of a 6-chunk burst and its
    ack(4 chunks) is replayed stale while the sender re-cuts and keeps sending. An ack behind
    the sender's frontier retires nothing, and offsets place every frame, so delivery stays exact."""
    K_SMALL, K_BIG = 972, 1458
    kof = lambda r: {0: K_BIG}.get(r, K_SMALL)
    rung_for = lambda k: 0 if k == K_BIG else 1
    cfg = TurnConfig(frame_airtime_s=1.3, max_burst_frames=6, adaptive_burst=False,
                     k_of_rate=kof)
    payload = bytes(range(251)) * 8
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=K_SMALL, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=K_SMALL, config=cfg, compress=False)

    act = A.start()
    act_b = B.on_burst(act.frames, 10.0, None)
    act_a = A.on_burst(act_b.frames, 10.0, None)       # burst 1: chunks 0..5 at k=972
    data1 = [f for f in act_a.frames if f.type is FrameType.DATA]
    assert [f.seq for f in data1] == [i * CHUNK for i in range(6)]
    act_b = B.on_burst(_stamp(data1[:4], rung_for(A.k)), 10.0, None)
    assert B._rx_expected == 4 * CHUNK
    act_b = B.on_burst([], 10.0, None)                 # B's listen window expires -> ack(4 chunks)
    stale = act_b.frames[-1]
    assert stale.ack_seq == 4 * CHUNK
    assert A.rechunk(K_BIG) is True, "the re-cut lands with the burst in flight"
    act_a = A.on_burst([stale, stale, stale], 10.0, None)
    for _ in range(3):                                 # the stale ack keeps arriving while data flies
        act_b = B.on_burst(_stamp(act_a.frames, rung_for(A.k)), 10.0, None)
        act_a = A.on_burst([stale] + list(act_b.frames), 10.0, None)
    for _ in range(120):
        if A.done and B.done:
            break
        act_b = B.on_burst(_stamp(act_a.frames, rung_for(A.k)), 10.0, None)
        act_a = A.on_burst(act_b.frames, 10.0, None)
        A.rechunk(K_BIG)
    assert A.done and B.done
    assert B.received_data() == payload


# --------------------------------------------------------------------------- #
# WS3 / frame v4 stage 3.3c — CONNECT-payload handshake fields:
#   callsign (§1.2/§2.7), capabilities (§2.6), doppler-operand NEGOTIATED-MIN (§1.5/§3.1).
# The CONNECT/CONNECT_ACK payload grows from 3 timing bytes to
#   3 timing + 1 caps + 1 operand + 1 len + <=12 callsign  (<=18 B, inside k=972 / 110 B max).
# --------------------------------------------------------------------------- #

from arq.turn import (CALLSIGN_MAX_LEN, CAP_ANNOUNCED_COUNT, CAP_CALIBRATED_FAMILY,  # noqa: E402
                      CAP_DOPPLER_OPERAND, CAP_STREAM_COMPLETE, CAP_V4)


def _handshake(A, B):
    """Drive exactly the CONNECT -> CONNECT_ACK round trip and return the two actions."""
    connect = A.start()
    connect_ack = B.on_burst(connect.frames)
    A.on_burst(connect_ack.frames)     # initiator absorbs the CONNECT_ACK (learns B's fields)
    return connect, connect_ack


# ---- callsign: the owner-flagged real-call-set round trip (§2.7) ----------- #

# The owner's real call set plus international examples. Each must round-trip intact through
# the CONNECT payload (frame v4 §2.7 ratifies 12 bytes as the size). JA1CALL is the owner's call.
_REAL_CALLS_FIT = [
    "JA1CALL",        # owner base call (JA, 6)
    "JA1CALL/1",      # portable, area 1 (8)
    "JA1CALL/MM",     # maritime mobile (9)
    "JA1CALL/QRP",    # low power (10)
    "W1AW",          # ARRL HQ, shortest US (4)
    "G0ABC",         # UK (5)
    "VK2DEF/P",      # Australian portable (8)
    "DL1ABC/QRP",    # German QRP (10)
    "3DA0AB",        # Eswatini, numeric prefix (6)
    "SV2ABC/A",      # alternate location (8)
    "ZL4AAA/MM",     # NZ maritime mobile (9)
    "VP8ABC/QRP",    # Falklands special QRP (10)
    "OH2BH/1",       # Finland portable (7)
    "II0WRTC",       # special-event / contest, 7 chars (fits)
]


@pytest.mark.parametrize("call", _REAL_CALLS_FIT)
def test_callsign_round_trips_over_the_real_call_set(call):
    """Every real call <= 12 chars survives the CONNECT payload bit-exact, both directions.

    Owner-flagged acceptance: prove 12 B is the right size for the owner's own call and its
    portable/QRP/MM variants plus international examples.
    """
    assert len(call) <= CALLSIGN_MAX_LEN, "this fixture is the FITS set"
    A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign=call)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, callsign="JA9ZZZ")
    _handshake(A, B)
    # B read A's callsign off the CONNECT; A read B's off the CONNECT_ACK.
    assert B.peer_callsign == call, f"initiator call {call!r} did not reach the responder"
    assert A.peer_callsign == "JA9ZZZ", "responder call did not reach the initiator"


def test_callsign_longest_fitting_is_exactly_12_bytes():
    """A 12-char call is the longest that rides intact; a realistic /MM QRP-style string fits."""
    longest = "VP8ABC/MM/QR"       # 12 chars, contrived to sit at the boundary
    assert len(longest) == CALLSIGN_MAX_LEN
    A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign=longest)
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    _handshake(A, B)
    assert B.peer_callsign == longest, "the boundary-length call must round-trip whole"


def test_callsign_over_12_chars_truncates_with_a_warning_not_silently():
    """A call > 12 chars TRUNCATES-WITH-WARNING (frame v4 §2.7) — never a silent drop.

    Documents the shortest realistic call that overflows: a 13-char special-event/contest call.
    """
    too_long = "JA1ABC/QRP/MM"     # 13 chars: a six-character call with two suffixes -> overflows
    assert len(too_long) == 13
    with pytest.warns(UserWarning, match="TRUNCATED"):
        A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign=too_long)
    # Stored (and therefore flown) form is the 12-byte prefix, not the whole string.
    assert A.callsign == too_long[:CALLSIGN_MAX_LEN]
    assert len(A.callsign) == CALLSIGN_MAX_LEN
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    _handshake(A, B)
    assert B.peer_callsign == too_long[:CALLSIGN_MAX_LEN]


def test_callsign_is_uppercased_and_filtered_to_the_wire_alphabet():
    """Lowercase is normalized; characters outside A-Z/0-9/'/' are dropped (warned)."""
    A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign="ja1call")
    assert A.callsign == "JA1CALL", "callsign must be uppercased for the wire"
    with pytest.warns(UserWarning, match="outside"):
        A2 = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign="JA1-CALL!")
    assert A2.callsign == "JA1CALL", "illegal chars dropped, legal ones kept"


def test_empty_callsign_default_still_opens_and_closes_the_session():
    """The station passes no callsign yet, so it defaults to empty — the handshake must
    still open AND the whole session must deliver and close (station-sim invariant)."""
    A = TurnSession(TurnRole.INITIATOR, data=MSG, session_id=7, compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    assert A.callsign == "" and B.callsign == ""
    run(A, B)
    assert A.done and B.done and B.received_data() == MSG
    assert A.peer_callsign == "" and B.peer_callsign == ""


def test_a_garbage_callsign_field_unpacks_to_the_wire_alphabet_within_12():
    """v5's addressed CONNECT packs the callsign base 38 in a fixed 8 bytes (W-v5 B4), so v4's
    lying length byte is gone; what is left to pin is that any 8 bytes read back as at most
    CALLSIGN_MAX_LEN characters of the wire alphabet, never raising."""
    import string
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    for field in (b"\xff" * 8, b"\x00" * 8, bytes(range(8)), b"\x80" + b"\x00" * 7):
        payload = bytes([WIRE_REVISION, CAP_V4, 255]) + b"\x00\x00" + field
        B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True,
                          payload=payload)])
        assert len(B.peer_callsign) <= CALLSIGN_MAX_LEN
        assert set(B.peer_callsign) <= set(string.ascii_uppercase + string.digits + "/")


def test_a_malformed_callsign_is_sanitized_before_it_is_packed():
    """A malformed own callsign (lowercase, a hyphen the wire alphabet forbids) is sanitized at
    construction, so it packs and the peer reads the sanitized form (nit 2, on the v5 payload)."""
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")   # the drop-warning is expected; content is the point
        A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign="ja1-call")
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True,
                      payload=A._connect_payload())])
    assert B.peer_callsign == "JA1CALL", "received callsign was not the sanitized one"


# ---- capabilities: advertise + record the peer's (§2.6) -------------------- #

def test_capabilities_are_advertised_and_the_peer_records_them():
    """A v4 station advertises announced_count | doppler_operand | stream_complete; the peer
    records the intersection basis. Bit 3, reserved for WS4's robust control and never set, became the
    calibrated family in A13 (owner 2026-12-11): a session advertises it unless the station is in limp mode."""
    A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7)
    B = TurnSession(TurnRole.RESPONDER, session_id=7)
    _handshake(A, B)
    for peer in (A.peer_capabilities, B.peer_capabilities):
        assert peer & CAP_ANNOUNCED_COUNT
        assert peer & CAP_DOPPLER_OPERAND
        assert peer & CAP_STREAM_COMPLETE
        assert peer & CAP_CALIBRATED_FAMILY
    assert A.peer_capabilities == CAP_V4 | CAP_CALIBRATED_FAMILY and B.peer_capabilities == CAP_V4 | CAP_CALIBRATED_FAMILY


# ---- doppler-operand: NEGOTIATED-MIN kills the --doppler pair-mismatch trap - #

def _rung_pair(sess_declared_a, sess_declared_b):
    """Two sessions with declared operands; return (A.negotiated, B.negotiated) after connect."""
    A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7,
                    declared_doppler=sess_declared_a)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, declared_doppler=sess_declared_b)
    _handshake(A, B)
    return A, B


def test_doppler_operand_negotiates_to_the_min_of_the_two_declarations():
    """NEGOTIATED-MIN (§3.1): both ends agree on min(declared_a, declared_b)."""
    A, B = _rung_pair(0.1, 0.3)
    assert A.negotiated_doppler_hz == 0.1
    assert B.negotiated_doppler_hz == 0.1
    # Symmetric regardless of who declared the smaller value.
    A2, B2 = _rung_pair(0.5, 0.2)
    assert A2.negotiated_doppler_hz == 0.2 and B2.negotiated_doppler_hz == 0.2


def test_doppler_mismatch_pair_now_agrees_where_the_trap_split_them():
    """The exact trap: one end declares 0.1 Hz, the other None (forgot --doppler).

    Pre-v4 each end fed the link its OWN --doppler, so a boundary-SNR path predicted two
    different rungs (a persistent tx/rx split). With the wire operand both ends compute the
    SAME negotiated value -> the split is impossible by construction.
    """
    A, B = _rung_pair(0.1, None)     # B "forgot the flag"
    # min(0.1, None) -> the declared one wins on either side; both ends see 0.1.
    assert A.negotiated_doppler_hz == 0.1
    assert B.negotiated_doppler_hz == 0.1, "the trap: B must NOT fall back to its own None"
    assert A.negotiated_doppler_hz == B.negotiated_doppler_hz, "no split — the trap is dead"


def test_negotiated_operand_drives_the_same_rung_on_both_ends():
    """The consumer proof: feed each end's negotiated operand into the SAME rate rule and it
    picks the same rung — the exact split the --doppler trap produced, now closed.

    A boundary-adjacent SNR where the good-channel rung is Doppler-gated: at 0.1 Hz the wider
    rung unlocks, at unknown/None Doppler it stays locked. Pre-v4 the None end predicted the
    locked rung and the 0.1 end the unlocked one -> a persistent tx/rx split.
    """
    from arq.link import AdaptiveLink
    A, B = _rung_pair(0.1, None)
    op_a, op_b = A.negotiated_doppler_hz, B.negotiated_doppler_hz
    assert op_a == op_b, "operand must agree first"
    # Same deterministic rate rule (link._rung_for) fed the same SNR and the agreed operand.
    la, lb = AdaptiveLink(), AdaptiveLink()
    snr = 15.0
    la._path_doppler = op_a
    lb._path_doppler = op_b
    assert la._rung_for(snr) == lb._rung_for(snr), \
        "same SNR + agreed operand must pick the same rung — no split"
    # And prove the operand actually MATTERS at this SNR: the None-vs-0.1 split the trap
    # produced is real when the ends disagree.
    split_none, split_dop = AdaptiveLink(), AdaptiveLink()
    split_none._path_doppler = None
    split_dop._path_doppler = 0.1
    if split_none._rung_for(snr) == split_dop._rung_for(snr):
        pytest.skip("this SNR does not Doppler-gate a rung; the agreement proof still holds")
    # If they DO differ, negotiation collapsing both to op_a==op_b is exactly the fix.
    assert la._rung_for(snr) == lb._rung_for(snr)


# The rung-gate thresholds the negotiation must not straddle: a good-channel rung unlocks at
# Doppler <= 0.25 Hz, a moderate one at <= 0.5 Hz (arq/rate_control.py). The wire step is
# 0.05 Hz, so a raw-vs-quantized asymmetry of one step at these boundaries flips the rung.
_DOPPLER_BOUNDARY_PAIRS = [
    (None, 0.26),     # -> operands would be (0.25, 0.26) under the old raw-vs-wire min
    (0.26, 0.30),     # -> (0.26, 0.25): the reversed-role twin
    (None, 0.51),     # -> (0.5, 0.51): the 0.5 Hz (moderate) boundary
    (0.24, 0.25),     # straddles 0.25 exactly
    (0.25, 0.26),
    (0.49, 0.51),     # straddles 0.5
    (None, 0.25),     # None (measure-it) meets the exact good-channel cap
]
# SNRs bracketing the good/moderate crossovers where a rung is Doppler-gated.
_DOPPLER_BOUNDARY_SNRS = [9.0, 11.0, 12.0, 13.0, 16.0]


@pytest.mark.parametrize("da,db", _DOPPLER_BOUNDARY_PAIRS)
def test_negotiated_operand_agrees_at_the_rung_boundaries(da, db):
    """Regression for the 318-split quantization asymmetry (2026-08-30).

    The bug: negotiated_doppler_hz compared our RAW declared float against the peer's
    dequantized-from-wire copy, so min() could pick the raw value on one end and the quantized
    value on the other. At a rung threshold (0.25 / 0.5 Hz, wire step 0.05) the two ends then
    held DIFFERENT operands and predicted DIFFERENT rungs — the exact split this stage exists to
    kill. The fix quantizes our own operand to the wire grid before min(), so both ends agree.

    Grid-aligned declarations (0.1, 0.3) missed it; these boundary pairs are the ones that bite.
    """
    from arq.link import AdaptiveLink
    A, B = _rung_pair(da, db)
    op_a, op_b = A.negotiated_doppler_hz, B.negotiated_doppler_hz
    assert op_a == op_b, (
        f"operands split: declared ({da},{db}) -> ({op_a},{op_b}) — the raw-vs-wire bug")
    for snr in _DOPPLER_BOUNDARY_SNRS:
        la, lb = AdaptiveLink(), AdaptiveLink()
        la._path_doppler, lb._path_doppler = op_a, op_b
        assert la._rung_for(snr) == lb._rung_for(snr), (
            f"rung split at SNR {snr}: declared ({da},{db}) -> operands ({op_a},{op_b})")


def test_no_rung_split_across_the_full_boundary_sweep():
    """The 318-split sweep, generalized: no (declared_a, declared_b, SNR) combo may split.

    Sweeps declarations bracketing both Doppler caps (incl. None and the exact caps) against a
    band of SNRs, asserting BOTH ends predict the same rung for every combo. Before the wire-grid
    fix this found >100 splits; after it, zero — the acceptance criterion for the fix.
    """
    from arq.link import AdaptiveLink
    decls = [None, 0.0, 0.1, 0.24, 0.25, 0.26, 0.3, 0.4, 0.49, 0.5, 0.51, 0.6, 1.0]
    snrs = [6.0, 9.0, 12.0, 13.0, 16.0, 20.0]
    splits = []
    for da in decls:
        for db in decls:
            A, B = _rung_pair(da, db)
            op_a, op_b = A.negotiated_doppler_hz, B.negotiated_doppler_hz
            for snr in snrs:
                la, lb = AdaptiveLink(), AdaptiveLink()
                la._path_doppler, lb._path_doppler = op_a, op_b
                if la._rung_for(snr) != lb._rung_for(snr):
                    splits.append((da, db, op_a, op_b, snr))
    assert not splits, f"{len(splits)} rung splits remain, e.g. {splits[:5]}"


def test_operand_falls_back_when_peer_omits_the_capability():
    """If the peer does not advertise doppler_operand, negotiation does not apply and each
    end keeps its own declared value (the diagnosable fallback of §3.1, not a silent split)."""
    A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, declared_doppler=0.1)
    # A responder that advertises NO capabilities (a legacy/degraded peer).
    B = TurnSession(TurnRole.RESPONDER, session_id=7, declared_doppler=0.4)
    # Hand-build a CONNECT whose payload has only the wire-revision byte (no capabilities).
    connect = A.start()
    legacy = Frame(type=FrameType.CONNECT, session_id=7, end_of_turn=True,
                   payload=bytes([WIRE_REVISION]))
    B.on_burst([legacy])
    assert not (B.peer_capabilities & CAP_DOPPLER_OPERAND), "legacy peer advertised nothing"
    assert B.negotiated_doppler_hz == 0.4, "no agreement -> B keeps its own declared operand"


def test_larger_connect_payload_still_fits_the_anchor_block():
    """The v9 CONNECT payload (revision+caps+operand+target+packed callsign) fits k=972, and the CONNECT_ACK's with its
    three measured bytes fills the 232-bit robust CONNECT block exactly."""
    A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign="JA1CALL/QRP",
                    declared_doppler=0.1)
    payload = A._connect_payload()
    # 1 revision + 1 caps + 1 operand + 2 target + 8 packed callsign = 13 B, whatever the callsign.
    assert len(payload) == ADDRESSED_PAYLOAD_LEN == 13
    B = TurnSession(TurnRole.RESPONDER, session_id=7, callsign="JA1CALL/QRP")
    assert len(B._connect_payload()) == CONNECT_ACK_PAYLOAD_LEN == 16 == Frame.max_payload_bytes(232)
    assert len(payload) <= Frame.max_payload_bytes(972), "CONNECT payload overruns the anchor"
    # And it truly serializes at the anchor block without raising.
    Frame(type=FrameType.CONNECT, session_id=7, payload=payload).to_bits(972)


# --------------------------------------------------------------------------- #
# The burst the session builds must be one the rung can actually key.
#
# `rechunk` used to carry only the block size. That is half of what a rung is: the floor
# family's acquisition locates exactly ONE frame, so rungs 4/5/6 key one frame per
# key-down while the coherent rungs key up to 64. A session that re-cut to k=96 and then
# sized its burst from `cfg.max_burst_frames` handed 11 frames to a rung that could key
# one, and `RungLink.transmit_burst` refused it -- `ValueError: rung robust-crawl-establish
# is floor mode`. It crashed `run_acceptance.py` section E at -2 dB, the SNR where rate
# control first drops to the crawl rungs, and it was invisible to the block-boundary guard
# in `AdaptiveLink.transmit` because `k` agreed: only the burst LENGTH was wrong.
#
# The class is the one CLAUDE.md names -- two codebases describing one system with nothing
# checking they agree -- so the guard below is a cross-assert over the whole ladder, not a
# single regression pin.
# --------------------------------------------------------------------------- #

K_CRAWL, CRAWL_BURST = 96, 1


def _queued(data_bytes=3000, k=K_SMALL):
    """An initiator with a deep queue and a current ack, so a re-cut applies immediately."""
    data = bytes(np.random.default_rng(3).integers(0, 256, data_bytes, dtype=np.uint8))
    A = TurnSession(TurnRole.INITIATOR, data=data, session_id=7, k=k,
                    config=TurnConfig(frame_airtime_s=1.5), compress=False)
    A.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    return A


def _data_frames(A):
    return [f for f in A._send_turn().frames if f.type is FrameType.DATA]


def test_rechunk_bounds_the_burst_to_what_the_rung_can_key():
    """The crash, reduced: a crawl rung must never be handed a multi-frame burst.

    The contrast is the point -- the same queue, the same config, the only difference the
    rung the cut is aimed at. Without the cap both sides build the coherent burst and the
    crawl one is rejected by the PHY.
    """
    coherent = _queued(k=K_SMALL)
    coherent.rechunk(K_SMALL, 64)
    assert len(_data_frames(coherent)) > 1, "coherent rung bursts (guard is trivial otherwise)"

    crawl = _queued(k=K_CRAWL)
    crawl.rechunk(K_CRAWL, CRAWL_BURST)
    built = len(_data_frames(crawl))
    assert built == 1, f"crawl rung keys one frame per key-down, built {built}"


def test_the_burst_cap_commits_with_its_recut():
    """Block size and burst cap describe one rung, so they must never land apart: a re-cut with
    data in flight lands at once, and so does its cap."""
    A = _queued()
    [f for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert A._max_frames() > 1
    assert A.rechunk(K_CRAWL, CRAWL_BURST) is True, "a re-cut is safe in flight and lands at once"
    assert A._max_frames() == 1, "the cap lands with its k"
    A.on_burst([Frame(type=FrameType.ACK, session_id=7, ack_seq=0, end_of_turn=True)])
    burst = [f for f in A._send_turn().frames if f.type is FrameType.DATA]
    assert A.k == K_CRAWL and len(burst) == 1


def test_a_same_k_rung_change_still_moves_the_cap():
    """Rungs 4/5/6 all carry k=96: a move between them is a no-op re-cut that still
    changes nothing about the block -- but the cap must be accepted anyway."""
    A = _queued(k=K_CRAWL)
    assert A.rechunk(K_CRAWL, CRAWL_BURST) is False     # no-op re-cut, same block size
    assert A._max_frames() == 1


def test_every_ladder_rung_can_key_the_burst_the_session_builds():
    """The cross-assert: for every shipped rung, what the session builds, the PHY accepts.

    Ratios of model to emitter are the precedent (`test_cost_model_burst_structure_matches_
    what_the_phy_transmits`); here the two facts are the burst the turn layer sizes and the
    burst the rung declares it can carry behind one acquisition.
    """
    from arq.link import AdaptiveLink

    link = AdaptiveLink()
    for rung in sorted(link.rungs):
        rl = link.link(rung)
        A = _queued(k=rl.k)
        A.rechunk(rl.k, rl.max_burst_frames)
        built = len([f for f in A._send_turn().frames if f.type is FrameType.DATA])
        assert built <= rl.max_burst_frames, (
            f"rung {rl.name}: session built {built} DATA frames, "
            f"rung keys {rl.max_burst_frames} per key-down")


# --------------------------------------------------------------------------- #
# todo 0.6 (R1, docs/reference/engineering_review_2026-09-05): every derived
# window and burst bound was priced at ONE frame airtime -- the anchor's 1.3167 s
# -- while the ladder spans 0.33 s (rung v4-1) to 94.764 s (a rung-6 deep CONNECT),
# a 286x range. The listen ceiling then closed before a crawl peer had finished
# keying, and `by_time` sized a rung-0 burst as if its frames were 4x longer than
# they are.
# --------------------------------------------------------------------------- #

def _ladder_pair(rungs=None, robust=False, sid=7):
    """A session pair wired to a real :class:`~arq.link.AdaptiveLink`, as the station wires it."""
    from arq.link import AdaptiveLink
    link = AdaptiveLink(rungs=rungs, robust_control=robust)
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k,
                     airtime_of_rate=link.rung_worst_frame_airtime_s)
    return link, cfg


def test_listen_ceiling_covers_every_rung_the_peer_can_key():
    """Swept, not sampled: every session rung x every burst size the protocol allows.

    The ceiling must cover the peer's airtime plus a turnaround for whatever rung the peer
    actually keyed, and the peer's rung is on the wire (``rate_idx``, stamped on every frame
    the link emits). Before this the ceiling read 2.8167 s for a single frame regardless --
    correct for the anchor's 1.3167 s, and short by 5x/10x/16x for the 14.604/27.084/45.804 s
    crawl rungs, so a deep session's window closed mid-frame and could never converge.
    """
    from arq.phy import session_rungs

    link, cfg = _ladder_pair()
    A = TurnSession(TurnRole.INITIATOR, data=MSG, session_id=7, config=cfg, compress=False)
    for rung in session_rungs():
        A._peer_rate_idx = rung
        worst = link.rung_worst_frame_airtime_s(rung)
        for n in (1, 2, 8, 16, 64):
            got = A._listen_for(n)
            floor = n * worst + A.turnaround_s
            assert got >= floor, (
                f"rung {rung}, {n} frames: ceiling {got:.3f}s < airtime+turnaround "
                f"{floor:.3f}s -- the window closes mid-burst")
            # And it is not merely large: the ceiling is exactly the wider of the two
            # prices -- the peer's rung or the configured anchor constant -- plus the
            # turnaround and the guard. Widening only: a fast coherent rung (rung v4-1,
            # 0.33 s/frame) must not pull the ceiling below the anchor's, because that
            # tightens live coherent timing nothing has measured (todo 0.6 review note).
            per_frame = max(cfg.frame_airtime_s, worst)
            assert got == pytest.approx(
                n * per_frame + A.turnaround_s + cfg.listen_guard_s, rel=1e-9)


def test_listen_ceiling_admits_the_deep_connect():
    """The D-12 correction: ``rate_idx`` names the RUNG, not the message length.

    A robustly-routed CONNECT is a different link on the same rung -- the 232-bit block at
    94.764 s against rung 6's 45.804 s crawl DATA frame. Sizing the window from the rung's
    DATA airtime under-sizes the deep CONNECT by 2.07x, so a lost CONNECT_ACK followed by a
    retried CONNECT gets a 45.8 s window for a 94.8 s frame and the handshake can never close.
    """
    link, cfg = _ladder_pair(robust=True)
    assert link.robust_control_available
    A = TurnSession(TurnRole.INITIATOR, data=MSG, session_id=7, config=cfg, compress=False)
    A._peer_rate_idx = 6

    deep = link._robust_ctl_link(6, 232).frame_airtime_s
    data18 = link.link(6).frame_airtime_s
    # rung 6 keys L384 since owner gate 2026-09-28 (45.804 -> 53.868 s DATA, 94.764 -> 102.828 s deep CONNECT),
    # and its P9 payload since 2026-10-02 (45.756 s DATA, 84.108 s deep CONNECT); the ratio the defect is about is 1.84x now.
    assert deep == pytest.approx(84.108, abs=0.01)
    assert data18 == pytest.approx(45.756, abs=0.01)
    assert A._listen_for(1) >= deep + A.turnaround_s, (
        "the ceiling was sized from rung 6's DATA frame, not its deep CONNECT")


def test_cold_start_window_admits_the_deep_connect():
    """Before any frame is decoded there is no ``rate_idx`` to price from -- so the SEED must.

    A robust-capable responder's very first window is the one the deep CONNECT arrives in, and
    it has heard nothing, so ``airtime_of_rate`` has no operand. The station therefore seeds
    ``cfg.frame_airtime_s`` from the worst frame the ladder can carry when robust control is
    available (``station_v0_03.build``), which this mirrors.
    """
    link, _cfg = _ladder_pair(robust=True)
    cfg = TurnConfig(
        frame_airtime_s=max(link.rung_worst_frame_airtime_s(r) for r in link.rungs),
        k_of_rate=lambda r: link.link(r).k,
        airtime_of_rate=link.rung_worst_frame_airtime_s)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, config=cfg)
    assert B._peer_rate_idx is None, "a cold responder has heard nothing"
    deep = link._robust_ctl_link(6, 232).frame_airtime_s     # 84.108 s at rung 6's P9 geometry (L384)
    assert deep == pytest.approx(84.108, abs=0.01)
    assert B._recovery_listen() >= deep, (
        f"cold-start window {B._recovery_listen():.1f}s cannot hold a {deep:.1f}s deep CONNECT")


def test_burst_cap_uses_the_tx_rung_airtime_not_the_anchor():
    """``by_time`` is an AIRTIME budget priced at the TX rung -- widening only.

    The defect: a crawl rung's 14.6 s frame was priced at the anchor's 1.3167 s, so `by_time`
    admitted 11 frames of a burst the rung can key exactly one of. Priced at the rung it is 1
    (and R30's `rung_cap` agrees). That half is the fix.

    The other direction is deliberately NOT taken in this batch. At rung 0 a frame is 0.369 s
    and the 15 s budget would hold 40 -- but on the default station that moves the rung-0
    burst 11 -> 16 (no Doppler) and 4 -> 15 (1 Hz), a live timing change that
    `wallclock_sim.build_stations` cannot yet measure because it does not wire
    `airtime_of_rate`. So `_max_frames` widens the per-frame price like `_listen_for` does,
    and rung 0 stays at the anchor's 11 until the instrument can see the change (final
    review of the 2026-09-05 P0 batch, must-fix 3). This test pins BOTH halves so the
    deferral cannot be forgotten silently.
    """
    link, _c = _ladder_pair()
    cfg_big = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                         max_burst_frames=64, adaptive_burst=False,
                         k_of_rate=lambda r: link.link(r).k,
                         airtime_of_rate=link.rung_worst_frame_airtime_s)
    A = TurnSession(TurnRole.INITIATOR, data=MSG * 40, session_id=7, config=cfg_big,
                    compress=False)
    # 9, not 11, since the 2000-baud narrowing: the budget is 15 s / anchor frame
    # airtime, and the anchor moved 1.3167 -> 1.5800 s. 15/1.58 = 9.
    assert A._max_frames() == 9, "the anchor-priced budget was not 9 frames"

    # The fix: a crawl rung's frame forces the airtime budget to one frame.
    rung16 = link.link(4)
    # 29.676 s for rung 4's 448-bit block since v8 (8.556 s for v7's 96-bit frame): over the 15 s budget, so the
    # budget admits exactly one.
    assert rung16.frame_airtime_s == pytest.approx(29.676, abs=0.01)
    # v8: the turn layer's table supplies the cap (`AdaptiveLink.tx_max_burst_frames`, one block on rung 4).
    from arq.turn_layer import n_max
    A.rechunk(rung16.k, n_max(4, link=rung16), link.rung_worst_frame_airtime_s(4))
    assert A._max_frames() == 1, (
        f"rung 4's 29.7 s block admits {A._max_frames()} frames a turn, not 1")

    # The deferral: a fast rung must not grow the burst past the anchor's price.
    rung0 = link.link(0)
    # 0.443, not 0.369, since the 2000-baud narrowing: frame airtime scales
    # 2400/2000 = 1.200x. 0.369 * 1.2 = 0.4428.
    assert rung0.frame_airtime_s == pytest.approx(0.443, abs=0.001)
    B = TurnSession(TurnRole.INITIATOR, data=MSG * 40, session_id=7, config=cfg_big,
                    compress=False)
    # v8: the turn layer's table is the cap (`AdaptiveLink.tx_max_burst_frames`): rung 0 keys 31 blocks in its 15 s
    # slot (PRD §3.8), the fast-rung widening this test once deferred, now measured (F13) and designed.
    B.rechunk(rung0.k, n_max(0, link=rung0), link.rung_worst_frame_airtime_s(0))
    assert B._max_frames() == 31, f"rung 0's turn is {B._max_frames()} blocks, not the table's 31"

    # And at the operator default nothing moves at all.
    cfg16 = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                       max_burst_frames=16, adaptive_burst=False,
                       k_of_rate=lambda r: link.link(r).k,
                       airtime_of_rate=link.rung_worst_frame_airtime_s)
    C = TurnSession(TurnRole.INITIATOR, data=MSG * 40, session_id=7, config=cfg16,
                    compress=False)
    assert C._max_frames() == 9      # anchor-priced before a rung is cut; 11 -> 9 at 2000 baud


def test_cold_start_seed_is_left_behind_once_the_peer_is_heard():
    """The robust worst case prices the FIRST window only (final review must-fix 2).

    A robust-capable station cannot know, before the peer's first frame decodes, whether it
    will be opened with a 1.3 s coherent CONNECT or a 94.8 s deep one, so its cold-start
    window is sized for the worst. But the moment a frame decodes at the anchor the price
    must drop back to the anchor's -- flooring the running price at the seed instead made
    every window of the session 94.8 s/frame (a 25-minute record at burst 16), and the
    deep-establishment path 0.7 exists for could never converge.
    """
    from arq.link import AdaptiveLink
    link = AdaptiveLink(robust_control=True)
    assert link.robust_control_available, "the default ladder must carry rung 6 for this"
    cold = max(link.rung_worst_frame_airtime_s(r) for r in link.rungs)
    assert cold == pytest.approx(84.108, abs=0.01)       # rung 6's P9 geometry since 2026-10-02 (45.756 s DATA, 84.108 s deep CONNECT; 102.828 at the m2 L384 before it)
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     cold_start_frame_airtime_s=cold,
                     k_of_rate=lambda r: link.link(r).k,
                     airtime_of_rate=link.rung_worst_frame_airtime_s)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, config=cfg)

    # Cold: sized for the deep CONNECT.
    assert B._listen_for(1) >= cold + B.turnaround_s

    # Heard at the anchor: back to the anchor's price, the seed forgotten.
    B._peer_rate_idx = link.anchor
    anchor_price = (link.link(link.anchor).frame_airtime_s
                    + B.turnaround_s + cfg.listen_guard_s)
    assert B._listen_for(1) == pytest.approx(anchor_price, rel=1e-9)
    assert B._listen_for(1) < 5.0, "the seed became a floor"

    # Heard at rung 6: priced at the rung's worst case, as 0.6 intends.
    B._peer_rate_idx = 6
    assert B._listen_for(1) >= cold + B.turnaround_s


def test_listen_ceiling_survives_a_rate_idx_off_the_ladder():
    """A CRC-valid frame naming a rung we do not carry must not crash `on_burst` (R17).

    `rate_idx` is a 5-bit wire field; the ladder has 20 rungs and the live station filters
    it to 9. A longer-ladder peer (rung 8-15) or a floor rung the filter removed (rung v4-15,
    5184 s/frame) must fall back to the configured price, not raise `IndexError` out of the
    state machine or open an 86-minute window (final review should-fix).

    The probe indices track the ladder's length: 19 was one of them until the mid-ladder rung
    was appended there on 2026-09-22, at which point it stopped being off the ladder and
    started pricing a real 25.56 s frame (27.063 s against the 3.080 s baseline). An index
    that becomes real is exactly what this test must not keep asserting about.
    """
    link, cfg = _ladder_pair()
    B = TurnSession(TurnRole.RESPONDER, session_id=7, config=cfg)
    base = B._listen_for(1)
    from arq.rate_control import DEFAULT_LADDER
    off_ladder = [i for i in (20, 25, 31) if i >= len(DEFAULT_LADDER)]
    assert off_ladder, "every 5-bit index is now a real rung; pick new probes"
    for bad in off_ladder:
        B._peer_rate_idx = bad
        assert B._listen_for(1) == pytest.approx(base, rel=1e-9), f"rate_idx {bad}"
    # A rung the live filter removed: the coherent-only ladder does not carry 15.
    from arq.phy import RungLink, session_rungs
    coherent = [r for r in session_rungs() if RungLink(r).fs == RungLink(session_rungs()[0]).fs]
    link2, cfg2 = _ladder_pair(rungs=coherent)
    C = TurnSession(TurnRole.RESPONDER, session_id=7, config=cfg2)
    base2 = C._listen_for(1)
    C._peer_rate_idx = 15
    assert C._listen_for(1) == pytest.approx(base2, rel=1e-9)
    assert C._listen_for(1) < 10.0, "a filtered-out floor rung opened a multi-minute window"


# --------------------------------------------------------------------------- #
# A longer-ladder peer on the frequency (todo 2.4 / R17)
#
# `rate_idx` is a 5-bit wire field (0..31) and this build's ladder has 19 rungs, so a
# station running a longer ladder emits perfectly CRC-valid frames naming a rung this one
# cannot price. P0 0.6 guarded `_listen_for`; the re-chunk guard in `_on_frames` was still
# an unguarded `k_of_rate(...)` and raised IndexError straight out of `on_burst`.
# --------------------------------------------------------------------------- #

def test_a_frame_from_a_longer_ladder_peer_does_not_crash_the_session():
    """CONNECT, a rung-3 DATA, then a DATA at a rung we do not have: survives, keeps rung 3.

    The unknown index was 20 until 2026-09-23, when rungs 8/9 were appended and 20 became
    a real rung — so the test passed for the wrong reason overnight and then failed loudly.
    It must always name an index BEYOND the local ladder, which is the whole scenario: a peer
    on a longer ladder. It was 25 until rung 13 was appended (2026-10-12); 30 now, which leaves
    room for a few appends, and `rate_idx` is 5 bits, so 31 is the ceiling.
    """
    from arq.phy import RungLink

    cfg = TurnConfig(k_of_rate=lambda r: RungLink(r).k)
    B = TurnSession(TurnRole.RESPONDER, config=cfg)
    sid = 1
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=sid, end_of_turn=True)], 10.0, None)
    B.on_burst([Frame(type=FrameType.DATA, session_id=sid, seq=0, payload=b"hello",
                      end_of_turn=True, rate_idx=3)], 10.0, None)
    assert B._rx_rate_idx == 3
    # The frame the deployed session used to die on.
    B.on_burst([Frame(type=FrameType.DATA, session_id=sid, seq=5, payload=b"world",
                      end_of_turn=True, rate_idx=30)], 10.0, None)
    # The unknown rung is "unchanged": the payload is still absorbed, and the last rung we
    # can actually price stays the stored baseline.
    assert B._rx_rate_idx == 3
    assert B.received_data() == b"helloworld"


def test_an_unknown_rung_does_not_discard_frames_held_past_a_hole():
    """Storing an unpriceable rung would make every subsequent frame a "rung change".

    A peer alternating rung 3 and rung 8 would then look like a re-cut on every frame and
    clear `_rx_ooo` each time — throwing away frames we have already SACKed, which is the
    one thing the no-renege rule exists to prevent.
    """
    from arq.phy import RungLink

    cfg = TurnConfig(k_of_rate=lambda r: RungLink(r).k)
    B = TurnSession(TurnRole.RESPONDER, config=cfg)
    sid = 1
    B.on_burst([Frame(type=FrameType.CONNECT, session_id=sid, end_of_turn=True)], 10.0, None)
    # seq 0 lost; seq 1 arrives at rung 3 and is held past the hole.
    B.on_burst([Frame(type=FrameType.DATA, session_id=sid, seq=1, payload=b"B",
                      end_of_turn=True, rate_idx=3)], 10.0, None)
    assert B._rx_ooo == {1: b"B"}
    # A frame naming a rung off the ladder must not be read as a re-cut.
    B.on_burst([Frame(type=FrameType.DATA, session_id=sid, seq=2, payload=b"C",
                      end_of_turn=True, rate_idx=30)], 10.0, None)
    assert B._rx_ooo == {1: b"B", 2: b"C"}, "an unpriceable rung dropped acknowledged frames"
    # The hole fills and everything drains in order.
    B.on_burst([Frame(type=FrameType.DATA, session_id=sid, seq=0, payload=b"A",
                      end_of_turn=True, rate_idx=3)], 10.0, None)
    assert B.received_data() == b"ABC"


def test_every_rate_idx_in_the_wire_field_is_survivable():
    """Swept, not sampled: all 32 codepoints the 5-bit field can carry."""
    from arq.phy import RungLink

    cfg = TurnConfig(k_of_rate=lambda r: RungLink(r).k)
    for r in range(32):
        B = TurnSession(TurnRole.RESPONDER, config=cfg)
        sid = 1
        B.on_burst([Frame(type=FrameType.CONNECT, session_id=sid, end_of_turn=True)],
                   10.0, None)
        B.on_burst([Frame(type=FrameType.DATA, session_id=sid, seq=0, payload=b"x",
                          end_of_turn=True, rate_idx=r)], 10.0, None)
        assert B.received_data() == b"x", f"rate_idx {r}"


# --------------------------------------------------------------------------- #
# 2.9 — seven small state-machine defects
# --------------------------------------------------------------------------- #

def test_disconnecting_does_not_close_on_a_stray_keepalive():
    """Only an ACK acknowledges a DISCONNECT (2.9(a)).

    The branch fired on ANY frame of our session, so a KEEPALIVE the peer keyed before it
    saw the DISCONNECT tore the session down as if the teardown had been agreed — and the
    peer, still mid-session, then talked to nobody.
    """
    cfg = TurnConfig(max_burst_frames=2, adaptive_burst=False, frame_airtime_s=1.0)
    A = TurnSession(TurnRole.INITIATOR, b"", session_id=5, k=160, config=cfg,
                    compress=False)
    A.state = TurnState.DISCONNECTING
    A._disconnects = 1
    stray = Frame(FrameType.KEEPALIVE, session_id=5, seq=0, end_of_turn=True, burst_len=1)
    act = A.on_burst([stray], 10.0, None)
    assert not act.done
    assert A.state is not TurnState.DONE
    # It falls through to the normal path, which re-keys the DISCONNECT (the peer is still
    # talking, so the teardown is simply not agreed yet) -- bounded by `disconnect_retries`.
    assert A.state is TurnState.DISCONNECTING
    assert act.frames and act.frames[0].type is FrameType.DISCONNECT
    # A real ACK still closes it.
    act = A.on_burst([Frame(FrameType.ACK, session_id=5, end_of_turn=True, burst_len=1)],
                     10.0, None)
    assert act.done and A.state is TurnState.DONE


def test_teardown_is_governed_by_disconnect_retries_not_the_window_budget():
    """A clean close is not a give-up, however much silence preceded the teardown.

    `retries` is reset only by progress, so silence that ends in a bare KEEPALIVE (no data,
    nothing newly acked) carries into DISCONNECTING. The window budget used to fire there
    first: the initiator's queue was fully acked and the peer held the whole message, yet
    `gave_up` read True, and the DISCONNECT attempts were cut short of `disconnect_retries`.
    Teardown has its own governor (ARDOP's rule); the window budget must not pre-empt it.
    `docs/bench_results/teardown_after_fade_2026-09-27.md`.
    """
    cfg = TurnConfig(max_burst_frames=4, adaptive_burst=False, frame_airtime_s=1.0)
    A = TurnSession(TurnRole.INITIATOR, b"hi", session_id=9, k=160, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, data=b"yo", session_id=9, k=160, config=cfg,
                    compress=False)
    b_act = B.on_burst(A.start().frames, 10.0, None)        # CONNECT_ACK
    a_act = A.on_burst(b_act.frames, 10.0, None)            # A's DATA
    b_act = B.on_burst(a_act.frames, 10.0, None)            # B acks it and sends its own DATA
    a_act = A.on_burst(b_act.frames, 10.0, None)            # A acks; its queue is drained
    b_act = B.on_burst(a_act.frames, 10.0, None)            # B has nothing left: KEEPALIVE
    assert A.pending == 0 and B.delivery_complete and A.received_data() == b"yo"
    silence = cfg.max_burst_retries - cfg.disconnect_retries + 1   # enough to pre-empt
    for _ in range(silence):                                 # a fade: A hears nothing
        A.on_burst([], float("nan"), None)
    assert A.retries == silence and A.state is not TurnState.DONE
    A.on_burst(b_act.frames, 10.0, None)                     # B's KEEPALIVE finally lands
    assert A.state is TurnState.DISCONNECTING
    assert A.retries == silence, "a bare KEEPALIVE is not progress; retries carries over"
    keyed = 1                                                # the first DISCONNECT
    for _ in range(20):                                      # every DISCONNECT ACK is lost
        act = A.on_burst([], float("nan"), None)
        if act.done:
            break
        assert act.frames and act.frames[0].type is FrameType.DISCONNECT
        keyed += 1
    assert A.done
    assert not A.gave_up, "a teardown timeout after full delivery is a clean close"
    assert keyed == cfg.disconnect_retries, "the window budget cut the teardown short"


@pytest.mark.xfail(strict=True, reason=(
    "P2 B2 item 2, ESCALATED. The spec's guard (skip the wipe when the receiver is non-empty, "
    "'a peer restart draws a new session id') is not applicable here: on_burst's session filter "
    "admits a foreign-id CONNECT only in IDLE, and test_connect_clears_all_receive_state / "
    "test_reconnect_mid_transfer_delivers_only_the_second_transfer pin the SAME-id reconnect as "
    "a full reset. Both would turn red. Owner's call; see the note in turn.py's CONNECT branch."))
def test_a_late_duplicate_connect_does_not_discard_the_delivered_prefix():
    """The initiator replays its cached CONNECT verbatim on every CONNECT timeout (M8), so a
    late one can land mid-transfer and the receive-state wipe throws away the reassembled
    prefix — measured 60 bytes -> 0 (2.9(b)).

    Structurally indistinguishable, from one frame, from a peer that restarted on the same
    session id, which is the case the wipe exists for. Resolving it needs a discriminator the
    protocol does not have today (a deferred wipe keyed on the next DATA's sequence is the
    candidate); that is a design change and is the owner's.
    """
    cfg = TurnConfig(max_burst_frames=2, adaptive_burst=False, frame_airtime_s=1.0)
    B = TurnSession(TurnRole.RESPONDER, b"", session_id=5, k=160, config=cfg, compress=False)
    con = Frame(FrameType.CONNECT, session_id=5, end_of_turn=True, burst_len=1, payload=b"")
    B.on_burst([con], 10.0, None)
    for i in range(3):
        B.on_burst([Frame(FrameType.DATA, session_id=5, seq=i, rate_idx=0, burst_len=1,
                          end_of_turn=True, payload=bytes([i]) * 20)], 10.0, None)
    assert len(B.received_data()) == 60

    act = B.on_burst([con], 10.0, None)            # the initiator's CONNECT retry, late
    assert len(B.received_data()) == 60, "a duplicate CONNECT discarded the delivered prefix"
    assert B._rx_expected == 3
    assert act.frames and act.frames[0].type is FrameType.CONNECT_ACK, "still answered"


def test_a_rung_cap_of_zero_is_not_unbounded():
    """`self._rung_burst_cap or 1 << 30` read a cap of ZERO as "unset", so a zero cap gave
    MORE frames than a cap of one (measured 15 vs 1). Only None means unset (2.9(c))."""
    cfg = TurnConfig(max_burst_frames=2, adaptive_burst=True, frame_airtime_s=1.0)
    S = TurnSession(TurnRole.INITIATOR, b"x" * 100000, k=160, config=cfg, compress=False)
    S._last_doppler = 0.05                      # a slow path: the adaptive branch wants many
    S._rung_burst_cap = 1
    assert S._max_frames() == 1
    S._rung_burst_cap = 0
    assert S._max_frames() == 1, "a cap of zero was treated as unbounded"
    S._rung_burst_cap = None
    assert S._max_frames() > 1, "None must still mean unconstrained"


def test_a_responder_start_opens_a_real_listen_window():
    """A responder's start() transmits nothing but must still say how long to listen — it
    returned 0.0 against a real 5.25 s ceiling, and the station carried a workaround (2.9(d))."""
    R = TurnSession(TurnRole.RESPONDER, b"", config=TurnConfig())
    act = R.start()
    assert act.frames == []
    assert act.listen_s == pytest.approx(R._recovery_listen())
    assert act.listen_s > 0.0


def test_listening_is_readable_not_merely_assigned():
    """`TurnState.LISTENING` is kept and made load-bearing: `is_listening` is the read that
    distinguishes a silent recovery window from IDLE and from our own turn (2.9(g))."""
    cfg = TurnConfig(max_burst_frames=4, adaptive_burst=False, frame_airtime_s=1.0)
    B = TurnSession(TurnRole.RESPONDER, b"", session_id=5, k=160, config=cfg, compress=False)
    assert B.is_idle and not B.is_listening
    B.on_burst([Frame(FrameType.CONNECT, session_id=5, end_of_turn=True, burst_len=1)],
               10.0, None)
    assert not B.is_idle and not B.is_listening
    # A burst whose handoff frame did not decode: the peer still owns the turn.
    B.on_burst([Frame(FrameType.DATA, session_id=5, seq=0, rate_idx=0, burst_len=4,
                      end_of_turn=False, payload=b"x" * 20)], 10.0, None)
    assert B.state is TurnState.LISTENING and B.is_listening


def test_the_inflight_span_never_reaches_half_the_sequence_space():
    """`_within_sack_window` orders sequences mod 256, so a span of 128 would make a frame
    128 chunks BEHIND look "ahead". Unreachable on half-duplex HF — a burst is bounded by
    `_max_frames()` and only the <=8 SACK-suppressed chunks sit above the frontier — and now
    asserted rather than merely argued (2.9(h)). Passes today; a regression pin."""
    from scripts.run_turn_fuzz import SCENARIOS, run_episode

    for scenario in ("seq_wrap", "basic", "rechunk_delay"):
        for seed in range(4):
            res = run_episode(seed, scenario=scenario, **SCENARIOS[scenario])
            assert "no_deadlock" not in {c for c, _ in res.violations}


# --------------------------------------------------------------------------- #
# 2.6 — the recovery-timer grid: the one symmetry that would be fatal
# --------------------------------------------------------------------------- #

# Q = 2 x (turnaround_s 0.5 + PTT_ALLOWANCE_S 0.3): twice the physical keying uncertainty,
# derived rather than tuned. Q/2 is the separation the grid fix would guarantee.
SEIZE_GRID_S = 1.6


def _min_recovery_gap(airtime: float, **cfg_kw) -> float:
    cfg = TurnConfig(frame_airtime_s=airtime, **cfg_kw)
    A = TurnSession(TurnRole.INITIATOR, b"", config=cfg)
    B = TurnSession(TurnRole.RESPONDER, b"", config=cfg)
    worst = float("inf")
    for a in range(1, 65):
        A._peer_burst_frames = a
        ci = A._recovery_listen()
        for b in range(1, 65):
            B._peer_burst_frames = b
            worst = min(worst, abs(ci - B._recovery_listen()))
    return worst


def test_the_seize_grid_separates_every_pair_of_recovery_ceilings():
    """The grid CONSTRUCTION, enabled (`seize_grid_s=None` derives Q = 1.6 s): min gap = Q/2.

    Swept over `(a, b)` in `[1..64]^2` at four real frame airtimes. Built 2026-09-13 (todo 2.6);
    it is the falsifier for the arithmetic, independent of whether the grid is on by default.
    """
    for airtime in (1.5, 1.3167, 0.3304, 14.604):
        worst = _min_recovery_gap(airtime, seize_grid_s=None)
        assert worst >= SEIZE_GRID_S / 2 - 1e-9, \
            f"frame_airtime_s={airtime}: min gap {worst:.3f} s < Q/2"


@pytest.mark.xfail(strict=True, reason=(
    "todo 2.6: the grid is BUILT (`TurnConfig.seize_grid_s`) but DEFAULT OFF. Turning it on was "
    "measured 2026-09-13 (WS2 step 3, wall-clock sim, field config seed 1) to phase-lock the "
    "legacy field run into non-delivery (22/22 -> 0/22 bytes) and to fail the streaming "
    "Pi-class run, the streaming-flip pair and the causal-consistency test -- not just the "
    "T1 window re-pin P2 expected. Owner decision; see TurnSession._recovery_listen."))
def test_no_pair_of_recovery_ceilings_lands_within_the_keying_uncertainty():
    """Swept, not sampled: `(a, b)` over `[1..64]^2` at four real frame airtimes, DEFAULTS.

    A half-duplex radio cannot hear a collision, so the two ceilings must differ by more
    than the physical keying uncertainty (Q/2). The role multiplier alone does not deliver
    that — 1.75 = 7/4 is rational, so both ladders sit on one T/4 grid: min gap 0.000 s on
    the defaults and 0.031 s at rung v4-1's 0.3304 s frame. Stays red until the owner turns the
    grid on by default.
    """
    for airtime in (1.5, 1.3167, 0.3304, 14.604):
        worst = _min_recovery_gap(airtime)
        assert worst >= SEIZE_GRID_S / 2 - 1e-9, \
            f"frame_airtime_s={airtime}: min gap {worst:.3f} s < Q/2"


def test_a_one_frame_ack_between_two_data_bursts_does_not_collapse_the_ceiling():
    """A control-only burst says nothing about the peer's next DATA burst.

    One 1-frame ACK between two 16-frame DATA bursts used to overwrite the estimate and
    collapse the recovery ceiling 8.5x (44.62 s -> 5.25 s), so the next degraded window
    closed long before the peer had finished keying.
    """
    cfg = TurnConfig(max_burst_frames=16, adaptive_burst=False, frame_airtime_s=1.5)
    S = TurnSession(TurnRole.RESPONDER, b"", session_id=3, k=160, config=cfg, compress=False)
    S.state = TurnState.SENDING
    big = [Frame(FrameType.DATA, session_id=3, seq=i, burst_len=16, payload=b"x" * 20,
                 end_of_turn=(i == 15)) for i in range(16)]
    S.on_burst(big, 10.0, None)
    assert S._peer_burst_frames == 16
    ceiling = S._recovery_listen()

    S.on_burst([Frame(FrameType.ACK, session_id=3, seq=0, ack_seq=16, burst_len=1,
                      end_of_turn=True)], 10.0, None)
    assert S._peer_burst_frames == 16, "a one-frame ACK collapsed the peer-burst estimate"
    assert S._recovery_listen() == pytest.approx(ceiling)


# --------------------------------------------------------------------------- #
# P2 D-5/D-6/D-7/D-8: the three P1-deferred items and the responder give-up
# --------------------------------------------------------------------------- #

def test_adaptive_burst_cap_may_not_be_below_the_fixed_cap():
    """`adaptive_burst_cap` is the ONLY ceiling on the adaptive branch, so a config that sets
    `max_burst_frames=16, adaptive_burst_cap=8` reads as a cap it does not enforce. Refuse it
    at construction rather than silently keying a burst four times the configured one."""
    with pytest.raises(ValueError, match="adaptive_burst_cap"):
        TurnConfig(max_burst_frames=16, adaptive_burst_cap=8)
    # Every shipped pairing is legal, including the tied one the station and the sim use.
    TurnConfig(max_burst_frames=16, adaptive_burst_cap=16)
    TurnConfig()


def test_burst_airtime_pricing_defaults_to_the_widening_rule():
    """The selector is a knob for Lane F's deferred growth sweep, not a decision: "widen" must
    reproduce today's `_max_frames` exactly, and only "tx_rung" may grow a fast rung's burst."""
    with pytest.raises(ValueError, match="burst_airtime_pricing"):
        TurnConfig(burst_airtime_pricing="cheapest")

    def sess(pricing, tx_airtime):
        cfg = TurnConfig(frame_airtime_s=1.3167, max_burst_s=15.0, max_burst_frames=16,
                         adaptive_burst=False, burst_airtime_pricing=pricing)
        s = TurnSession(TurnRole.INITIATOR, data=b"x" * 99999, config=cfg)
        s._tx_frame_airtime_s = tx_airtime
        return s

    # A fast rung (rung 0: 0.369 s/frame against the anchor's 1.3167).
    assert sess("widen", 0.369)._max_frames() == 11      # anchor-priced, as today
    assert sess("tx_rung", 0.369)._max_frames() == 16    # grown, and only under the selector
    # A crawl rung: both rules price it at the rung, so both collapse the burst.
    assert sess("widen", 14.604)._max_frames() == 1
    assert sess("tx_rung", 14.604)._max_frames() == 1


def test_wire_bytes_sent_counts_retransmits_and_control():
    """The only honest denominator for a net-efficiency ratio: what actually went on the air,
    control frames and retransmits included — not `len(compress(payload))`."""
    data = b"CQ DE FRACTOR " * 8
    cfg = TurnConfig(max_burst_frames=4, adaptive_burst=False, frame_airtime_s=1.0)
    A, B = _pair(data=data, cfg=cfg)
    # Lose one whole DATA burst, so the sender retransmits it.
    steps = run(A, B, drop=lambda s, i, f: f.type is FrameType.DATA and s == 3,
                max_steps=200)
    assert steps < 200 and B.received_data() == data

    unique_data = sum(len(f.to_bytes()) for f in A._data_cache.values())
    assert A.wire_bytes_sent > unique_data, "retransmits were not counted"
    assert A.retransmits > 0, "the forced loss must have caused a retransmit"
    # Control counted too: the responder sends no DATA at all yet still charges the wire.
    assert B.wire_bytes_sent > 0
    # And it is the real serialisation, not an estimate.
    assert A.wire_bytes_sent % 1 == 0 and A.wire_bytes_sent >= len(data)


def test_a_responder_that_never_heard_a_connect_is_closed_not_stuck():
    """A responder that never decoded a CONNECT was never in a session (2026-08-28: a fresh
    responder keyed 5 KEEPALIVEs and quit, so IDLE is unbounded and must stay silent). `done`
    is therefore the wrong teardown invariant for it; `session_closed` is the right one — and
    it is only safe PAIRED with the assertion that such a responder never keyed."""
    cfg = TurnConfig(max_burst_frames=4, adaptive_burst=False, frame_airtime_s=1.0)
    A = TurnSession(TurnRole.INITIATOR, b"payload" * 10, session_id=9, k=160, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=9, k=160, config=cfg, compress=False)
    act, tx, rx = A.start(), (A, "A"), (B, "B")
    for _ in range(40):
        nxt = rx[0].on_burst([None] * len(act.frames), float("nan"), None)
        if A.session_closed and B.session_closed:
            break
        act, tx, rx = nxt, rx, tx

    assert A.gave_up and A.done
    assert B.state is TurnState.IDLE
    assert B.tx_frames == 0, "an IDLE responder keyed — the 2026-08-28 incident has returned"
    assert A.session_closed and B.session_closed
    assert not B.done, "the protocol must NOT invent a terminal state for a listening station"


def test_an_established_responder_that_loses_its_peer_still_gives_up():
    """The pin that stops `session_closed` papering over a real stall: once a responder HAS
    adopted a session id it is in a session, and losing the peer must still exhaust its retry
    budget and reach DONE. Passes today."""
    cfg = TurnConfig(max_burst_frames=4, adaptive_burst=False, frame_airtime_s=1.0)
    A, B = _pair(data=b"payload" * 10, cfg=cfg, sid=9)
    act = A.start()
    B.on_burst(act.frames, 10.0, None)              # B establishes
    assert B.state is not TurnState.IDLE, "the CONNECT must have opened a session at B"
    for _ in range(60):
        if B.done:
            break
        B.on_burst([], float("nan"), None)          # the peer is gone
    assert B.gave_up and B.done


def test_first_data_burst_is_cut_at_the_peer_reported_block_not_the_anchor():
    """Cold-start anchor-burst fix (`arq/turn.py` issue 1; `docs/archive/STATUS_2026-10-06.md` owner item).

    A session opens at the anchor block (k=972). When the handshake reports a rung with a
    different block (rung 0, k=1458), the deployed loop absorbs the report with
    :meth:`TurnSession.ingest`, re-cuts the send queue with :meth:`rechunk`, and only THEN
    builds the burst with :meth:`advance`. So the very first DATA burst must be cut at 1458,
    not left at the anchor's 972 and flown at the anchor rung -- the wasted key-down this fixes
    (measured 13.8 s vs 3.4 s for a 3.6 kB transfer at +22 dB@4k).

    The old call order -- ``on_burst`` (which builds) *before* ``rechunk`` (which records the
    re-cut) -- is exercised as the fails-before control: it builds at 972.
    """
    ANCHOR_K, RUNG0_K = 972, 1458

    # --- fixed cold-start order: ingest -> rechunk -> advance ---
    A, B = _pair(data=b"x" * 4000, cfg=TurnConfig(max_burst_frames=8, adaptive_burst=False))
    assert A.k == ANCHOR_K
    connect = A.start()
    connect_ack = B.on_burst(connect.frames)
    A.ingest(connect_ack.frames)
    assert A.rechunk(RUNG0_K), "a real block change must re-cut when nothing is in flight"
    first_data = A.advance()
    data = [f for f in first_data.frames if f.type is FrameType.DATA]
    assert data, "the first turn after CONNECT_ACK carries DATA"
    assert first_data.built_k == RUNG0_K, (
        f"first DATA burst cut at {first_data.built_k}, want the reported {RUNG0_K}")

    # --- fails-before control: build (on_burst) then rechunk leaves it at the anchor ---
    A2, B2 = _pair(data=b"x" * 4000, cfg=TurnConfig(max_burst_frames=8, adaptive_burst=False))
    ca2 = B2.on_burst(A2.start().frames)
    stale = A2.on_burst(ca2.frames)             # builds BEFORE the re-cut is recorded
    A2.rechunk(RUNG0_K)                          # too late for this burst
    stale_data = [f for f in stale.frames if f.type is FrameType.DATA]
    assert stale_data and stale.built_k == ANCHOR_K, (
        "control: building before the re-cut must leave the burst at the anchor block")


def test_on_burst_still_equals_ingest_then_advance():
    """`on_burst` is the wrapper every test and the fuzz harness call; it must stay exactly
    `ingest` followed by `advance` so the split changed no existing caller's behaviour."""
    A, B = _pair(data=b"y" * 1500)
    connect = A.start()
    # one path through the wrapper
    ca_wrap = B.on_burst(connect.frames)
    # the same inputs through the split, on an identical fresh pair
    A2, B2 = _pair(data=b"y" * 1500)
    _ = A2.start()
    B2.ingest(connect.frames)
    ca_split = B2.advance()
    assert [f.type for f in ca_wrap.frames] == [f.type for f in ca_split.frames]
    assert ca_wrap.built_k == ca_split.built_k


# --------------------------------------------------------------------------- #
# ARDOP's close, verbatim (owner 2026-12-06, `TurnConfig.close_at_once`)
# --------------------------------------------------------------------------- #

def test_close_at_once_ends_the_answering_session_on_its_ack():
    """The responder keys its ACK to the DISCONNECT, waits one short window and is done: no 4-turn linger holding the
    session (and the message, and the station) open (bench 2026-12-06: 28 s from a complete message to Received)."""
    cfg = TurnConfig(close_at_once=True)
    A, B = _pair(data=b"short", cfg=cfg)
    run(A, B)
    assert B.received_data() == b"short" and A.done and not A.gave_up
    assert B.done and B.closed_ack is not None and B.closed_ack[0] == B.session_id
    assert B.closed_ack[1].type is FrameType.ACK


def test_close_at_once_survives_a_lost_final_ack():
    """The falsifier (DECISIONS 2026-12-06): the caller never hears the final ACK; the answering station's session has
    already ended, and its next listening session answers the repeated DISCONNECT for the old session, so the caller
    still closes cleanly. Over 40 seeds of the payload, every run."""
    cfg = TurnConfig(close_at_once=True)
    for seed in range(40):
        data = bytes((seed * 7 + i) % 251 for i in range(20 + 9 * seed))
        A, B = _pair(data=data, cfg=cfg, sid=11 + seed % 200)
        act, tx, rx = A.start(), A, B
        lost = 0
        for _ in range(400):
            if A.done:
                break
            heard = []
            for f in act.frames:
                lose = tx is B and f.type is FrameType.ACK and getattr(B, "closed_ack", None) is not None and not lost
                lost += int(lose)
                heard.append(None if lose else f)
            if rx is B and B.done:
                # the held station's next listening session takes the closed session's duplicates
                nxt = TurnSession(TurnRole.RESPONDER, session_id=(B.session_id + 1) % 256, config=cfg)
                nxt.prior_close = (B.closed_ack[0], B.closed_ack[1], float("inf"))
                B = rx = nxt
            act = rx.on_burst(heard, -10.0, 0.2)
            tx, rx = rx, tx
        assert lost == 1, seed
        assert A.done and not A.gave_up, f"seed {seed}: the caller did not close cleanly"
        assert B.dup_closes_answered == 1 and B.state.name == "IDLE", seed


def test_a_listening_station_answers_only_its_closed_sessions_duplicate_and_only_in_time():
    cfg = TurnConfig(close_at_once=True)
    now = [100.0]
    B = TurnSession(TurnRole.RESPONDER, session_id=5, config=cfg)
    B.clock = lambda: now[0]
    ack = Frame(type=FrameType.ACK, session_id=42, end_of_turn=True)
    B.prior_close = (42, ack, 120.0)
    other = Frame(type=FrameType.DISCONNECT, session_id=43, end_of_turn=True)
    assert not B.on_burst([other]).frames, "another session's DISCONNECT is noise to an idle station"
    dup = Frame(type=FrameType.DISCONNECT, session_id=42, end_of_turn=True)
    assert B.on_burst([dup]).frames == [ack]
    now[0] = 121.0
    assert not B.on_burst([dup]).frames, "past the window it is not answered"
    assert B.state.name == "IDLE"
