"""H-ctl, tiered robust control (`prd_hctl_tiered_control_2026-10-17.md`; the protocol since W-v5 B4)."""
from __future__ import annotations

import pytest

from arq.frame import Frame, FrameType
from arq.link import (_CONNECT_TIERS, _ROBUST_CONNECT_BITS, _ROBUST_CONNECT_RUNG, _SHORT_CONTROL_BITS,
                      _SHORT_CONTROL_RUNG, AdaptiveLink, robust_ctl_preamble)


def _link() -> AdaptiveLink:
    link = AdaptiveLink(robust_control=True)
    assert link.robust_control_available
    return link


def test_the_ladder_is_shortest_first_and_ends_on_the_deep_connect():
    assert _CONNECT_TIERS[-1] == (_ROBUST_CONNECT_RUNG, _ROBUST_CONNECT_BITS)
    link = _link()
    air = [link._robust_ctl_link(r, b).frame_airtime_s for r, b in link._connect_tiers()]
    assert air == sorted(air) and air[0] < 10.0 < air[-1]
    assert robust_ctl_preamble(7, _ROBUST_CONNECT_BITS) == robust_ctl_preamble(7, _SHORT_CONTROL_BITS)


def test_each_robust_connect_keyed_steps_one_tier():
    link = _link()
    link.engage_robust_establishment()
    keyed = []
    for _ in range(5):
        _audio, rung = link.transmit([Frame(type=FrameType.CONNECT, end_of_turn=True)])
        keyed.append(link._last_connect_geom)
    assert keyed == [_CONNECT_TIERS[0], _CONNECT_TIERS[1], _CONNECT_TIERS[2], _CONNECT_TIERS[2],
                     _CONNECT_TIERS[2]]
    # Re-engaging no longer restarts the ladder: that reset was the coherent-first trigger's, whose robust tiers began
    # after its coherent tries (deleted with it, 4b); a session's call walks one ladder.


def test_the_responder_answers_on_the_geometry_it_heard():
    link = _link()
    for geom in _CONNECT_TIERS:
        link._connect_rx_geom = geom
        assert link._robust_control_target(FrameType.CONNECT_ACK) == geom


def test_each_attempt_waits_for_its_own_reply():
    link = _link()
    worst = max(link.rung_worst_frame_airtime_s(r) for r in link.rungs)
    assert link.cold_start_airtime_s() == worst             # nothing keyed yet: as before
    link.call_coherent_first = True       # 4b: a capable link calls robust; the peer memory's one coherent call
    link.transmit([Frame(type=FrameType.CONNECT, end_of_turn=True)])
    assert link._last_connect_geom == "coherent"
    assert link.cold_start_airtime_s() == pytest.approx(link.link(link.anchor).frame_airtime_s)
    link.engage_robust_establishment()
    for geom in _CONNECT_TIERS:
        link.transmit([Frame(type=FrameType.CONNECT, end_of_turn=True)])
        assert link.cold_start_airtime_s() == pytest.approx(
            link._robust_ctl_link(*geom).frame_airtime_s)



def _commanded(link, snr):
    """Steer the sender's control as its peer does (frame v9, one decider per direction): the command the peer's
    receiver keys for a measurement of ``snr`` dB@4k, its tier H-ctl's rule; ``None`` is no command."""
    from arq.frame import DOPPLER_UNKNOWN, quantize_snr
    link._peer_cmd = None if snr is None else link.command_for(quantize_snr(snr), DOPPLER_UNKNOWN)

def test_lean_control_follows_the_peer_command():
    link = _link()
    link.engage_robust_establishment()
    for snr, want in ((-5.0, (_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS)),
                      (-11.0, (_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS)),
                      (-12.0, (5, 96)), (-18.0, (6, 96)), (None, (5, 96))):
        _commanded(link, snr)
        assert link._robust_control_target(FrameType.ACK) == want, snr


def test_the_receiver_tries_every_tier_and_the_short_lean_frame():
    cands = _link()._robust_control_rx_candidates()
    for geom in _CONNECT_TIERS + ((_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS), (5, 96), (6, 96)):
        assert geom in cands
    assert len(cands) == len(set(cands))
    # the window sizing sees the longest control frame each rung can now carry
    link = _link()
    assert link.rung_worst_frame_airtime_s(5) >= link._robust_ctl_link(5, _ROBUST_CONNECT_BITS).frame_airtime_s
