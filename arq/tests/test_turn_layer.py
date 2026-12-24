"""The turn layer's session half (`docs/reference/prd_turn_layer_2026-11-09.md` §3.2, §3.3; step 4a).

A burst is the geometry table's full turn on the keying rung, cut shorter by the queue (the default since the v8 flip);
a chunk that already flew beyond the SACK bitmap's reach waits for the cumulative ack (the review's B2); new data is
cut only inside the in-flight span bound, and a queue with nothing sendable still ends (the re-review's N3).
"""
from __future__ import annotations

import pytest

import arq.turn as T
from arq.frame import FrameType
from arq.turn_layer import n_max
from arq.tests._report import report


def _pair(n_blocks: int, size: int, k: int = 972):
    cfg = T.TurnConfig(frame_airtime_s=1.3, max_burst_frames=16, max_burst_retries=16)
    a = T.TurnSession(T.TurnRole.INITIATOR, data=bytes(range(256)) * (size // 256 + 1), session_id=7, k=k,
                      config=cfg, compress=False)
    b = T.TurnSession(T.TurnRole.RESPONDER, session_id=7, k=k, config=cfg, compress=False)
    act = b.on_burst(a.start().frames, 10.0, None)
    for s in (a, b):
        s.rechunk(k, n_blocks)
    return a, b, act


def test_the_table_sets_the_burst_and_the_queue_cuts_it():
    """The 16-frame cap and the 15 s budget no longer bound a turn: a 31-block cap gives 31 blocks."""
    a, b, act = _pair(31, 31 * 108)
    burst = a.on_burst(act.frames, 10.0, None)
    assert sum(f.type is FrameType.DATA for f in burst.frames) == 31


def test_the_robust_trains_follow_the_slot():
    """The scope the falsifiers set, pinned for every robust rung in both profiles, so the code and the step-0 record
    (`turn_layer_steps_0ab_2026-11-09.md`) cannot drift: rung 8 trains (10 blocks at 60 s, 4 under the 45 s host
    turn); rung 7 three blocks at 60 s (its F1 passed with the per-block CFO, 2026-11-10), one under a host; rung 9 one
    block until its train passes F1 (`TRAIN_N_LIMIT`); rung 4 one 448-bit block; rungs 5 / 6
    / 14 today's single frame (`KEPT_FRAME_RUNGS`; rung 5 was left off it and flew a 5-block train no F1 had checked);
    under a host, rungs 14 / 6 off the ladder."""
    rungs = (4, 5, 6, 7, 8, 9, 14)
    assert [n_max(r) for r in rungs] == [1, 1, 1, 3, 10, 1, 1]
    assert [n_max(r, host=True) for r in rungs] == [1, 1, 0, 1, 4, 1, 0]


def _resent_tail(n_blocks: int) -> tuple[list[int], set[int], int]:
    a, b, act = _pair(n_blocks, 62 * 108)
    data = [f for f in a.on_burst(act.frames, 10.0, None).frames if f.type is FrameType.DATA]
    nxt = a.on_burst(b.on_burst(data[1:], 10.0, None).frames, 10.0, None)
    return [f.seq for f in nxt.frames if f.type is FrameType.DATA], {f.seq for f in data[9:]}, data[0].seq


def test_the_deferral_is_what_spares_the_tail(monkeypatch):
    """The counterfactual: the layer's 31-block train without the deferral resends delivered blocks past the reach."""
    monkeypatch.setattr(T.TurnSession, "_deferred", lambda self, idx, payload: False)
    sent, tail, _first = _resent_tail(31)
    assert tail & set(sent)


def test_a_lost_first_block_of_a_long_train_resends_it_not_the_tail():
    """F12's unit test: a 31-block train loses block 1; the full report's SACK reaches blocks 2-9 only, and the
    blocks past its reach are held for all the sender knows. The next burst carries block 1 and new data, never
    blocks 10-31 (without the deferral it resent 22 delivered blocks)."""
    a, b, act = _pair(31, 62 * 108)
    burst = a.on_burst(act.frames, 10.0, None)
    data = [f for f in burst.frames if f.type is FrameType.DATA]
    assert len(data) == 31
    reply = b.on_burst(data[1:], 10.0, None)        # block 1 lost
    nxt = a.on_burst(reply.frames, 10.0, None)
    sent = [f.seq for f in nxt.frames if f.type is FrameType.DATA]
    first = data[0].seq
    tail = {f.seq for f in data[9:]}
    assert sent and sent[0] == first, "the lost block is resent first"
    assert not tail & set(sent), "a block past the SACK reach was resent"


def test_the_span_bound_keeps_the_in_flight_assertion_unreachable():
    """F20's unit test: 31-block turns on a 5184-bit block with the frontier block dropped three turns running; new
    data stops at the span bound instead of reaching `_BYTE_WINDOW`'s assertion."""
    a, b, act = _pair(31, 400 * 635, k=5184)
    hole = None
    for _turn in range(3):
        burst = a.on_burst(act.frames, 10.0, None)
        data = [f for f in burst.frames if f.type is FrameType.DATA]
        hole = data[0].seq if hole is None else hole
        act = b.on_burst([f for f in data if f.seq != hole], 10.0, None)
    lo = a._chunk_start(min(i for i, _ in a._tx_queue))
    assert a._max_sent_end - lo < T._BYTE_WINDOW


def test_the_table_prices_on_the_callers_link_and_builds_no_code(monkeypatch):
    """The table's first call sits in the keying path: priced on the caller's cached link it constructs no
    `RungLink` (a fresh one builds the rung's code, up to 6 s on rung 13; stack-sim 2026-11-09 saw each station key its
    first DATA turn 1.1 s late)."""
    import arq.turn_layer as tl
    from arq.phy import RungLink
    links = {r: RungLink(r) for r in (3, 8, 13)}
    monkeypatch.setattr(tl, "_N_MAX", {})
    built = []
    orig = RungLink.__init__
    monkeypatch.setattr(RungLink, "__init__", lambda self, *a, **k: (built.append(a), orig(self, *a, **k))[1])
    assert [tl.n_max(r, link=links[r]) for r in (3, 8, 13)] == [9, 10, 5]
    assert built == []


def test_a_train_reaching_a_one_block_rung_is_trimmed_at_the_key():
    """Stack-sim 2026-11-09: a 10-block train cut for rung 8 reached rung 7 (then one block a turn) and keyed 186 s until
    the PTT watchdog dropped it. The key-time refit trims to the table's turn on the keying rung: rung 9 keys one block
    (`TRAIN_N_LIMIT`), rung 7 since its F1 passed three."""
    import arq.link as L
    import arq.turn_layer as tl
    link = L.AdaptiveLink(rungs=[3, 7, 8, 9], adaptive=True)
    a, b, act = _pair(10, 20 * 108)
    report(link, -3.0, 0.1)
    assert link.tx_rung == 8
    burst = a.on_burst(act.frames, 10.0, None)
    assert sum(f.type is FrameType.DATA for f in burst.frames) == 10
    # Rung 9 through a ladder of the anchor and rung 9: priced on trains (rc-alpha 2026-11-28), rungs 7 and 8 beat rung 9
    # at -6 dB.
    nine = L.AdaptiveLink(rungs=[3, 9], adaptive=True)
    report(nine, -6.0, 0.1)
    assert nine.tx_rung == 9 and tl.n_max(9) == 1
    fitted = L.refit_for_rung(nine, a, burst)
    assert sum(f.type is FrameType.DATA for f in fitted.frames) == 1
    report(link, -10.0, 0.1)
    assert link.tx_rung == 7 and tl.n_max(7) == 3
    fitted = L.refit_for_rung(link, a, burst)
    assert sum(f.type is FrameType.DATA for f in fitted.frames) == 3


def test_a_burst_built_at_the_keying_rungs_k_is_trimmed_at_that_k_after_the_session_was_re_cut_for_another():
    """Protosim 2026-11-12 (a fade to -13 dB with honest reports): a train built for rung 7 (k = 972), the session then
    re-cut for rung 5 (k = 96), the report back on rung 14 (k = 972, one block a turn). The built k matched the keying
    rung, so the refit skipped its re-cut and trimmed the train at the session's stale k = 96; `transmit` raised
    "a burst cut at k=96 reached rung 14" and the session died. The refit re-cuts whenever the session's cut is not the
    keying rung's."""
    import arq.link as L
    import arq.turn_layer as tl
    link = L.AdaptiveLink(rungs=[3, 5, 7, 14], adaptive=True)
    a, b, act = _pair(3, 20 * 108)
    report(link, -10.0, 0.1)
    assert link.tx_rung == 7 and link.tx_k == 972 and tl.n_max(7) == 3
    burst = a.on_burst(act.frames, 10.0, None)
    assert burst.built_k == 972 and sum(f.type is FrameType.DATA for f in burst.frames) == 3
    report(link, -17.0, 0.1)
    assert link.tx_rung == 5 and link.tx_k == 96
    a.rechunk(link.tx_k, link.tx_max_burst_frames, link.tx_frame_airtime_s)
    report(link, -14.0, 0.1)
    assert link.tx_rung == 14 and link.tx_k == 972 and tl.n_max(14) == 1 and a.k == 96
    fitted = L.refit_for_rung(link, a, burst)
    assert fitted.built_k == 972 and sum(f.type is FrameType.DATA for f in fitted.frames) == 1
    assert link.transmit_rung(fitted.frames, fitted.built_k) == 14


def test_the_ceiling_covers_the_peers_full_turn():
    """After a one-block turn the peer may key a full train; the listener's ceiling must outlast it (stack-sim
    2026-11-09: a responder keyed recovery twice into a 57 s train)."""
    import arq.turn_layer as tl
    a, b, act = _pair(10, 20 * 108)
    a._peer_rate_idx = 8
    a._peer_burst_frames = 1
    short = a._listen_for(1)
    a.turn_layer_peer_turn_s = tl.n_max(8) and tl.full_turn_s(8)
    assert a.turn_layer_peer_turn_s == pytest.approx(57.36, abs=0.1)
    assert a._listen_for(1) > a.turn_layer_peer_turn_s > short


def test_a_control_only_peers_window_is_its_longest_reply_shape():
    """Rule 3 (§3.5): a peer heard, never with data, its last frame saying its queue is empty, can only answer with a
    control shape, so the owner's window is that shape plus T and G, not a full train on the commanded rung (121-237 s
    windows on stack-sim, 2026-11-09). Its next frame setting more-queued, or any DATA from it, restores the train."""
    cfg = T.TurnConfig(frame_airtime_s=1.3)
    a = T.TurnSession(T.TurnRole.INITIATOR, data=b"x" * 3000, session_id=7, k=972, config=cfg, compress=False)
    a.heard_from_peer = a._peer_queue_known = True
    a.commanded_frame_airtime_s, a.commanded_burst_cap = 13.3, 10
    a.turn_layer_peer_turn_s = 57.4
    a.turn_layer_reply_max_s = 4.5
    short = a._listen_for(1)
    assert short <= 4.5 + a.turnaround_s + cfg.listen_guard_s + 1e-9
    a._peer_more_queued = True                       # the peer announces data a turn ahead
    assert a._listen_for(1) > 57.4
    a._peer_more_queued, a._peer_had_data = False, True
    assert a._listen_for(1) > 57.4                   # a peer that has had data keeps its data slot


def test_the_control_shape_leaves_out_the_connect_geometries():
    """Rule 3's bound is a connected peer's control reply: stack-sim 2026-11-10 held a -6 dB@4k initiator 86 s on a lost
    2.5 s reply, the bound carrying the 84.1 s 232-bit CONNECT tier. At -6 the longest is rung 9's own frame (a mirrored
    KEEPALIVE); below -17 rung 6's lean frame."""
    import arq.link as L
    # -6 dB commands rung 7 since its train is priced (rc-alpha 2026-11-28; rung 9's 18.2 s frame before): its 25.6 s
    # frame is then the longest control reply.
    expect = {-6.0: (7, 25.563), -18.0: (6, 45.756)}
    for report, (rung, longest) in expect.items():
        link = L.AdaptiveLink(robust_control=True, adaptive=True)
        link.detected_ack_armed_fn = lambda: True
        link.engage_robust_establishment()
        link._reported_snr = report
        assert rung in link.rx_pass_plan(True)
        assert max(link.reply_shapes_s(True, True)) > 80.0          # the CONNECT tiers the window still decodes
        assert max(link.control_reply_shapes_s()) == pytest.approx(longest, abs=0.01)


def test_only_a_flagged_post_connect_frame_tells_the_peers_queue():
    """A CONNECT_ACK leaves more-queued at its default and a detected ACK carries none, so neither makes a peer
    control-only: the responder's window for the initiator's first train, and the initiator's for the responder's first
    reply, stay today's. A KEEPALIVE saying nothing is queued does."""
    from arq.frame import Frame
    cfg = T.TurnConfig(frame_airtime_s=1.3)
    a = T.TurnSession(T.TurnRole.INITIATOR, data=b"x" * 3000, session_id=7, k=972, config=cfg, compress=False)
    a.ingest([Frame(FrameType.CONNECT_ACK, session_id=7)])
    assert not a._peer_sends_control_only()
    ka = Frame(FrameType.KEEPALIVE, session_id=7, end_of_turn=True)
    ka.detected_ack = 1
    a.ingest([ka])
    assert not a._peer_sends_control_only()
    a.ingest([Frame(FrameType.KEEPALIVE, session_id=7, end_of_turn=True, more_queued=False)])
    assert a._peer_sends_control_only()


def test_a_station_that_said_it_has_nothing_announces_its_first_data():
    """The sending half of rule 3: having told the peer its queue is empty, a station's first data turn is a
    KEEPALIVE with more-queued (the peer then prices a data slot); the data flies on the next."""
    a, b, act = _pair(4, 4 * 108)
    b._said_empty = True                           # b's earlier replies said nothing was queued
    b._tx_queue = list(a._tx_queue)                # its host hands it data
    burst = b._build_burst()
    assert [f.type for f in burst] == [FrameType.KEEPALIVE] and burst[0].more_queued
    assert b.data_announcements == 1 and not b._said_empty
    assert any(f.type is FrameType.DATA for f in b._build_burst())


def test_a_rung_entered_in_silence_slow_starts_until_a_turn_on_it_is_answered():
    """Slow start (TCP's, per rung) for a robust train rung the session fell to in silence (the fade fallback stepping
    down blind): one block until a turn on it is answered, then the table's train. Three unanswered 58 s trains made
    each fallback step ~170 s (protosim, -13 dB then vanish at 300 s: 9 of 16 delivered against v7's 15). A rung a
    report commanded keeps its train (a ramping fade's trains on the way down: -18 dB 1.13x against 0.99x when every
    move slow-started); a coherent rung's turn (frames <= 3 s) never slow-starts."""
    a, b, act = _pair(10, 40 * 108)
    a._tx_frame_airtime_s, a.tx_rung_idx = 13.3, 8       # a robust train rung, cap 10, as the link stamps it
    a.tx_on_fallback = True                              # entered in silence: the fade fallback stepped here
    first = [f for f in a.on_burst(act.frames, 10.0, None).frames if f.type is FrameType.DATA]
    assert len(first) == 1
    reply = b.on_burst(first, 10.0, None)                 # answered on rung 8
    second = [f for f in a.on_burst(reply.frames, 10.0, None).frames if f.type is FrameType.DATA]
    assert len(second) == 10
    a.tx_rung_idx, a.tx_on_fallback = 9, False           # a report commands rung 9: it keeps its train
    assert a._max_frames() == 10
    a.tx_rung_idx, a.retries = 7, 1                      # falling to rung 7 in silence: one block
    assert a._max_frames() == 1
    a._tx_frame_airtime_s, a.tx_rung_idx = 1.3, 3        # a coherent rung's frame: no slow start
    assert a._max_frames() == 10
