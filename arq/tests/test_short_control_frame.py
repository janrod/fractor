"""A7 (a): short control during a fade -- routing, the round trip, and the false-accept bound.

Owner gate 2026-09-26, `docs/reference/prd_short_payload_frame.md` step 3 (a). While C1 S2 has
armed a fade fallback, lean control rides rung 7's geometry at the 96-bit lean block with an
L48 preamble (4.16 s), and an armed receiver tries that candidate first on every window.
"""
from __future__ import annotations

import numpy as np
import pytest

from arq import protosim as ps
from arq.frame import Frame, FrameType
from arq.link import (_SHORT_CONTROL_BITS, _SHORT_CONTROL_PREAMBLE, _SHORT_CONTROL_RUNG,
                      AdaptiveLink, robust_ctl_preamble)
from arq.phy import RungLink
from channel_sim.awgn import add_snr4k_noise


def _armed(link: AdaptiveLink, silent: int = 3) -> AdaptiveLink:
    """Put ``link`` into a run of silence long enough for S2 to arm its first fallback."""
    link._consecutive_silent = int(silent)
    return link


def test_short_geometry_is_what_step_1_measured():
    """96 bits, L48, rung 7: 4.16 s against the data frame's 25.56 s (chain-tested geometry)."""
    link = AdaptiveLink()._robust_ctl_link(_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS)
    assert link.k == 96
    assert link.ota.cfg.preamble_len == _SHORT_CONTROL_PREAMBLE == 48
    assert link.ota.total_airtime_s == pytest.approx(4.159, abs=0.01)
    assert RungLink(7).ota.total_airtime_s == pytest.approx(25.563, abs=0.01)


def test_protosim_charges_the_airtime_the_radio_keys():
    """Model and implementation assert against each other (the `CostModel` lesson).

    protosim builds its own control links; if it did not read the same preamble rule it would
    charge the short frame at L192, 9.59 s, and every airtime figure behind the gate would be
    2.3x pessimistic without anything going red.
    """
    real = AdaptiveLink()._robust_ctl_link(_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS)
    model = ps._real_link(_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS)
    assert model.ota.cfg.preamble_len == real.ota.cfg.preamble_len
    assert model.ota.total_airtime_s == pytest.approx(real.ota.total_airtime_s, rel=1e-9)
    # Every routing that predates the short frame keeps its rung's own preamble.
    for rung, bits in [(18, 232), (18, 96), (17, 96)]:
        assert robust_ctl_preamble(rung, bits) is None


def test_s2_disabled_means_no_short_control():
    link = _armed(AdaptiveLink(), silent=50)
    link._ctl.fade_fallback_after_silent_windows = 0
    ack = Frame(type=FrameType.ACK, session_id=3, end_of_turn=True)
    assert not link._short_control_for([ack])
    assert not link._short_control_rx
    _audio, rung = link.transmit([ack])
    assert rung == link.anchor


def test_healthy_session_control_is_untouched():
    """No silence, no fallback: control stays on the anchor (M7), exactly as shipped."""
    link = AdaptiveLink()
    ack = Frame(type=FrameType.ACK, session_id=3, end_of_turn=True)
    assert link.fade_fallback_rung is None
    _audio, rung = link.transmit([ack])
    assert rung == link.anchor


def test_armed_lean_control_rides_the_short_frame():
    link = _armed(AdaptiveLink())
    assert link.fade_fallback_rung in (7, 8, 9)
    ack = Frame(type=FrameType.ACK, session_id=3, end_of_turn=True)
    audio, rung = link.transmit([ack])
    assert rung == _SHORT_CONTROL_RUNG
    assert audio.size / link._robust_ctl_link(7, 96).fs == pytest.approx(4.159, abs=0.01)


def test_connect_never_rides_the_short_frame():
    """S2 can arm during CONNECT retries; a CONNECT must not be pushed onto a robust route that a
    session without negotiated robust control never agreed to."""
    link = _armed(AdaptiveLink())
    for t in (FrameType.CONNECT, FrameType.CONNECT_ACK):
        f = Frame(type=t, session_id=3, payload=b"\x00" * 6, end_of_turn=True)
        assert not link._short_control_for([f])
        _audio, rung = link.transmit([f])
        assert rung == link.anchor


@pytest.mark.parametrize("snr4k_db,seed", [(20.0, 1), (-8.0, 2), (-8.0, 3)])
def test_armed_receiver_hears_short_control_without_expecting_it(snr4k_db, seed):
    """The half step 2 found missing: during a fade neither end has ``expect_control``.

    -8 dB is 3 dB above rung 7's floor, where the chain test decoded 24/24 at L48; this is a
    wiring test, not a floor measurement.
    """
    tx, rx = _armed(AdaptiveLink()), _armed(AdaptiveLink())
    ack = Frame(type=FrameType.ACK, session_id=9, ack_seq=5, end_of_turn=True)
    audio, rung = tx.transmit([ack])
    fs = tx._robust_ctl_link(rung, _SHORT_CONTROL_BITS).fs
    pad = np.zeros(int(1.0 * fs))
    x = np.concatenate([pad, audio, pad])
    rng = np.random.default_rng(seed)
    p = float(np.mean(audio ** 2))
    y, _var = add_snr4k_noise(x, p, snr4k_db, fs, rng=rng)
    heard, _snr, used = rx.receive(y, 1, expect_control=False)
    got = [h for h in heard if h is not None]
    assert got and got[0].type is FrameType.ACK and got[0].ack_seq == 5
    assert used == _SHORT_CONTROL_RUNG


def test_unarmed_receiver_does_not_scan_for_it():
    """The extra candidate costs a CRC-16 trial per window; with the last-resort pass OFF it runs
    only when armed."""
    rx = AdaptiveLink()
    rx.short_control_last = False
    assert not rx._short_control_rx
    calls = []
    rx._receive_short_control = lambda *a, **k: calls.append(1)
    fs = rx.link(rx.anchor).fs
    rx.receive(np.zeros(int(0.5 * fs)), 1)
    assert calls == []


def test_by_default_an_unarmed_receiver_tries_it_once_last():
    """Owner gate 2026-09-30: `short_control_last` is on by default, so an unarmed receiver tries the
    short frame once per window, after every coded pass failed. That is one CRC-16 trial (~1.5e-5
    false-accept per window, then the session id drops 255 in 256) on windows that decoded nothing."""
    rx = AdaptiveLink()
    assert rx.short_control_last and not rx._short_control_rx
    calls = []
    rx._receive_short_control = lambda *a, **k: calls.append(1)
    fs = rx.link(rx.anchor).fs
    rx.receive(np.zeros(int(0.5 * fs)), 1)
    assert calls == [1]


def test_armed_short_scan_does_not_false_trigger_on_noise():
    """200 noise-only windows through the armed short candidate: zero frames.

    What this bounds, not proves -- the same shape as
    `test_robust_scan_does_not_false_trigger_on_noise`. The analytic ceiling is one CRC-16 trial
    per window, ~1.5e-5, and a random CRC-valid frame then carries a random 8-bit session id
    that `TurnSession.on_burst` drops 255 times in 256. 200 windows resolve only a systematic
    false trigger; the 1e4-window run F-a4 asks for is `scripts/run_short_control_false_accept.py`.
    """
    rx = _armed(AdaptiveLink())
    assert rx._short_control_rx
    fs = rx._robust_ctl_link(_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS).fs
    rng = np.random.default_rng(20260926)
    n = int(6.0 * fs)
    false_frames = 0
    for _ in range(200):
        got = rx._receive_short_control(rng.standard_normal(n) * 0.01)
        false_frames += got is not None
    assert false_frames == 0, f"{false_frames}/200 noise windows produced a short control frame"


def test_short_control_survives_the_silent_ends_walk_past_the_family():
    """F-a1's finding, pinned. The silent end walks its own fallback 20 -> 21 -> 19 -> 26 -> 17 -> ...
    while the data it answers stays on rung 7; its control must not drop back to the anchor
    when the walk leaves rung 7's block family (12/16 + two liveness violations when it did)."""
    # 15 silent windows, not 12, since rung 14 (2026-10-14, k = 972) joined the walk's 972 side:
    # the single-crossing walk is 20 -> 21 -> 19 -> 26 -> 17 -> 18, so the fourth step no longer
    # leaves rung 7's block family and the fifth (rung 5, k = 96) does.
    link = _armed(AdaptiveLink(), silent=15)
    assert link.fade_fallback_rung in (5, 6)
    ack = Frame(type=FrameType.ACK, session_id=3, end_of_turn=True)
    _audio, rung = link.transmit([ack])
    assert rung == _SHORT_CONTROL_RUNG


def test_a_robust_session_keeps_its_own_control_route():
    """The hijack arm C had: in a robust-established session control rides rungs 5/6, audible
    at -15 dB where rung 7 is not; the short frame must not override it (16/16 -> 0/16)."""
    link = _armed(AdaptiveLink(robust_control=True))
    if not link.robust_control_available:
        pytest.skip("ladder carries no rung 6")
    link.engage_robust_establishment()
    assert link.fade_fallback_rung is not None
    assert not link._short_control_tx
    ack = Frame(type=FrameType.ACK, session_id=3, end_of_turn=True)
    _audio, rung = link.transmit([ack])
    assert rung in (5, 6)
