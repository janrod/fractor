"""Reply at a lost-handoff burst's announced end (owner gate 2026-10-06).

`docs/reference/prd_late_reply_2026-10-02.md`, "Part (a), its missing half". The receive side
resolves a window as ``announced_end`` when the decoded frames' announced burst length says the
burst is over although its ``end_of_turn`` frame was lost. Before this gate the turn layer stayed
silent and waited for the sender to time out and resend the whole burst; on `RF-bench`
2026-10-05/06 that was 9/17, 17/35 and 8/31 data windows. Every incumbent replies at start + known
length (ARDOP, VARA, PACTOR, Mercury; STANAG 5066's time-to-end). These tests pin our
implementation of that copy, not whether it beats the old rule.
"""

from __future__ import annotations

from arq.frame import FrameType
from arq.turn import TurnConfig, TurnRole, TurnSession

MSG = b"REPLY AT THE ANNOUNCED END " * 40     # several chunks, so a burst has many frames


def _pair(cfg: TurnConfig | None = None):
    cfg = cfg or TurnConfig()
    return (TurnSession(TurnRole.INITIATOR, data=MSG, session_id=11, config=cfg, compress=False),
            TurnSession(TurnRole.RESPONDER, session_id=11, config=cfg))


def _connected(cfg: TurnConfig | None = None):
    """Run CONNECT / CONNECT_ACK, and return (A, B, A's first DATA burst action)."""
    A, B = _pair(cfg)
    act = A.start()
    ack = B.on_burst(list(act.frames), 0.0, 0.2)
    data = A.on_burst(list(ack.frames), 0.0, 0.2)
    assert all(f.type is FrameType.DATA for f in data.frames)
    assert len(data.frames) >= 3, "the test needs a multi-frame burst"
    assert data.frames[-1].end_of_turn
    return A, B, data


def _lose_handoff(frames):
    """The burst as received with its last (handoff) frame lost."""
    return list(frames[:-1]) + [None]


def test_silent_without_the_announced_end_signal():
    """Shipped behaviour is untouched when the receive side does not report the announced end."""
    _, B, data = _connected()
    B.ingest(_lose_handoff(data.frames), 0.0, 0.2)
    act = B.advance()
    assert not act.frames, "no handoff and no announced end: the receiver must stay silent"
    assert B.announced_end_replies == 0


def test_replies_at_the_announced_end_with_a_sack():
    _, B, data = _connected()
    B.ingest(_lose_handoff(data.frames), 0.0, 0.2, burst_over=True)
    act = B.advance()
    assert act.frames, "the burst's announced end has passed: the turn is ours"
    assert B.announced_end_replies == 1
    reply = act.frames[-1]
    assert reply.end_of_turn, "the reply hands the turn back"
    # The pointer stops at the lost frame's first byte: the sender learns exactly what to resend.
    assert reply.ack_seq == data.frames[-1].seq % (1 << 16)
    assert not B._last_burst_whole, "a burst whose tail was lost is never 'all received'"


def test_the_sender_resends_only_what_was_lost():
    A, B, data = _connected()
    lost = data.frames[-1]
    B.ingest(_lose_handoff(data.frames), 0.0, 0.2, burst_over=True)
    reply = B.advance()
    nxt = A.on_burst(list(reply.frames), 0.0, 0.2)
    resent = [f for f in nxt.frames if f.type is FrameType.DATA and f.seq == lost.seq]
    assert resent, "the frame the receiver did not get is in the next burst"
    already = {f.seq for f in data.frames[:-1]}
    assert not any(f.seq in already for f in nxt.frames if f.type is FrameType.DATA), \
        "frames the receiver acknowledged are not resent"


def test_off_switch_restores_the_silent_rule():
    _, B, data = _connected(TurnConfig(reply_at_announced_end=False))
    B.ingest(_lose_handoff(data.frames), 0.0, 0.2, burst_over=True)
    assert not B.advance().frames
    assert B.announced_end_replies == 0


def test_an_empty_window_is_still_a_timeout():
    """The signal alone never takes the turn: at least one DATA frame of this session decoded."""
    _, B, data = _connected()
    B.ingest([None] * len(data.frames), 0.0, 0.2, burst_over=True)
    B.advance()
    assert B.announced_end_replies == 0


def test_signal_does_not_leak_into_the_next_window():
    """`burst_over` describes one window; the next ingest without it is silent again."""
    _, B, data = _connected()
    B.ingest(_lose_handoff(data.frames), 0.0, 0.2, burst_over=True)
    B.advance()
    B.ingest(_lose_handoff(data.frames), 0.0, 0.2)
    assert not B.advance().frames


def test_session_completes_when_every_handoff_is_lost():
    """End to end: each DATA burst loses its handoff, the receiver reports the announced end,
    and the transfer still completes intact -- with no burst resent whole."""
    A, B = _pair()
    act = A.start()
    tx, rx = A, B
    for _ in range(200):
        if A.done and B.done:
            break
        frames = list(act.frames)
        data_burst = frames and all(f.type is FrameType.DATA for f in frames) and len(frames) > 1
        heard = _lose_handoff(frames) if data_burst else frames
        rx.ingest(heard, 0.0, 0.2, burst_over=bool(data_burst))
        act = rx.advance()
        tx, rx = rx, tx
    assert B.received_data() == MSG
    assert B.announced_end_replies > 0


def test_protosim_answers_a_coherent_burst_whose_handoff_was_lost_as_the_station_does(monkeypatch):
    """The station's coherent windows resolve at a burst's announced end when its handoff frame is lost (`--scheduled-end`,
    default on since 2026-10-06), and the session answers. Protosim passed no `burst_over`, so its responder stayed
    silent until the sender's ceiling: at a fade to 0 dB (seed 14) it decoded 3 of 5 rung-3 frames and keyed nothing
    for 130 s (`sim`, 2026-11-12, `prd_deep_fade_control_2026-11-12.md` §8). Both arms on the same seed."""
    from arq import protosim as ps
    from arq import turn as T
    from arq import wallclock_sim as W
    over = []
    orig = T.TurnSession.ingest

    def ingest(self, heard, *a, burst_over=False, **k):
        over.append(bool(burst_over))
        return orig(self, heard, *a, burst_over=burst_over, **k)
    monkeypatch.setattr(T.TurnSession, "ingest", ingest)
    sc = next(s for s in ps.default_scenarios() if s.name == "fade+6-to-0@8s")
    rec = ps.run_one(sc, 14)
    assert any(over) and rec["delivery_complete"] and rec["t_delivered_s"] < 100.0
    over.clear()
    monkeypatch.setattr(W.WallClockStation, "station_scheduled_end", False)
    assert not any(over) and ps.run_one(sc, 14)["delivery_complete"] and not any(over)
