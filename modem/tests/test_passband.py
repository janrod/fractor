"""Tests for the passband real-audio chain (the WAV the radio transmits)."""

from __future__ import annotations

import numpy as np
import pytest
from scipy.special import erfc

from modem.passband import PassbandModem


def test_integer_oversampling_required():
    with pytest.raises(ValueError):
        PassbandModem(symbol_rate=2400, audio_fs=44100)  # 44100/2400 not integer


def test_noiseless_roundtrip_exact():
    pm = PassbandModem(symbol_rate=2400, audio_fs=48000, carrier_hz=1500)
    assert pm.sps == 20
    rng = np.random.default_rng(0)
    bits = rng.integers(0, 2, 4000)
    syms = (1 - 2 * bits).astype(complex)
    rec = pm.from_audio(pm.to_audio(syms), syms.size)
    assert np.array_equal((rec.real < 0).astype(int), bits)


def test_real_audio_is_real_and_in_band():
    pm = PassbandModem()
    rng = np.random.default_rng(1)
    audio = pm.to_audio((1 - 2 * rng.integers(0, 2, 2000)).astype(complex))
    assert np.isrealobj(audio)
    lo, hi = pm.occupied_band_hz()
    assert lo < pm.carrier_hz < hi  # carrier is inside the occupied band


@pytest.mark.parametrize("snr4k_db", [2.0, 6.0])
def test_measured_snr4k_matches_bpsk_theory(snr4k_db):
    # Real AWGN at a target SNR@4kHz on the audio -> BER matches BPSK theory at
    # Eb/N0 = SNR@4k + 10log10(4000/Rs). This is the point of the passband chain:
    # SNR@4kHz becomes a *measured* quantity on real audio.
    pm = PassbandModem(symbol_rate=2400, audio_fs=48000)
    rng = np.random.default_rng(1234)
    nb = 200_000
    bits = rng.integers(0, 2, nb)
    audio = pm.to_audio((1 - 2 * bits).astype(complex))
    s = np.mean(audio**2)
    # noise-in-4kHz = S/snr; total real-noise var = that * (fs/2)/4000.
    sigma2 = (s / 10 ** (snr4k_db / 10)) * (pm.audio_fs / 2.0) / 4000.0
    noisy = audio + np.sqrt(sigma2) * rng.standard_normal(audio.size)
    rec = pm.from_audio(noisy, nb)
    ber = np.mean((rec.real < 0).astype(int) != bits)
    ebn0 = snr4k_db + 10 * np.log10(4000.0 / 2400.0)
    theory = 0.5 * erfc(np.sqrt(10 ** (ebn0 / 10)))
    assert ber == pytest.approx(theory, rel=0.2, abs=2e-4)


def test_the_cached_down_mixer_is_bit_identical_to_computing_each_span():
    """`down_mixer` slices one cached phasor (2026-11-06); every span equals the expression it replaced."""
    import modem.passband as pb
    pm = PassbandModem()
    rng = np.random.default_rng(4)
    spans = [(0, 1000), (0, 300_000), (12_345, 250_000), (0, 10), (999_000, pb._MIXER_CACHE_MAX + 50)]
    spans += [tuple(sorted(rng.integers(0, 600_000, 2))) for _ in range(20)]
    for lo, hi in spans:
        t = np.arange(lo, hi)
        fresh = 2.0 * np.exp(-2j * np.pi * pm.carrier_hz * t / pm.audio_fs)
        assert np.array_equal(pm.down_mixer(lo, hi).view(np.float64), fresh.view(np.float64))
    pm.carrier_hz += 100.0                    # a changed carrier invalidates the cache
    t = np.arange(0, 5000)
    assert np.array_equal(pm.down_mixer(0, 5000), 2.0 * np.exp(-2j * np.pi * pm.carrier_hz * t / pm.audio_fs))


@pytest.mark.parametrize("f_hz", [37.3, -112.9, 0.31, 0.0, 1500.0])
def test_the_phase_ramp_equals_the_direct_exponential(f_hz):
    """`phase_ramp` (2026-11-06) is exp(−j2π·f·t/fs) by blocks; it agrees with the direct form to the phase rounding
    the direct form carries in ω·t (≈ ulp(ω·t)), at absolute offsets and at block edges."""
    from modem.passband import _RAMP_BLOCK, phase_ramp
    fs = 48000.0
    for lo, hi in ((0, 1), (0, _RAMP_BLOCK), (5, _RAMP_BLOCK + 5), (123_456, 140_000), (0, 250_000), (7, 7)):
        t = np.arange(lo, hi)
        ref = np.exp(-1j * 2 * np.pi * f_hz * t / fs)
        got = phase_ramp(f_hz, fs, lo, hi)
        assert got.shape == ref.shape
        if t.size:
            bound = 8 * np.spacing(abs(2 * np.pi * f_hz * float(hi) / fs)) + 1e-15
            assert np.max(np.abs(got - ref)) <= bound
