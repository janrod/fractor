"""rc-alpha's elements (`docs/bench_results/rc_alpha_2026-11-28.md`): the report's corrections reset at a family
crossing, a dark receiver's command carrying its own walk, and unheard acknowledgements deepening the control tier.
Each against the rule it copies; the protosim bars (J1, K1, the non-regression set) are in the record."""
from __future__ import annotations

from arq.frame import DOPPLER_UNKNOWN, quantize_snr
from arq.link import TIER_COHERENT, TIER_DEEP, TIER_LEAN, TIER_SHORT, AdaptiveLink
from arq.rate_control import DEFAULT_LADDER


def _link() -> AdaptiveLink:
    return AdaptiveLink(robust_control=True)


def test_a_decode_on_the_other_family_resets_the_report_s_corrections():
    """ARDOP resets its quality average on every shift: a robust decode after coherent ones zeroes OLLA (the silence term
    went with rate control revision 3 step 2, 2026-11-29; the smoothed copy with the stateful selector, 2026-12-07);
    another decode on the same family leaves it alone."""
    link = _link()
    coherent = next(i for i, p in enumerate(DEFAULT_LADDER) if p.mode == "turbo")
    robust = [i for i, p in enumerate(DEFAULT_LADDER) if p.mode == "robust"]
    link.note_decode(coherent)
    link._ctl.snr_offset_db = -1.0
    link.note_decode(robust[0])
    assert link._ctl.snr_offset_db == 0.0
    link._ctl.snr_offset_db = -1.0
    link.note_decode(robust[1])
    assert link._ctl.snr_offset_db == -1.0


def test_a_dark_receiver_commands_its_own_walk():
    """PACTOR's CS5, VARA's ACK3, Mercury's dead rung: once this end's S2 walk is armed by its silence, the command it
    stamps names the walk's robust rung, not the coherent rung its held pre-fade reading maps to."""
    link = _link()
    snr_q = quantize_snr(6.0)
    lit = link.command_for(snr_q, DOPPLER_UNKNOWN)[0]
    assert DEFAULT_LADDER[lit].mode == "turbo"
    link._consecutive_silent = int(link._ctl.fade_fallback_after_silent_windows)
    own = link._fade_rung_at(int(link._ctl.fade_fallback_after_silent_windows))
    assert own is not None and DEFAULT_LADDER[own].mode == "robust"
    assert link.command_for(snr_q, DOPPLER_UNKNOWN)[0] == own
    link.note_decode(own)                       # a decode ends the run: the map's rung again
    assert link.command_for(snr_q, DOPPLER_UNKNOWN)[0] == lit


def test_unheard_acknowledgements_deepen_the_control_tier_one_a_burst():
    """ARDOP's IRS reads a repeated frame as its acknowledgement unheard; H-ctl's CONNECT ladder goes one tier deeper
    per unanswered attempt. Each peer burst in a row that resent only acknowledged bytes deepens our control tier by
    one from the peer's command, to rung 6's at most; a burst that moves our receive state resets it."""
    link = _link()
    link.on_peer_report(6.0, (3, 1, TIER_COHERENT))
    assert link._peer_tier == TIER_COHERENT and not link._route_control_robust()
    for n, want in ((1, TIER_SHORT), (2, TIER_LEAN), (3, TIER_DEEP), (5, TIER_DEEP)):
        link.observe_acks_unheard(n)
        assert link._peer_tier == want, n
        assert link._route_control_robust()
    link.observe_acks_unheard(0)
    assert link._peer_tier == TIER_COHERENT


def test_the_session_counts_bursts_that_resent_only_acknowledged_bytes():
    """`TurnSession.acks_unheard`: +1 for a DATA burst that moved nothing and carried a duplicate, 0 again on a burst
    that moved the receive state."""
    from arq.frame import Frame, FrameType
    from arq.turn import TurnConfig, TurnRole, TurnSession
    sess = TurnSession(TurnRole.RESPONDER, session_id=7, config=TurnConfig())
    sess._rx_expected = 100
    dup = Frame(type=FrameType.DATA, rate_idx=8, session_id=0, seq=40, payload=b"x" * 20)
    new = Frame(type=FrameType.DATA, rate_idx=8, session_id=0, seq=100, payload=b"y" * 20)
    before = sess._rx_state()
    sess._dups_this_burst = False
    sess._absorb_data(dup)
    assert sess._dups_this_burst and sess._rx_state() == before
    sess._dups_this_burst = False
    sess._absorb_data(new)
    assert not sess._dups_this_burst and sess._rx_state() != before
