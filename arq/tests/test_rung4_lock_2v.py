"""BACKLOG 2v (owner GO 2026-11-30): the deep path's rung-4 lock, one test per link of the chain.

Real-time stack-sim at -12.5 to -13 dB@4k (`docs/bench_results/rung4_lock_2v_2026-11-30.md`): two missed detected
ACKs billed the commanded rung 14 as lost frames and the dead-rung ledger killed it; the move to the best slower rung
ranked rung 4 first, below its -12.2 dB floor; the peer obeyed, and the S2 mirror read obedience as a fade fallback and
moved the data direction onto rung 4 too. Each test fails on `main` at `b7de3f1e`. The second link (the move's rank) is
not fixed here: its fix fired falsifier V2 and was withdrawn (the record).
"""
from __future__ import annotations


from arq.frame import quantize_snr
from arq.link import AdaptiveLink, DeliveryFeed, _feed_ledger, feed_outer_loop
from arq.turn import TurnConfig, TurnRole, TurnSession

MSG = bytes(range(256)) * 12


def _clock_sess(**attrs):
    class _Sess:
        ingested_frames: list = []
        now = 0.0
        clock = staticmethod(lambda: _Sess.now)
    for k, v in attrs.items():
        setattr(_Sess, k, v)
    return _Sess


def _dark_windows(link, sess, n):
    feed = DeliveryFeed()
    for k in range(n):
        sess.now = 60.0 * (k + 1)
        feed_outer_loop(link, sess, True, feed)
        _feed_ledger(link, sess, True)


def test_dark_windows_where_the_peer_may_have_owed_only_a_detected_ack_kill_at_the_base_run_not_the_shortcut():
    """V-a: the data sender commands its peer rung 14 at -13 dB (within 3 dB of its floor); the peer has nothing queued
    and answers with detected ACKs, so a window that heard none may be a missed code. Two such windows, which killed
    rung 14 on real-time stack-sim, leave it alive; four still kill it (a peer that heard nothing answers on the rung,
    and its lost replies must still move the command). Where a frame on the rung was due, two kill it as before."""
    link = AdaptiveLink(robust_control=True)
    snr_q = quantize_snr(-13.0)
    rung, _, _ = link.command_for(snr_q, 255)
    assert rung == 14
    for due, alive_after, dead_after in ((False, 3, 4), (True, 1, 2)):
        for n, alive in ((alive_after, True), (dead_after, False)):
            lk = AdaptiveLink(robust_control=True)
            lk._report_rungs.append(rung)
            lk._last_rx_snr = -13.0
            sess = _clock_sess(peer_due_on_command=due)
            _dark_windows(lk, sess, n)
            assert (rung not in lk._ledger.dead_set(sess.now)) is alive, (due, n)


def test_the_session_owes_a_frame_on_the_command_only_when_data_or_a_full_report_is_due():
    """V-a's session half: once the peer has said its queue is empty, its reply is due on the commanded rung only when
    detected ACKs are not agreed or its budget forces a full report. Whenever this end says due, the reply that comes is
    a full frame, so a missed detected ACK is never billed; a not-due reply may still be full (the closing
    acknowledgement, a changed command), which leaves that window unbilled, the safe direction."""
    cfg = TurnConfig(detected_ack_full_every=4)
    A = TurnSession(TurnRole.INITIATOR, data=MSG, session_id=9, config=cfg, compress=False, detected_ack=True)
    B = TurnSession(TurnRole.RESPONDER, session_id=9, config=cfg, detected_ack=True)
    assert A.peer_due_on_command                            # nothing heard yet: the peer's queue is unknown
    seen = []
    orig = B._maybe_detect_ack

    def spy(f):
        orig(f)
        seen.append((A.peer_due_on_command, f.detected_ack is not None))
    B._maybe_detect_ack = spy
    act = A.start()
    rx = B
    for _ in range(600):
        if A.done and B.done:
            break
        frames = act.frames
        if len(frames) == 1 and frames[0].detected_ack is not None:
            act = rx.accept_detected_ack(frames[0].detected_ack, 3.0, 0.2)
        else:
            act = rx.on_burst(list(frames), 3.0, 0.2)
        rx = A if rx is B else B
    assert B.received_data() == MSG
    assert any(dack for due, dack in seen if not due), seen         # a detected ACK owed: the window is not billed
    assert all(not dack for due, dack in seen if due), seen         # due: a full frame came


def test_a_peer_keying_the_rung_the_ledger_moved_our_command_to_obeyed_it():
    """V-c: the command a frame of ours carries is the ledger's move (rung 14 dead at -13 dB); a peer then keying that
    rung obeyed, and the S2 mirror must not read it as the peer's fade fallback. `main` skipped the ledger's moves in
    the obeyed test and mirrored rung 4 onto this end's DATA."""
    from arq.frame import Frame, FrameType
    link = AdaptiveLink(robust_control=True)
    snr_q = quantize_snr(-13.0)
    rung, _, _ = link.command_for(snr_q, 255)
    link._report_rungs.append(rung)
    sess = _clock_sess()
    _dark_windows(link, sess, 6)
    moved, _, _ = link.command_for(snr_q, 255)
    assert moved != rung
    f = Frame(type=FrameType.KEEPALIVE, session_id=7, end_of_turn=True, snr_q=snr_q)
    link.transmit([f])                                   # the command goes on the wire, stamped as the ledger moved it
    link._peer_tx_rung = moved
    assert link._peer_fade_mirror() is None


def test_a_burst_that_completes_the_stream_is_always_answered_in_full():
    """Bench 2026-12-01 s353 (`RF-bench`, -13..-15 dB): the burst carrying the stream's last bytes is answered by a full
    frame whatever the peer heard: whole, a completing burst is answered in full (`_maybe_detect_ack`'s "not whole");
    part of it, not whole; none of it, the peer answers on the rung. `main` predicted a detected ACK there whenever
    the budget had just reset (the IC had heard the peer's full report), so the three dark windows on the completing
    burst and its resends billed at the base run and rung 14 died two rounds late (983 s, 4 resends)."""
    cfg = TurnConfig(detected_ack_full_every=4)
    misses = 0
    for n in range(300, 1500, 97):
        msg = MSG[:n] if len(MSG) >= n else (MSG * (n // len(MSG) + 1))[:n]
        A = TurnSession(TurnRole.INITIATOR, data=msg, session_id=9, config=cfg, compress=False, detected_ack=True)
        B = TurnSession(TurnRole.RESPONDER, session_id=9, config=cfg, detected_ack=True)
        act, rx = A.start(), B
        for _ in range(600):
            if A.done and B.done:
                break
            frames = act.frames
            if rx is B and any(getattr(f, "stream_complete", False) for f in frames):
                misses += not A.peer_due_on_command          # the completing burst: its answer is a full frame
            if len(frames) == 1 and frames[0].detected_ack is not None:
                act = rx.accept_detected_ack(frames[0].detected_ack, 3.0, 0.2)
            else:
                act = rx.on_burst(list(frames), 3.0, 0.2)
            rx = A if rx is B else B
        assert B.received_data() == msg
    assert misses == 0, misses
