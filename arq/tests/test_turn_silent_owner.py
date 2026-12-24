"""Who keys after silence (research, `docs/reference/prd_silent_turn_2026-12-02.md`), session level.

Y1 (`TurnConfig.silence_owner = "initiator"`): only the initiator keys after a silent window; the responder answers only
what it heard. Yr (``"initiator_robust"``): the same, only while the path is robust. Y1x (``answer_start_window = 2``):
the keying end's window is exactly the answer-start bound. Yr with the answer-start window (mode 3) is the default
(owner GO on the design 2026-12-03).
"""
from __future__ import annotations

from dataclasses import replace

from arq.frame import FrameType
from arq.turn import DEFAULT_FADE_HOLD_S, TurnConfig, TurnRole, TurnSession, TurnState


def _pair(**cfg):
    c = replace(TurnConfig(), **cfg)
    a = TurnSession(TurnRole.INITIATOR, data=bytes(range(256)) * 2, session_id=7, config=c)
    b = TurnSession(TurnRole.RESPONDER, session_id=7, config=c)
    return a, b


def _open(a, b):
    act = b.on_burst(a.start().frames, 0.0, 0.1)        # CONNECT -> CONNECT_ACK
    act = a.on_burst(act.frames, 0.0, 0.1)              # first DATA burst
    b.on_burst(act.frames, 0.0, 0.1)                    # the responder heard it and answered
    return a, b


def _silent(s):
    return s.on_burst([], float("nan"), None)


def test_yr_on_by_default_and_both_still_seizes_as_before():
    assert TurnConfig().silence_owner == "initiator_robust" and TurnConfig().answer_start_window == 3
    a, b = _open(*_pair(silence_owner="both", answer_start_window=0))
    assert _silent(b).frames, "main: a responder keys after a silent window"
    assert _silent(a).frames


def test_y1_the_responder_stays_silent_and_the_initiator_keys():
    a, b = _open(*_pair(silence_owner="initiator"))
    act = _silent(b)
    assert not act.frames and act.listen_s and b.silent_yields == 1
    assert _silent(a).frames, "the initiator owns silence"


def test_y1_a_frame_heard_since_the_last_key_down_is_answered_once():
    """A burst heard without its end-of-turn frame (rule Y's 2026-10-25 fix #2): the next silent window answers it."""
    a, b = _open(*_pair(silence_owner="initiator"))
    b._heard_unanswered = True
    assert _silent(b).frames
    assert not _silent(b).frames, "answered once, then silent again"


def test_y1_a_located_undecoded_frame_is_answered():
    """D4 (a): a window that located a frame and could not decode it answers at its end; under Y that is an answer."""
    a, b = _open(*_pair(silence_owner="initiator"))
    b.window_missed_frame = True
    assert _silent(b).frames


def test_y1_the_answering_end_outlives_the_keying_ends_budget():
    t = [0.0]
    a, b = _open(*_pair(silence_owner="initiator", no_progress_s=180.0))
    b._rx_stream_complete = False   # a transfer still incomplete here (a delivered, idle end has 2ag B2's bound)
    b.clock = lambda: t[0]
    b._t_last_progress = 0.0
    t[0] = DEFAULT_FADE_HOLD_S - 1.0
    assert not _silent(b).done, "still listening inside the keying end's hold"
    t[0] = DEFAULT_FADE_HOLD_S + b._recovery_listen() + 1.0
    assert _silent(b).done and b.gave_up


def test_y_withdraws_no_reply():
    a, b = _open(*_pair(silence_owner="initiator", defer_late_reply=True))
    reply = b.on_burst(a._send_turn().frames, 0.0, 0.1)
    assert reply.frames
    assert b.reply_deadline_s(reply) == float("inf")
    assert b.late_reply_rule(reply, 1e6) is reply


def test_yr_the_responder_is_silent_only_on_the_robust_path():
    a, b = _open(*_pair(silence_owner="initiator_robust"))
    b.peer_path_robust = False
    assert _silent(b).frames, "coherent path: main's rules"
    b.peer_path_robust = True
    assert not _silent(b).frames, "robust path: the responder only answers"


def test_yr_the_initiators_rules_apply_on_the_robust_path_or_in_a_fade():
    """v10: the initiator's Y rules apply once it keys a robust rung or its fade-fallback listen is armed; on a healthy
    coherent path it keeps main's rules (P4 on v9 moved a coherent fading cell)."""
    a, b = _open(*_pair(silence_owner="initiator_robust"))
    a._tx_frame_airtime_s, a.fade_fallback_airtime_s = 1.3, None      # coherent, no silence run
    assert not a._y_on() and a._owns_silence()
    a.fade_fallback_airtime_s = 42.8                                   # a fade armed the fallback listen
    assert a._y_on() and a._owns_silence()
    a._tx_frame_airtime_s, a.fade_fallback_airtime_s = 42.8, None      # rung 14
    assert a._y_on() and a._owns_silence()


def test_y1x_the_keying_ends_window_is_the_answer_start_bound():
    a, b = _open(*_pair(silence_owner="initiator", answer_start_window=2,
                        answer_start_margin_s=10.0, answer_start_margin_coherent_s=4.0))
    base = a.turnaround_s + a.cfg.listen_guard_s + a.cfg.listen_keydown_bracket_s
    a._tx_frame_airtime_s = 42.8
    act = _silent(a)
    assert act.frames and abs(act.listen_s - (base + 10.0)) < 1e-9
    a._tx_frame_airtime_s = 1.3
    act = _silent(a)
    assert act.frames and abs(act.listen_s - (base + 4.0)) < 1e-9


def test_y_every_second_silent_recovery_polls():
    a, b = _open(*_pair(silence_owner="initiator"))
    kinds = []
    for _ in range(4):
        act = _silent(a)
        kinds.append(act.frames[0].type if act.frames else None)
    assert a.silence_polls >= 1
    assert FrameType.KEEPALIVE in kinds and a.state is TurnState.SENDING


def test_b1_the_answering_ends_window_is_cut_at_its_give_up_budget():
    """2ag B1 (owner 2026-12-13): the bound the code states is the bound kept. A silent window is cut at the budget
    left, so the give-up lands at the limit, not one recovery window past it (L2's WGN 0 s1: a 2084 s limit given up
    at 4305 s, the window 1184 s)."""
    from arq.turn import GIVE_UP_LISTEN_FLOOR_S
    t = [0.0]
    a, b = _open(*_pair(silence_owner="initiator", no_progress_s=180.0))
    b.clock = lambda: t[0]
    b._t_last_progress = 0.0
    b._rx_stream_complete = False   # still receiving: the hold governs (B2 below is the delivered case)
    limit = DEFAULT_FADE_HOLD_S + b._recovery_listen()
    t[0] = limit - 2.0 * b._recovery_listen()
    assert _silent(b).listen_s == b._recovery_listen(), "far from the bound, the whole window"
    t[0] = limit - 0.5 * b._recovery_listen()
    assert abs(_silent(b).listen_s - 0.5 * b._recovery_listen()) < 1e-9
    t[0] = limit - 0.5
    assert _silent(b).listen_s == GIVE_UP_LISTEN_FLOOR_S
    t[0] = limit
    assert _silent(b).done and b.gave_up


def test_b2_a_delivered_idle_responder_outlives_only_the_peers_teardown():
    """2ag B2: the whole message here and nothing of ours to send, the keying end has only its DISCONNECT governor
    left: give up at `no_progress_s` past it (Mercury's 180 s), not after the 900 s hold plus a recovery window."""
    t = [0.0]
    a, b = _open(*_pair(silence_owner="initiator", no_progress_s=180.0))
    b.clock = lambda: t[0]
    b._t_last_progress = 0.0
    b._rx_stream_complete = True
    assert b._delivered_and_idle()
    limit = 180.0 + b._peer_teardown_span_s()
    assert limit < DEFAULT_FADE_HOLD_S, limit
    t[0] = limit - 1.0
    assert not _silent(b).done
    t[0] = limit
    assert _silent(b).done and b.gave_up
    # Something of ours still queued: the hold governs as before.
    a2, b2 = _open(*_pair(silence_owner="initiator", no_progress_s=180.0))
    b2.clock = lambda: t[0]
    b2._t_last_progress = 0.0
    b2._rx_stream_complete = True
    b2._tx_queue.append((0, b"reply"))
    assert not b2._delivered_and_idle()
    t[0] = limit
    assert not _silent(b2).done
