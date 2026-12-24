"""The medium's key-down drift (`stacksim.drift`): a known tone comes out where the ramp puts it, image-free."""
from __future__ import annotations

import numpy as np
import pytest

from stacksim.drift import KeydownDrift

FS = 48000.0


def _tone(f, secs):
    return np.sin(2 * np.pi * f * np.arange(int(secs * FS)) / FS)


def _blocks(d, x, n=480):
    return np.concatenate([d.process(x[i:i + n]) for i in range(0, x.size, n)])


def _peak_hz(y):
    w = np.hanning(y.size)
    f = np.fft.rfftfreq(y.size, 1 / FS)
    return float(f[np.argmax(np.abs(np.fft.rfft(y * w)))])


def test_a_fixed_offset_moves_a_tone_and_leaves_no_image():
    d = KeydownDrift(FS, rate_hz_s=0.0, cfo_hz=20.0)
    d.key_on()
    y = _blocks(d, _tone(1500.0, 4.0))[d.delay + 4800:]
    assert _peak_hz(y) == pytest.approx(1520.0, abs=0.5)
    spec = np.abs(np.fft.rfft(y * np.hanning(y.size)))
    f = np.fft.rfftfreq(y.size, 1 / FS)
    image = spec[np.argmin(np.abs(f - 1480.0))]
    assert image < 1e-2 * spec.max()


def test_the_ramp_moves_the_frequency_at_its_rate():
    """Instantaneous frequency from the analytic output's phase: slope ~ the rate, start ~ the offset."""
    from scipy.signal import hilbert
    d = KeydownDrift(FS, rate_hz_s=0.5, cfo_hz=5.0)
    d.key_on()
    secs = 6.0
    y = _blocks(d, _tone(1500.0, secs))
    ph = np.unwrap(np.angle(hilbert(y)))
    inst = np.diff(ph) * FS / (2 * np.pi) - 1500.0
    t = np.arange(inst.size) / FS
    keep = (t > 0.5) & (t < secs - 0.5)
    k = np.polyfit(t[keep], inst[keep], 1)
    assert k[0] == pytest.approx(0.5, abs=0.02)
    assert k[1] == pytest.approx(5.0, abs=0.2)


def test_zero_drift_is_the_input_delayed():
    d = KeydownDrift(FS, rate_hz_s=0.0, cfo_hz=0.0)
    d.key_on()
    x = _tone(1200.0, 1.0)
    y = _blocks(d, x)
    a, b = y[d.delay + 2000: -2000], x[2000: x.size - d.delay - 2000]
    assert np.max(np.abs(a - b)) < 1e-2


def test_key_on_restarts_the_ramp():
    d = KeydownDrift(FS, rate_hz_s=1.0, cfo_hz=0.0)
    d.key_on()
    _blocks(d, _tone(1500.0, 3.0))
    d.key_off()
    d.key_on()
    y = _blocks(d, _tone(1500.0, 0.5))[d.delay:]
    assert _peak_hz(y) == pytest.approx(1500.0, abs=2.5)     # back at the offset, not 3 Hz up
