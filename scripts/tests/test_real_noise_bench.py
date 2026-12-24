"""Tests for the real-HF-noise bench.

The claim this harness makes is a *paired* one — the same frames through
captured noise and through AWGN — so the tests that matter are the ones that
keep the pairing honest: the control must be band-matched, the level must follow
the repo's published SNR@4k convention, and the noise statistics must be
measured with the complex definition rather than the real one.

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest scripts/tests/test_real_noise_bench.py -o addopts=
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.run_real_noise_bench import (
    AUDIO_FS,
    REF_BW_HZ,
    SIGNAL_BW_HZ,
    _complex_kurtosis,
    _flatness,
    gaussian_twin,
    noise_power_for_snr4k,
    to_audio,
)


def test_complex_kurtosis_of_gaussian_noise_is_two():
    """The reference value the impulsiveness claim is read against.

    `scipy.stats.kurtosis` is the real-valued definition and would answer a
    different question about a complex array, so the metric is defined here and
    pinned against its closed form: E[|z|^4]/E[|z|^2]^2 = 2 exactly for a
    circular complex Gaussian.
    """
    rng = np.random.default_rng(0)
    z = rng.standard_normal(200000) + 1j * rng.standard_normal(200000)
    assert _complex_kurtosis(z) == pytest.approx(2.0, rel=0.02)


def test_complex_kurtosis_rises_with_impulsiveness():
    """A metric that did not move with impulses would prove nothing about real noise."""
    rng = np.random.default_rng(1)
    z = rng.standard_normal(100000) + 1j * rng.standard_normal(100000)
    spikes = z.copy()
    hit = rng.choice(spikes.size, 200, replace=False)
    spikes[hit] *= 30.0
    assert _complex_kurtosis(spikes) > 3.0 * _complex_kurtosis(z)


def test_flatness_is_measured_inside_the_occupied_band_only():
    """Over the whole FFT a band-limited sample scores 0 whatever its statistics.

    That zero is a property of the band-limiting filter, not of the noise, and
    reporting it would be a measurement of nothing — the first run of this
    harness printed exactly that (`spectral flatness 0.000`).
    """
    rng = np.random.default_rng(2)
    z = gaussian_twin(1 << 15, rng)
    assert _flatness(z) > 0.3                       # white inside its own band
    full = np.abs(np.fft.fft(z)) ** 2
    assert float(np.exp(np.mean(np.log(full + 1e-300))) / np.mean(full)) < 1e-6


def test_the_awgn_control_is_band_matched_to_the_real_sample():
    """An unmatched control would confound statistics with bandwidth.

    The bandwidth effect is much larger than the statistics effect this bench
    exists to measure, so a full-band white control would swamp the result.
    """
    rng = np.random.default_rng(3)
    z = gaussian_twin(1 << 16, rng)
    P = np.abs(np.fft.fft(z)) ** 2
    f = np.fft.fftfreq(z.size, 1.0 / AUDIO_FS)
    inband = P[np.abs(f) <= SIGNAL_BW_HZ / 2.0].sum()
    assert inband / P.sum() > 0.999
    assert np.mean(np.abs(z) ** 2) == pytest.approx(1.0, rel=1e-6)


def test_noise_power_follows_the_repo_snr4k_convention():
    """SNR@4k is referenced to 4 kHz, so a narrower sample carries less power.

    A band-limited sample of total power Pn in B Hz has N0 = Pn/B, so hitting a
    given SNR@4k needs Pn = P_sig * (B/4000) / 10**(snr/10). Getting this wrong
    is how a harness quietly reports its own private axis as the published one.
    """
    for snr in (-5.0, 0.0, 6.0, 18.0):
        pn = noise_power_for_snr4k(1.0, snr, SIGNAL_BW_HZ)
        n0 = pn / SIGNAL_BW_HZ
        assert 10 * np.log10(1.0 / (n0 * REF_BW_HZ)) == pytest.approx(snr, abs=1e-9)
    # Narrower band, same SNR@4k -> proportionally less total noise power.
    assert (noise_power_for_snr4k(1.0, 0.0, 2000.0)
            == pytest.approx(noise_power_for_snr4k(1.0, 0.0, 4000.0) / 2.0))


def test_to_audio_puts_the_noise_where_the_signal_is():
    """Noise outside the receiver's band is not a test of anything."""
    from scripts.run_real_noise_bench import CARRIER_HZ

    rng = np.random.default_rng(4)
    a = to_audio(gaussian_twin(1 << 16, rng))
    P = np.abs(np.fft.rfft(a)) ** 2
    f = np.fft.rfftfreq(a.size, 1.0 / AUDIO_FS)
    peak = f[int(np.argmax(P))]
    assert abs(peak - CARRIER_HZ) < SIGNAL_BW_HZ / 2.0
    assert P[f > CARRIER_HZ + SIGNAL_BW_HZ].sum() / P.sum() < 1e-3


def test_the_decoder_is_called_with_a_signature_it_actually_has():
    """Regression: a bare `except Exception` scored a TypeError as FER 1.000.

    `RungLink.receive_burst` takes no `noise_var`, and the first version of this
    harness passed one. Because the call sat inside `except Exception`, every
    trial in **both** arms failed identically and the run printed a clean
    `+0.000` difference that looked like a null result. `receive_burst` never
    raises on a bad reception by contract, so nothing here may swallow.
    """
    import ast
    import inspect
    import textwrap

    from arq.phy import RungLink

    sig = inspect.signature(RungLink.receive_burst)
    assert "noise_var" not in sig.parameters

    # Parsed, not grepped: the source carries a comment explaining this very
    # defect, and a text search matches its own explanation.
    src = textwrap.dedent(
        inspect.getsource(sys.modules["scripts.run_real_noise_bench"].run_point))
    handlers = [n for n in ast.walk(ast.parse(src))
                if isinstance(n, ast.ExceptHandler)]
    assert handlers == [], (
        "run_point must not catch around the decode: receive_burst never raises "
        "on a bad reception, so an exception there is a wiring error and must "
        "surface")
