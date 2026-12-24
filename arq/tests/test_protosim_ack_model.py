"""The detected-ACK pricing arm (``prd_ack_ir_2026-09-29.md``) prices what was measured.

``detected_ack_s`` must reproduce the chain-measured lengths exactly at the measured points (a
drift here would silently re-price every session in the arm), stay monotone between them, and
refuse to extrapolate past the measured range in either direction.
"""
import math

import pytest

from arq.protosim import (ACK_MODELS, DETECTED_ACK_BRACKET_S, DETECTED_ACK_CHIP_RATE,
                          DETECTED_ACK_POINTS, Scenario, detected_ack_s)


@pytest.mark.parametrize("snr,chips", DETECTED_ACK_POINTS)
def test_reproduces_each_measured_point(snr, chips):
    assert detected_ack_s(snr) == pytest.approx(chips / DETECTED_ACK_CHIP_RATE
                                                + DETECTED_ACK_BRACKET_S, rel=1e-12)


def test_longer_as_the_floor_deepens():
    xs = [x / 2 for x in range(-44, 30)]
    ys = [detected_ack_s(x) for x in xs]
    assert all(b >= a for a, b in zip(ys[::-1], ys[::-1][1:]))


def test_clamped_outside_the_measured_range():
    hi, lo = DETECTED_ACK_POINTS[0], DETECTED_ACK_POINTS[-1]
    assert detected_ack_s(+20.0) == detected_ack_s(hi[0])
    assert detected_ack_s(-30.0) == detected_ack_s(lo[0])


def test_log_linear_between_points():
    # halfway in SNR between 0 dB (256) and -10 dB (4096) is the geometric mean, 1024 chips
    assert detected_ack_s(-5.0) == pytest.approx(1024 / DETECTED_ACK_CHIP_RATE
                                                 + DETECTED_ACK_BRACKET_S, rel=1e-9)
    assert math.isclose(math.sqrt(256 * 4096), 1024)


def test_scenario_refuses_an_unknown_model():
    assert Scenario.static("x", 0.0).ack_model == "protocol"     # the station's ACK (T-rd, 2026-10-17)
    assert "detected" in ACK_MODELS
    with pytest.raises(ValueError):
        Scenario.static("x", 0.0, ack_model="psychic")


def test_stations_key_the_detected_ack_only_where_it_can_be_heard():
    """The station's ACK is the default (T-rd), but only on a ladder that captures at the ACK's
    48 kHz key rate: a robust-only ladder captures at 4 kHz, where 0 of 36 keyed ACKs were heard
    at -10 dB@4k (2026-10-17), and falls back to the coded frame."""
    from arq.turn import CAP_DETECTED_ACK
    from arq.wallclock_sim import build_stations
    full_a, _ = build_stations(b"x")
    deep_a, _ = build_stations(b"x", rungs=[6], robust_control=True, max_burst=1)
    assert full_a.link.capture_fs == 48000.0 and full_a.sess._caps & CAP_DETECTED_ACK
    assert deep_a.link.capture_fs == 4000.0 and not deep_a.sess._caps & CAP_DETECTED_ACK
