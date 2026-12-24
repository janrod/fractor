"""4b's call (`docs/reference/prd_connection_setup_2026-11-25.md` §2 items 1-2): a session with a clock calls for
`TurnConfig.call_cap_s` (Mercury's 300 s) whatever the window count, then gives up; without a clock the count
(`max_burst_retries`) still bounds it."""
from __future__ import annotations

from arq.turn import TurnConfig, TurnRole, TurnSession, TurnState


def _caller(clock=None, **cfg) -> TurnSession:
    s = TurnSession(TurnRole.INITIATOR, session_id=5, config=TurnConfig(**cfg), data=b"x" * 40)
    s.clock = clock
    return s


def test_the_call_lasts_its_seconds_not_its_window_count():
    """Ten silent windows inside 300 s keep calling (the count, 6, no longer ends a call); the first silent window at
    300 s ends it as a give-up."""
    t = [0.0]
    s = _caller(clock=lambda: t[0])
    a = s.start()
    assert s.state is TurnState.CONNECTING and a.frames and a.frames[0].type.name == "CONNECT"
    for i in range(10):
        t[0] = 25.0 * (i + 1)                       # 250 s at the tenth window
        a = s._on_timeout()
        assert not a.done and s.state is TurnState.CONNECTING, (i, t[0])
    t[0] = 300.0
    a = s._on_timeout()
    assert a.done and s.state is TurnState.DONE and s._gave_up


def test_without_a_clock_the_window_count_bounds_the_call():
    s = _caller(clock=None, max_burst_retries=6)
    s.start()
    for _ in range(6):
        assert not s._on_timeout().done
    assert s._on_timeout().done and s._gave_up


def _answer_rung(snr4k_db: float, seed: int):
    """A robust call through the HF channel at ``snr4k_db``; the callee's measured call SNR and its answer's rung, and
    whether the caller decodes that answer back."""
    import numpy as np
    from arq.frame import Frame, FrameType
    from arq.link import AdaptiveLink
    from radio.tnc import make_hf_channel

    caller, callee = AdaptiveLink(robust_control=True), AdaptiveLink(robust_control=True)
    call = Frame(type=FrameType.CONNECT, session_id=42, payload=b"\x00" * 14, end_of_turn=True)
    audio, rung = caller.transmit([call])
    assert rung == 7
    # Each channel at its frame's own rate (the robust family runs at 4 kHz, the anchor at 48 kHz), or the noise
    # calibration is applied at the wrong rate.
    heard, _s, _u = callee.receive(make_hf_channel(caller.rung_fs(rung), cfo_hz=3.0, snr4k_db=snr4k_db, seed=seed)(audio),
                                   1, idle=True)
    assert [h.type for h in heard if h is not None] == [FrameType.CONNECT]
    ack_audio, ack_rung = callee.transmit([Frame(type=FrameType.CONNECT_ACK, session_id=42, payload=b"\x00" * 14,
                                                 end_of_turn=True)])
    back, _s, _u = caller.receive(make_hf_channel(callee.rung_fs(ack_rung), cfo_hz=-3.0, snr4k_db=snr4k_db, seed=seed + 1)(
        ack_audio), 1, expect_control=True)
    got = [h.type for h in back if h is not None]
    return float(callee._last_rx_snr if np.isfinite(callee._last_rx_snr) else np.nan), ack_rung, got


def test_a_strong_robust_call_is_answered_on_the_anchor_and_heard():
    """At +18 dB@4k the callee measures the robust call above `ANSWER_COHERENT_ABOVE_DB` (+6) and answers on rung 3,
    and the caller, whose opening is robust, decodes that coherent answer."""
    from arq.frame import FrameType
    from arq.link import ANSWER_COHERENT_ABOVE_DB
    snr, rung, got = _answer_rung(18.0, seed=11)
    assert snr >= ANSWER_COHERENT_ABOVE_DB and rung == 3 and got == [FrameType.CONNECT_ACK], (snr, rung, got)


def test_a_weak_robust_call_is_answered_on_its_own_geometry():
    """At -10 dB@4k (the weak bench path) the call reads under the +6 line, so the answer keeps rung 7's robust frame
    (the copy, Mercury)."""
    from arq.frame import FrameType
    snr, rung, got = _answer_rung(-10.0, seed=12)
    assert snr < 6.0 and rung == 7 and got == [FrameType.CONNECT_ACK], (snr, rung, got)


def test_the_first_command_after_a_robust_call_prices_a_coherent_rung_at_the_family_offset():
    """C-ref (4b baseline item 4, Mercury's start), kept by 2ag A1 variant L (2026-12-13): a session's first command,
    from a robust decode, that would name a coherent rung names the map's rung for SNR - FAMILY_CROSSING_OFFSET_DB and
    one frame. A calibrated peer's later commands are `main`'s, the plain map's full turn, whatever family the newest
    reading came off (K priced every crossing at the offset and fired FG3: WGN -2 dB 0.797x on the IC-7300 class)."""
    from arq.frame import COUNT_CODES, DOPPLER_UNKNOWN, quantize_snr
    from arq.link import FAMILY_CROSSING_OFFSET_DB, AdaptiveLink
    from arq.rate_control import DEFAULT_LADDER
    link = AdaptiveLink(robust_control=True)
    link._last_rx_rung = 7                                   # the robust call's decode
    snr = 3.5                                                # the traced WGN -2 robust read: rung 3, offset rung 10
    rung, cc, _t = link.command_for(quantize_snr(snr), DOPPLER_UNKNOWN)
    want = link._rung_for(snr - FAMILY_CROSSING_OFFSET_DB, None, keyer="peer")
    assert rung == want and COUNT_CODES[cc] == 1 and DEFAULT_LADDER[rung].mode != "robust"
    link._last_cmd_sent = (rung, cc, 0)
    plain = link._rung_for(snr, None, keyer="peer")
    assert plain != want
    rung2, cc2, _t = link.command_for(quantize_snr(snr), DOPPLER_UNKNOWN)
    assert rung2 == plain and COUNT_CODES[cc2] > 1
    link._last_rx_rung = rung                                # a coherent frame decoded
    rung3, cc3, _t = link.command_for(quantize_snr(snr), DOPPLER_UNKNOWN)
    assert rung3 == plain and COUNT_CODES[cc3] > 1


def test_a_calibrated_peers_crossing_keeps_mains_control_tier():
    """2ag A1 variant L: a calibrated peer's control tier on a robust reading is the tier the same reading commands off
    a coherent frame (`main`'s rule); L2's +5.35 dB robust reading commands the coherent tier again."""
    from arq.frame import DOPPLER_UNKNOWN, quantize_snr
    from arq.link import TIER_COHERENT, AdaptiveLink
    for snr in (5.35, 9.0, -2.0):
        tiers = []
        for last in (8, 3):                                  # robust, then coherent
            link = AdaptiveLink(robust_control=True)
            link._last_rx_rung, link._last_cmd_sent = last, (3, 0, 0)
            tiers.append(link.command_for(quantize_snr(snr), DOPPLER_UNKNOWN)[2])
        assert tiers[0] == tiers[1], (snr, tiers)
        if snr > 5:
            assert tiers[0] == TIER_COHERENT


def test_a_limp_peer_crossing_keeps_control_robust_and_probes_one_frame():
    """2ag A1: a peer whose CONNECT bit 3 is clear keys its coherent family at the safe peak, so the gap is unknown
    (+11 dB on the bench, FG5; 20 dB at the card). On a robust reading its control stays robust however strong, and a
    coherent data rung is one frame every command until a coherent frame decodes."""
    from arq.frame import COUNT_CODES, DOPPLER_UNKNOWN, quantize_snr
    from arq.link import TIER_COHERENT, TIER_SHORT, AdaptiveLink
    from arq.rate_control import DEFAULT_LADDER
    link = AdaptiveLink(robust_control=True)
    link.peer_family_calibrated = False
    link._last_rx_rung, link._last_cmd_sent = 7, (7, 0, 0)
    rung, cc, tier = link.command_for(quantize_snr(18.0), DOPPLER_UNKNOWN)
    assert DEFAULT_LADDER[rung].mode != "robust" and COUNT_CODES[cc] == 1 and tier == TIER_SHORT
    link._last_rx_rung = rung
    rung2, cc2, tier2 = link.command_for(quantize_snr(18.0), DOPPLER_UNKNOWN)
    assert COUNT_CODES[cc2] > 1 and tier2 == TIER_COHERENT


def test_a_limp_station_answers_a_strong_call_on_the_calls_geometry():
    """2ag A1: 4b's coherent answer crosses families on the answerer's own drive; in limp mode it answers on rung 7
    (Mercury's rule), so L2's unopened calls (four coherent answers unheard) cannot recur."""
    from arq.frame import Frame, FrameType
    from arq.link import AdaptiveLink
    link = AdaptiveLink(robust_control=True)
    link._connect_rx_geom, link._last_rx_snr = (7, 96), 18.0
    ack = [Frame(type=FrameType.CONNECT_ACK, session_id=42, payload=b"\x00" * 14, end_of_turn=True)]
    assert link._answer_coherent(ack)
    link.family_calibrated = False
    assert not link._answer_coherent(ack)


def test_a_limp_caller_does_not_call_coherent_first():
    """2ag A1: the peer memory read the peer's coherent frames; a limp caller's own key at the safe peak, so it calls
    robust as any call."""
    from arq.frame import Frame, FrameType
    from arq.link import AdaptiveLink
    link = AdaptiveLink(robust_control=True)
    link.call_coherent_first = True
    link.family_calibrated = False
    rungs = [link.transmit([Frame(type=FrameType.CONNECT, session_id=9, payload=b"\x00" * 13,
                                  end_of_turn=True)])[1] for _ in range(3)]
    assert rungs == [7, 5, 6], rungs


def test_a_weak_robust_call_commands_its_robust_rung_without_the_margin():
    """A robust read pricing a robust rung is the same family: no margin, no probe (the weak call keeps rung 7's turn)."""
    from arq.frame import COUNT_CODES, DOPPLER_UNKNOWN, quantize_snr
    from arq.link import AdaptiveLink
    from arq.rate_control import DEFAULT_LADDER
    link = AdaptiveLink(robust_control=True)
    link._last_rx_rung = 7
    rung, cc, _t = link.command_for(quantize_snr(-10.0), DOPPLER_UNKNOWN)
    assert DEFAULT_LADDER[rung].mode == "robust" and rung == link._rung_for(-10.0, None, keyer="peer")
    assert COUNT_CODES[cc] == COUNT_CODES[link.command_for(quantize_snr(-10.0), DOPPLER_UNKNOWN)[1]]


def test_a_plain_callee_answers_a_stream_caller_as_a_stream():
    """4g (v9 item 8): the stream caller's CONNECT sets CAP_STREAM_SESSION; a plain responder adopts the stream mode
    before anything moves, and a message caller's CONNECT leaves a plain responder as it is."""
    from arq.turn import CAP_STREAM_SESSION
    for stream, want in ((True, True), (False, False)):
        a = TurnSession(TurnRole.INITIATOR, session_id=9, config=TurnConfig(), data=b"hello", stream=stream)
        connect = a.start().frames[0]
        assert bool(connect.payload[1] & CAP_STREAM_SESSION) is stream
        b = TurnSession(TurnRole.RESPONDER, session_id=9, config=TurnConfig())
        b.on_burst([connect])
        assert b.adopted_stream is want and b._stream_mode is want


def test_a_stream_caller_delivers_to_a_plain_callee():
    """4g end to end at the FSM: a stream caller's host bytes reach a plain callee, which never sees a message completion
    marker, and the session closes when the caller closes (the plain station then records the stream as delivered)."""
    a = TurnSession(TurnRole.INITIATOR, session_id=9, config=TurnConfig(), data=b"first record ", stream=True)
    b = TurnSession(TurnRole.RESPONDER, session_id=9, config=TurnConfig())
    act, rx = a.start(), b
    appended = closed = False
    for _ in range(200):
        if a.done and b.done:
            break
        act = rx.on_burst(list(act.frames), 8.0, None)
        rx = a if rx is b else b
        if not appended and b.received_data():
            a.append(b"second record")
            appended = True
        if appended and not closed and b"second record" in b.received_data():
            a.request_close()
            closed = True
    assert b.adopted_stream and b.received_data() == b"first record second record"
    assert a.done and b.done and not b.gave_up


def test_the_start_margin_never_crosses_into_the_robust_family():
    """A -1.2 dB robust read the map prices coherent (rung 10 on wgn0) used to take the full 5 dB and command one rung-7
    frame (25.6 s); the margin now stops at the family line, so the command stays coherent."""
    from arq.frame import DOPPLER_UNKNOWN, quantize_snr
    from arq.link import AdaptiveLink
    from arq.rate_control import DEFAULT_LADDER
    link = AdaptiveLink(robust_control=True)
    link._last_rx_rung = 7
    plain = link._rung_for(-1.0, None, keyer="peer")
    rung, _cc, _t = link.command_for(quantize_snr(-1.0), DOPPLER_UNKNOWN)
    assert DEFAULT_LADDER[plain].mode != "robust" and DEFAULT_LADDER[rung].mode != "robust", (plain, rung)
    assert DEFAULT_LADDER[rung].snr_floor_db <= DEFAULT_LADDER[plain].snr_floor_db


def test_a_caller_that_knows_a_strong_peer_calls_coherent_once_then_robust():
    """The peer memory (owner 2026-11-28): `call_coherent_first` makes the first CONNECT the anchor's 2.0 s frame; an
    unanswered one falls to the robust ladder's first tier, then deeper, as any call."""
    from arq.frame import Frame, FrameType
    from arq.link import AdaptiveLink
    link = AdaptiveLink(robust_control=True)
    link.call_coherent_first = True
    rungs = [link.transmit([Frame(type=FrameType.CONNECT, session_id=9, payload=b"\x00" * 13,
                                  end_of_turn=True)])[1] for _ in range(4)]
    assert rungs == [3, 7, 5, 6], rungs
