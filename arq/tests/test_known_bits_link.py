"""The known-bit switch on the link layer: off is the link default, on reaches the trellis, and the
session identity it rests on comes from the session and nowhere else.

The switch is receiver-only and default off, the same shape as ``excise`` / ``whiten``; what
these tests pin is (a) that ``"off"`` passes ``known=None`` on every robust receive path so
the shipped decode is bit-identical, (b) that the tiers claim exactly what
``arq/known_frame.py`` says and reach the PHY, and (c) that ``absorb_window`` is the one
place the expected session id is set — from the session's own state, ``None`` in IDLE.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from arq.frame import COMPACT_K, Frame, FrameType
from arq.link import AdaptiveLink, absorb_window
from arq.phy import RungLink
from arq.turn import TurnRole, TurnSession

SID = 0x3C


def _rung16_window(frame: Frame, seed: int = 1, snr: float | None = None, compact: bool = False):
    """One rung-5 DATA frame (v8: rung 4 keys a 448-bit DATA block) in a quiet window at 4 kHz, optionally under `ccir_moderate`.
    ``compact``: keyed as DATA on the 96-bit block is, the compact deep DATA layout."""
    L = RungLink(5)
    audio = L.transmit_burst([frame.to_compact_bits(L.k) if compact else frame.to_bits(L.k)])
    if snr is not None:
        from channel_sim.profiles import make_profile
        audio = make_profile("ccir_moderate", fs=4000.0, snr4k_db=snr, seed=seed)(audio)
    return np.concatenate([np.zeros(4000), audio, np.zeros(2000)])


def test_default_is_off_and_claims_nothing():
    link = AdaptiveLink()
    assert link.known_bits == "off"
    assert link.expected_session_id is None
    assert link.known_for(link.link(5)) is None
    assert link.known_for(link.link(3)) is None
    with pytest.raises(ValueError, match="known_bits"):
        AdaptiveLink(known_bits="everything")


def test_tiers_claim_what_known_frame_says_and_never_on_a_coherent_rung():
    s = AdaptiveLink(known_bits="structural")
    assert s.known_for(s.link(5)).count == 4 + 10 + 4 + 5     # a 96-bit control frame holds no payload
    assert s.known_for(s.link(7)).count == 4 + 3 + 4 + 5      # k = 972
    assert s.known_for(s._robust_ctl_link(6, 232)).count == 4 + 5 + 4 + 5
    assert s.known_for(s.link(3)) is None
    t = AdaptiveLink(known_bits="session")
    assert t.known_for(t.link(5)).count == 23, "no session yet: structural only"
    t.expected_session_id = SID
    kb = t.known_for(t.link(5))
    assert kb.count == 31 and kb.is_hard
    # The rate_idx claim is the LINK's rung, not anything the session said.
    f = Frame(FrameType.ACK, session_id=SID, rate_idx=4, burst_len=1)
    assert not kb.agrees_with(f.to_bits(96))
    assert kb.agrees_with(dataclasses.replace(f, rate_idx=5).to_bits(96))


def test_off_decodes_bit_identically_to_the_bare_runglink(monkeypatch):
    """Every robust receive path must hand `known=None` while the switch is off."""
    link = AdaptiveLink(rungs=[5, 6])          # anchors and receives on 5
    seen = []
    orig = RungLink.receive_burst

    def spy(self, audio, n_frames=1, gate_k=None, fs=None, known=None):
        seen.append(known)
        return orig(self, audio, n_frames, gate_k=gate_k, fs=fs, known=known)

    monkeypatch.setattr(RungLink, "receive_burst", spy)
    f = Frame(FrameType.ACK, seq=1, session_id=SID, rate_idx=5, burst_len=1)    # full layout on the 96-bit block
    audio = _rung16_window(f)
    heard, _snr, used = link.receive(audio, 1)
    assert used == 5 and heard[0] == f
    assert seen and all(k is None for k in seen)
    assert link.known_bits_decodes == 0


def test_session_tier_reaches_the_trellis_and_decodes_our_frame(monkeypatch):
    link = AdaptiveLink(rungs=[5, 6], known_bits="session")
    link.expected_session_id = SID
    seen = []
    orig = RungLink.receive_burst

    def spy(self, audio, n_frames=1, gate_k=None, fs=None, known=None):
        seen.append(known)
        return orig(self, audio, n_frames, gate_k=gate_k, fs=fs, known=known)

    monkeypatch.setattr(RungLink, "receive_burst", spy)
    # DATA on the 96-bit block is the compact frame, and the claim is the compact one (version +
    # type, 7 bits); a full-layout frame on the same block (lean control) fails that parse and
    # decodes under the session claim, 31 bits, on the retry (W-v5 B4).
    f = Frame(FrameType.DATA, seq=1, session_id=SID, rate_idx=5, burst_len=1, payload=b"z")
    heard, _snr, used = link.receive(_rung16_window(f, snr=-9.0, compact=True), 1)
    assert used == 5 and heard[0].compact and (heard[0].seq, heard[0].payload) == (1, b"z")
    assert seen and seen[0] is not None and seen[0].count == 7
    assert link.known_bits_decodes >= 1
    seen.clear()
    ack = Frame(FrameType.ACK, seq=1, session_id=SID, rate_idx=5, burst_len=1)   # lean control, the full layout
    heard, _snr, used = link.receive(_rung16_window(ack, snr=-9.0), 1)
    assert used == 5 and heard[0] == ack
    assert [k.count for k in seen if k is not None][:2] == [7, 31]


def test_absorb_window_sets_the_expected_session_id_from_the_session_only():
    link = AdaptiveLink(known_bits="session")
    idle = TurnSession(TurnRole.RESPONDER, session_id=0, k=972)
    assert idle.is_idle
    absorb_window(link, idle, [], float("nan"), None, None)
    assert link.expected_session_id is None, "IDLE: a responder has no id to force yet"

    sess = TurnSession(TurnRole.INITIATOR, data=b"hi", session_id=SID, k=972)
    sess.start()                        # leaves IDLE: CONNECTING
    assert not sess.is_idle
    absorb_window(link, sess, [], float("nan"), None, None)
    assert link.expected_session_id == SID
    assert link.known_for(link.link(5)).count == 31


# --------------------------------------------------------------------------- #
# The `rate_idx` claim, pinned against the emitter that justifies it.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("ftype, robust_control", [(FrameType.DATA, False), (FrameType.ACK, False),
                                                    (FrameType.ACK, True)])
def test_every_frame_transmit_keys_carries_the_rung_it_was_keyed_on(ftype, robust_control):
    """`certain_known_bits(rate_idx=link.rate_idx)` rests on this: whatever the session stamped,
    the frame on the wire says the rung it flew on -- the ladder path and the robust-control
    path alike. If a transmit path ever stops restamping, this goes red before the claim
    can steer a decode wrong."""
    link = AdaptiveLink(rungs=[5, 6], robust_control=robust_control)
    if robust_control:
        link._robust_engaged = True
    f = Frame(ftype, seq=3, ack_seq=2, session_id=SID, rate_idx=12, burst_len=1,
              payload=b"z" if ftype is FrameType.DATA else b"", end_of_turn=True)
    audio, rung = link.transmit([f])
    assert rung in (4, 5, 6)
    rl = None if robust_control else link.link(rung)   # control off robust rides the anchor
    if rl is None:
        # A robust control burst rides a control-sized link on `rung`; try the candidates.
        for r, block in link._robust_control_rx_candidates():
            got, _ = link._robust_ctl_link(r, block).receive_burst(audio, 1)
            fr = Frame.from_bits(got[0].bits) if got and got[0].bits is not None else None
            if isinstance(fr, Frame):
                assert fr.rate_idx == r == rung
                break
        else:
            pytest.fail("the robust control burst decoded on none of the receive candidates")
    else:
        got, _ = rl.receive_burst(audio, 1)
        fr = Frame.from_bits(got[0].bits, session_id=SID)
        if ftype is FrameType.DATA and rl.k == COMPACT_K:
            # v5 keys DATA on the 96-bit block as the compact frame (W-v5 B4): no `rate_idx` on the
            # wire, and its claim (`compact_known_bits`) claims none, so there is nothing to restamp.
            assert isinstance(fr, Frame) and fr.compact
        else:
            assert isinstance(fr, Frame) and fr.rate_idx == rung
    assert f.rate_idx == 12, "the session's own frame object must not be rewritten"


# ---- owner gate 15 of 2026-09-28: the "crawl" tier, the deployable's default ------------- #
def test_crawl_tier_claims_structural_on_the_crawl_96_bit_blocks_only():
    """`structural` on rungs 4/5/6's 96-bit blocks (data AND lean control); nothing on the
    972-bit mid rungs, the short rung-7 control frame, the 232-bit robust CONNECT block or a
    coherent rung. `session_id` is never claimed, whatever the session knows."""
    c = AdaptiveLink(known_bits="crawl")
    s = AdaptiveLink(known_bits="structural")
    c.expected_session_id = SID
    for r in (5, 6):                                   # the 96-bit crawl blocks (rung 4's DATA is 448 since v8)
        kb = c.known_for(c.link(r))
        assert kb is not None and kb.count == 23
        ref = s.known_for(s.link(r))
        assert np.array_equal(kb.mask, ref.mask) and np.array_equal(kb.values, ref.values)
    for r in (5, 6):
        assert c.known_for(c._robust_ctl_link(r, 96)).count == 23       # lean control block
    for r in (7, 8, 9):
        assert c.known_for(c.link(r)) is None
    assert c.known_for(c._robust_ctl_link(7, 96)) is None              # A7 (a) short frame
    assert c.known_for(c._robust_ctl_link(6, 232)) is None             # robust establishment
    assert c.known_for(c.link(3)) is None


def test_crawl_tier_is_off_while_idle():
    link = AdaptiveLink(known_bits="crawl")
    link._rx_idle = True
    assert link.known_for(link.link(5)) is None
    assert link.known_bits_idle_skips == 1


def test_the_station_defaults_to_the_crawl_tier_and_can_turn_it_off():
    """Read statically, not imported (the station module pulls hardware-guarded deps): the flag's
    default and the fallback its builder reads are both "crawl", and "off" stays a choice."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[2] / "scripts" / "stations"
           / "station_v0_03.py").read_text()
    assert 'choices=("off", "crawl", "structural", "session")' in src
    assert 'default="crawl"' in src.split('"--known-bits"', 1)[1][:200]
    assert 'known_bits=getattr(args, "known_bits", "crawl")' in src


def test_crawl_tier_decodes_our_frame_in_session(monkeypatch):
    link = AdaptiveLink(rungs=[5, 6], known_bits="crawl")
    link.expected_session_id = SID
    seen = []
    orig = RungLink.receive_burst

    def spy(self, audio, n_frames=1, gate_k=None, fs=None, known=None):
        seen.append(known)
        return orig(self, audio, n_frames, gate_k=gate_k, fs=fs, known=known)

    monkeypatch.setattr(RungLink, "receive_burst", spy)
    f = Frame(FrameType.DATA, seq=1, session_id=SID, rate_idx=5, burst_len=1, payload=b"z")
    heard, _snr, used = link.receive(_rung16_window(f, snr=-9.0, compact=True), 1)
    assert used == 5 and heard[0].compact and (heard[0].seq, heard[0].payload) == (1, b"z")
    assert seen and seen[0] is not None and seen[0].count == 7      # the compact claim (W-v5 B4)
    seen.clear()
    ack = Frame(FrameType.ACK, seq=1, session_id=SID, rate_idx=5, burst_len=1)   # lean control, the full layout
    heard, _snr, used = link.receive(_rung16_window(ack, snr=-9.0), 1)
    assert used == 5 and heard[0] == ack
    assert [k.count for k in seen if k is not None][:2] == [7, 23]  # then the crawl claim
