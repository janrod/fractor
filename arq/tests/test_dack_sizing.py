"""BACKLOG 2aa option A (owner gate 2026-12-04, `docs/reference/prd_dack_sizing_2026-12-03.md`): the detected ACK sized by
the SNR it arrives at, and where no design length reaches, the coded robust control frame instead.

At the natural drive a robust frame keys 6.63 dB above the anchor and the detected ACK, so a code answering on a robust
route arrives 6.63 dB below the frame it replaces (RF-bench s366: 0 of 7 heard at -17 to -19 dB). Sized from the route's
floor it ran outside its design point on every robust route.
"""
from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.link import DACK_ROBUST_GAP_DB, AdaptiveLink, dack_chips_for_route
from arq.rate_control import DEFAULT_LADDER
from arq.turn import TurnConfig, TurnRole, TurnSession
from modem.detected_ack import DESIGN_POINTS, DetectedAck, chips_for_floor


def _keyed_power(audio, fs):
    from arq.phy import cap_natural_drive, resample_rational
    a = cap_natural_drive(np.asarray(audio, float))
    if abs(fs - 48000.0) > 1.0:
        a = resample_rational(a, fs, 48000.0)
    live = a[np.abs(a) > 1e-9]
    return float(np.mean(live ** 2))


def test_the_gap_is_what_the_modulators_key():
    """`DACK_ROBUST_GAP_DB` re-measured: every robust rung's keyed power over the detected ACK's, at the natural drive and
    the card's 48 kHz, within 0.15 dB of it. A waveform change that moves either family must move the constant."""
    rng = np.random.default_rng(2)
    link = AdaptiveLink(robust_control=True)
    dack = np.mean([_keyed_power(DetectedAck(c).audio(1), DetectedAck(c).pb.audio_fs) for _, c in DESIGN_POINTS])
    for r, op in enumerate(DEFAULT_LADDER):
        if op.mode != "robust":
            continue
        rl = link.link(r)
        gap = 10 * np.log10(_keyed_power(rl.transmit_burst([rng.integers(0, 2, rl.k)]), rl.fs) / dack)
        assert gap == pytest.approx(DACK_ROBUST_GAP_DB, abs=0.15), (r, gap)


def test_coherent_routes_are_sized_as_before():
    """Option A changes only robust routes (falsifier DS2): a coherent route keys at the anchor's power."""
    for r, op in enumerate(DEFAULT_LADDER):
        if op.mode != "robust":
            assert dack_chips_for_route(r) == chips_for_floor(op.snr_floor_db), r


@pytest.mark.parametrize("rung, chips", [(4, 24576), (7, 24576), (8, 4096), (9, 8192), (5, None), (6, None), (14, None)])
def test_robust_routes_are_sized_by_the_arrival(rung, chips):
    """Each robust route: the shortest design length whose point is at or below its floor less the gap, or the frame."""
    assert dack_chips_for_route(rung) == chips
    if chips is not None:
        point = dict((c, s) for s, c in DESIGN_POINTS)[chips]
        assert point <= DEFAULT_LADDER[rung].snr_floor_db - DACK_ROBUST_GAP_DB + 1e-9


def _ka():
    f = Frame(type=FrameType.KEEPALIVE, session_id=9, ack_seq=4, end_of_turn=True)
    f.detected_ack = 5
    return f


def test_a_covered_robust_route_keys_the_code():
    """A rung-7 route: its floor less the gap is -17.8 dB@4k, inside 24576 chips' design, so the code is keyed."""
    link = AdaptiveLink(rungs=[7], robust_control=True)
    assert link._dack_route([_ka()]) == 7 and link.detected_ack_covers()
    before = link.detected_ack_txs
    link.transmit([_ka()])
    assert link.detected_ack_txs == before + 1


def test_an_uncovered_robust_route_flies_the_frame():
    """Rung 5's lean route: -18.1 less the gap is -24.7 dB@4k, below every design point, so the reply is the frame."""
    link = AdaptiveLink(rungs=[5, 6], robust_control=True)
    link._robust_engaged = True
    assert link._dack_route([_ka()]) == 5 and not link.detected_ack_covers()
    before = link.detected_ack_txs
    audio, rung = link.transmit([_ka()])
    assert link.detected_ack_txs == before
    assert rung == 5 and audio.size > 0


def test_the_session_sends_the_frame_where_no_length_covers():
    """The turn layer asks the link before marking a detected ACK, so an uncovered route never counts one as keyed."""
    msg = bytes(range(256)) * 12
    A = TurnSession(TurnRole.INITIATOR, data=msg, session_id=9, config=TurnConfig(), compress=False, detected_ack=True)
    B = TurnSession(TurnRole.RESPONDER, session_id=9, config=TurnConfig(), detected_ack=True)
    B.dack_covers = lambda: False
    reasons = []
    orig = B._maybe_detect_ack

    def spy(f):
        orig(f)
        reasons.append(B.last_dack_reason)
    B._maybe_detect_ack = spy
    act = A.start()
    for _ in range(400):
        if A.done and B.done:
            break
        act = (B if _ % 2 == 0 else A).on_burst(act.frames, 3.0, 0.2)
    assert B.received_data() == msg
    assert B.detected_acks_sent == 0
    assert "no_length" in reasons and "keyed" not in reasons, reasons
