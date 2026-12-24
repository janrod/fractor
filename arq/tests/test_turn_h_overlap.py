"""H-overlap rule R (owner 2026-10-24; `prd_insession_collision_2026-10-23.md`), session level.

R (`TurnConfig.defer_late_reply`): a reply ready after the peer's listen ceiling for it is withdrawn. Y (a confirmed
responder never keys on its own silence) was deleted at the v8 flip after it fired the turn layer's F11. The protosim
falsifier is `scripts/run_overlap_falsifier.py`.
"""
from __future__ import annotations

from dataclasses import replace

from arq.frame import FrameType
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession, TurnState


def _pair(**cfg):
    c = replace(TurnConfig(), **cfg)
    a = TurnSession(TurnRole.INITIATOR, data=bytes(range(256)) * 2, session_id=7, config=c)
    b = TurnSession(TurnRole.RESPONDER, session_id=7, config=c)
    return a, b


def _open(a, b):
    act = b.on_burst(a.start().frames, 0.0, 0.1)        # CONNECT -> CONNECT_ACK
    act = a.on_burst(act.frames, 0.0, 0.1)              # first DATA burst
    return a, b, act


def test_a_reply_inside_the_peers_ceiling_is_kept_and_a_late_one_is_withdrawn():
    a, b, act = _open(*_pair(defer_late_reply=True))
    reply = b.on_burst(act.frames, 0.0, 0.1)
    assert reply.frames and b.state is TurnState.SENDING
    deadline = b.reply_deadline_s(reply)
    assert b.late_reply_rule(reply, deadline - 0.1) is reply
    late = b.late_reply_rule(reply, deadline + 0.1)
    assert not late.frames and late.listen_s and b.late_replies_deferred == 1


def test_the_rule_is_inert_when_off_and_never_touches_teardown():
    a, b, act = _open(*_pair(defer_late_reply=False))
    reply = b.on_burst(act.frames, 0.0, 0.1)
    assert b.late_reply_rule(reply, 1e6) is reply                 # off: inert
    a2, b2, act2 = _open(*_pair(defer_late_reply=True))
    a2._key_disconnect()
    ack = b2.on_burst([a2._ctl_cache[FrameType.DISCONNECT]], 0.0, 0.1)
    assert ack.frames and ack.frames[0].type is FrameType.ACK
    assert b2.late_reply_rule(ack, 1e6) is ack                    # LINGER's ACK is never withheld


def test_withdrawing_a_keepalive_does_not_lower_the_sent_high_water_mark():
    """The live-lock the falsifier found: rolling back a KEEPALIVE to an older DATA build's mark put
    `_max_sent_abs` below chunks that had flown, and every later ack read as impossible progress (now
    `_max_sent_end`, in bytes)."""
    a, b, act = _open(*_pair(defer_late_reply=True))
    high = a._max_sent_end
    assert high > 0
    a._sent = []
    a._tx_queue = []                                              # nothing queued: an idle KEEPALIVE
    ka = a._send_turn()
    assert all(f.type is FrameType.KEEPALIVE for f in ka.frames)
    a.state = TurnState.SENDING
    a.defer_late_reply(ka)
    assert a._max_sent_end == high


def test_the_deadline_covers_one_frame_of_the_rung_the_peer_keyed():
    """On its S2 fallback the peer prices our reply at its robust frame; R priced at our coherent burst
    alone withdrew every reply to a robust burst (`sim`, 2026-10-25, liveness 158 of 416 failing)."""
    deep = 45.8
    a, b, act = _open(*_pair(defer_late_reply=True,
                             airtime_of_rate=lambda r: deep if r == 6 else 1.5))
    reply = b.on_burst(act.frames, 0.0, 0.1)
    coherent = b.reply_deadline_s(reply)
    b._peer_rate_idx = 6                                          # the peer's burst rode rung 6
    assert b.reply_deadline_s(reply) >= coherent + deep - 1.5 * len(reply.frames) - 1e-9
    assert b.late_reply_rule(reply, deep - 1.0) is reply          # a robust decode's latency is not late


def test_the_deadline_prices_the_burst_actually_heard_when_it_is_known():
    """A 6.5 s rung-7 CONNECT priced at rung 7's worst frame kept CONNECT_ACKs 20 s late (`sim`,
    2026-10-25): the heard burst's own airtime is the peer's price, the worst frame only a fallback."""
    deep = 45.8
    a, b, act = _open(*_pair(defer_late_reply=True, airtime_of_rate=lambda r: deep if r == 6 else 1.5))
    reply = b.on_burst(act.frames, 0.0, 0.1)
    b._peer_rate_idx = 6
    worst = b.reply_deadline_s(reply)
    heard = b.reply_deadline_s(reply, peer_burst_s=6.5)
    assert heard < worst and heard > b.reply_deadline_s(reply, peer_burst_s=0.01)
    assert not b.late_reply_rule(reply, heard + 0.1, 6.5).frames  # late for the burst heard


def test_a_connect_window_is_priced_for_the_connect_just_keyed():
    """Deep re-fly 6 (`RF-bench` 2026-10-25): the first CONNECT's window was priced before the link knew
    what it keyed (the ladder's worst frame, 85.6 s), so a missed first CONNECT cost 86 s and Pat's
    connect timeout expired first. Re-priced after keying, it waits for the coherent reply it asked for."""
    from scripts.run_station_sim import build_stack_pair
    (link, sess), _ = build_stack_pair(robust_control=True, allow_cross_fs=True, payload=b"x" * 100, session_id=5)
    act = sess.start()
    assert act.listen_s > 60.0                                   # built before keying: the worst frame
    link.transmit(act.frames, built_k=act.built_k)
    priced = sess.reprice_connect(act)
    assert priced.listen_s < 10.0 and priced.frames == act.frames
    assert sess.reprice_connect(TurnAction(listen_s=7.0)).listen_s == 7.0   # only a CONNECT moves
