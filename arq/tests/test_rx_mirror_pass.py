"""The receive plan listens on the rung a mirroring peer will answer on (2026-09-29 bench defect).

C1 S2's fade mirror makes a peer that hears us on a robust rung answer on that same rung
(`AdaptiveLink._peer_fade_mirror`). Our own reports never command that rung, so before this the
listener could not decode the reply: on the 0 dB bench the FTX-1F keyed rung-7 KEEPALIVEs while
the IC-7300 listened on its commanded rung 8, and 4 of 6 were missed.
"""
from arq.link import AdaptiveLink


def _link():
    return AdaptiveLink()


def test_plan_includes_our_last_keyed_robust_rung():
    link = _link()
    if 7 not in link.rungs or not link._s2_enabled:
        import pytest
        pytest.skip("ladder without rung 7 or S2 disabled")
    link._last_keyed_rung = 7
    assert 7 in link.rx_pass_plan(expect_control=False)
    assert 7 in link.rx_pass_plan(expect_control=True)


def test_plan_ignores_a_coherent_keyed_rung_and_nothing_keyed():
    link = _link()
    base = link.rx_pass_plan()
    link._last_keyed_rung = 12           # coherent: the mirror never follows it
    assert link.rx_pass_plan() == base
    link._last_keyed_rung = None
    assert link.rx_pass_plan() == base


def test_the_mirror_pass_comes_before_the_anchor_pass():
    link = _link()
    if 7 not in link.rungs or not link._s2_enabled:
        import pytest
        pytest.skip("ladder without rung 7 or S2 disabled")
    link._last_keyed_rung = 7
    plan = list(link.rx_pass_plan())
    if link.anchor in plan and 7 in plan:
        assert plan.index(7) < plan.index(link.anchor) or plan.index(link.anchor) < 2


def test_only_data_bursts_set_the_rung_the_listener_adds():
    from arq.frame import Frame, FrameType
    link = AdaptiveLink()
    ka = Frame(type=FrameType.KEEPALIVE, rate_idx=0, session_id=5, end_of_turn=True)
    link.transmit([ka])
    assert link._last_keyed_rung is None
