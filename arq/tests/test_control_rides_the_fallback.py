"""C1, the anchor pin: control rides the S2 fallback rung, capped at rung 7 (owner gate 13, 2026-09-28).

`docs/bench_results/c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md` (the gate's evidence and
the 2026-09-28 implementation note). What is pinned here is the ROUTING rule and the fact that
`transmit_rung` names the rung `transmit` actually keys; the delivered-goodput verdict lives in the
doc because it is a `sim` sweep, not a unit property.
"""
from __future__ import annotations

import pytest

from arq.frame import Frame, FrameType
from arq.link import (_CONTROL_FALLBACK_CAP_RUNG, _SHORT_CONTROL_RUNG, AdaptiveLink)


def _armed(link: AdaptiveLink, silent: int) -> AdaptiveLink:
    link._consecutive_silent = int(silent)
    return link


def _ack() -> Frame:
    return Frame(type=FrameType.ACK, session_id=3, end_of_turn=True)


def test_the_cap_is_rung_19():
    assert _CONTROL_FALLBACK_CAP_RUNG == 7 == AdaptiveLink.control_fallback_cap


def test_unarmed_control_keeps_the_anchor():
    link = AdaptiveLink()
    assert link.fade_fallback_rung is None
    assert link.transmit_rung([_ack()]) == link.anchor
    assert link.transmit([_ack()])[1] == link.anchor


@pytest.mark.parametrize("silent", [3, 6, 9, 12, 15, 18, 40])
def test_transmit_rung_names_the_rung_transmit_keys(silent):
    """At every depth of the walk (8 -> 9 -> 7 -> 4 -> 5 -> 6) lean control keys rung 7 --
    the short frame -- and `transmit_rung` says so, where it used to say "the anchor" while the
    radio keyed rung 7. The H6 refit reads `transmit_rung`, so the two must agree."""
    link = _armed(AdaptiveLink(), silent)
    assert link.fade_fallback_rung is not None
    predicted = link.transmit_rung([_ack()])
    _audio, keyed = link.transmit([_ack()])
    assert predicted == keyed == _SHORT_CONTROL_RUNG


@pytest.mark.parametrize("silent,expect", [(3, 8), (6, 9), (9, 7), (12, 7), (18, 7)])
def test_full_frame_fallback_is_capped_at_the_k972_family(silent, expect, monkeypatch):
    """With the short route off (the measurement arm), control rides the fallback rung itself, and
    never leaves rung 7's block family: rung 4 declares the SAME -11.0 floor as rung 7 but flies
    k=96, which is the family the cap exists to keep control out of (k=96 caps 0/8 at -18 dB)."""
    link = _armed(AdaptiveLink(), silent)
    monkeypatch.setattr(AdaptiveLink, "_short_control_tx", property(lambda self: False))
    fb = link.fade_fallback_rung
    assert link.transmit_rung([_ack()]) == expect, f"fallback {fb}"
    assert link.transmit([_ack()])[1] == expect


def test_cap_none_restores_the_anchor_pin(monkeypatch):
    link = _armed(AdaptiveLink(), 9)
    monkeypatch.setattr(AdaptiveLink, "_short_control_tx", property(lambda self: False))
    link.control_fallback_cap = None
    assert link.transmit_rung([_ack()]) == link.anchor
    assert link.transmit([_ack()])[1] == link.anchor


@pytest.mark.parametrize("ftype", [FrameType.CONNECT, FrameType.CONNECT_ACK])
def test_connect_keeps_the_anchor_even_with_a_fallback_armed(ftype):
    """Silence is counted only inside a session, so an armed fallback at CONNECT time is stale;
    a CONNECT_ACK on it would land where a fresh initiator is not listening."""
    link = _armed(AdaptiveLink(), 12)
    f = Frame(type=ftype, session_id=3, payload=b"\x00" * 6, end_of_turn=True)
    assert link.transmit_rung([f]) == link.anchor
    assert link.transmit([f])[1] == link.anchor


def test_the_mirror_moves_the_hearing_end_off_the_anchor():
    """The case the pin silently defeated: the end that still HEARS never counts silence, and its
    ACKs rode rung 3 while its peer was on rung 7. The mirror arms it; its ACK leaves the anchor."""
    link = AdaptiveLink()
    link._peer_tx_rung = 7
    assert link._consecutive_silent == 0
    assert link.fade_fallback_rung == 7
    assert link.transmit_rung([_ack()]) == link.transmit([_ack()])[1] == _SHORT_CONTROL_RUNG


def test_a_ladder_without_the_cap_rung_keeps_the_anchor():
    rungs = [r for r in AdaptiveLink().rungs if r != 7]
    link = _armed(AdaptiveLink(rungs=rungs), 9)
    assert link.fade_fallback_rung is not None
    assert link.transmit_rung([_ack()]) == link.anchor
