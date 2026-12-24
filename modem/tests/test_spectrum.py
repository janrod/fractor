"""Tests for measured occupied bandwidth and PAPR.

Validated against closed-form root-raised-cosine properties rather than against previously
recorded output, so the measurement cannot drift into agreeing with itself. The occupied
bandwidth is what every spectral-efficiency claim in this project rests on
(`docs/archive/project_tracker.md`), which makes a plausible-but-wrong value here expensive.
"""

from __future__ import annotations

import numpy as np
import pytest

from modem.passband import PassbandModem
from modem.spectrum import occupied_bandwidth, papr_db

SYMBOL_RATE = 2400.0


def _audio(beta: float, span: int = 16, n: int = 40000, seed: int = 7) -> tuple[np.ndarray, float]:
    """A real 16-QAM passband frame at one roll-off — what the link actually transmits."""
    rng = np.random.default_rng(seed)
    syms = rng.choice([-3, -1, 1, 3], n) + 1j * rng.choice([-3, -1, 1, 3], n)
    syms = syms / np.sqrt(np.mean(np.abs(syms) ** 2))
    pm = PassbandModem(symbol_rate=SYMBOL_RATE, rolloff=beta, span=span)
    return pm.to_audio(syms), pm.audio_fs


@pytest.mark.parametrize("beta", [0.35, 0.25, 0.15])
def test_minus_3db_bandwidth_is_the_symbol_rate_for_every_rolloff(beta):
    """The closed-form anchor: an RRC is 1/sqrt(2) at Nyquist, so −3 dB width = symbol rate.

    This holds for *every* roll-off by construction — beta changes how the filter decays
    outside the Nyquist frequency, not its value at it. A measurement that made the −3 dB
    width move with beta would be measuring something other than what it claims to.
    """
    audio, fs = _audio(beta)
    bw = occupied_bandwidth(audio, fs)
    assert bw["bw3_hz"] == pytest.approx(SYMBOL_RATE, rel=0.05)


@pytest.mark.parametrize("beta", [0.35, 0.25, 0.15])
def test_occupied_bandwidth_sits_just_inside_the_untruncated_formula(beta):
    """Measured −26 dB width tracks symbol_rate*(1+beta), and comes in slightly under it.

    Under, not over: the transmitted filter is truncated to a finite span, and the −26 dB
    threshold is crossed a little before the theoretical band edge. A measurement wider than
    the formula would mean the truncation is splattering energy outside the nominal band,
    which is the failure this check exists to catch.
    """
    audio, fs = _audio(beta)
    bw = occupied_bandwidth(audio, fs)
    nominal = SYMBOL_RATE * (1 + beta)
    assert 0.90 * nominal <= bw["bw26_hz"] <= nominal


def test_tighter_rolloff_is_monotonically_narrower():
    """The whole premise of lever 4: less roll-off occupies less channel."""
    widths = [occupied_bandwidth(*_audio(b))["bw26_hz"] for b in (0.35, 0.25, 0.15)]
    assert widths == sorted(widths, reverse=True)


def test_bandwidth_conventions_are_ordered():
    """−3 dB < 99% power < −26 dB. They measure the same signal at widening thresholds."""
    bw = occupied_bandwidth(*_audio(0.35))
    assert bw["bw3_hz"] < bw["bw99_hz"] < bw["bw26_hz"]


def test_papr_of_a_sine_is_3db():
    """Closed form: a sinusoid's peak power is exactly twice its mean."""
    t = np.arange(48000) / 48000.0
    assert papr_db(np.sin(2 * np.pi * 1000 * t)) == pytest.approx(3.0103, abs=0.01)


def test_papr_of_a_constant_is_0db():
    """Closed form: no peak above the average at all."""
    assert papr_db(np.full(1000, 0.7)) == pytest.approx(0.0, abs=1e-9)


def test_tighter_rolloff_costs_papr():
    """The trade lever 4 has to be honest about — a narrower filter rings harder.

    PAPR is paid as transmitter backoff, in the same dB the narrower filter wins in spectral
    efficiency, so the spectral gain is not free and must not be quoted as if it were.
    """
    assert papr_db(_audio(0.15)[0]) > papr_db(_audio(0.35)[0])
