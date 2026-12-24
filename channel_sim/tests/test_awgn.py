"""Tests for the 'dB @ 4 kHz'-calibrated AWGN injection.

The key property (docs/design.md §7 Phase 0.3): the realised SNR measured over
the 4 kHz reference band matches the requested figure, and — because the noise
is white — that figure is *independent of the simulation sample rate* fs. This
is what makes a later comparison against SCS's PACTOR-4 numbers fair.
"""

from __future__ import annotations

import numpy as np
import pytest

from channel_sim.awgn import (
    PACTOR4_REF_BW,
    add_awgn,
    add_snr4k_noise,
    measure_band_snr,
    measure_snr4k_real_from_powers,
    noise_power_for_snr,
    snr4k_noise_var,
    tx_power,
)
from channel_sim.profiles import awgn4k_sigma2, measure_snr4k_real


@pytest.mark.parametrize("snr_db", [-20.0, -10.0, 0.0, 10.0, 17.0])
def test_snr_calibration_matches_request(snr_db):
    rng = np.random.default_rng(0)
    fs = 9600.0
    n = 400_000
    sig = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    noisy = add_awgn(sig, snr_db, fs=fs, rng=rng)
    noise = noisy - sig
    measured = measure_band_snr(sig, noise, fs, PACTOR4_REF_BW)
    assert measured == pytest.approx(snr_db, abs=0.1)


def test_snr_independent_of_fs():
    # Same requested SNR@4kHz at two different sample rates must give the same
    # in-band SNR — the whole point of the bandwidth convention.
    rng = np.random.default_rng(1)
    snr_db = -6.0
    results = {}
    for fs in (8000.0, 16000.0, 48000.0):
        n = 400_000
        sig = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
        noisy = add_awgn(sig, snr_db, fs=fs, rng=rng)
        results[fs] = measure_band_snr(sig, noisy - sig, fs, PACTOR4_REF_BW)
    for fs, measured in results.items():
        assert measured == pytest.approx(snr_db, abs=0.1)


def test_noise_power_scales_with_fs():
    # For fixed SNR@4kHz and signal power, total injected noise power grows
    # linearly with fs (same PSD spread over a wider band).
    s = 1.0
    p1 = noise_power_for_snr(s, 0.0, fs=8000.0, ref_bandwidth=4000.0)
    p2 = noise_power_for_snr(s, 0.0, fs=16000.0, ref_bandwidth=4000.0)
    assert p2 == pytest.approx(2 * p1)
    # In-band (4 kHz) noise power is S / snr_lin regardless of fs.
    assert p1 * (4000.0 / 8000.0) == pytest.approx(s / 1.0)
    assert p2 * (4000.0 / 16000.0) == pytest.approx(s / 1.0)


def test_ref_bandwidth_may_exceed_fs_because_the_label_is_a_density():
    """Replaces ``test_ref_bandwidth_cannot_exceed_fs`` (engineering review R3).

    "SNR @ 4 kHz" names a noise *density* — the density that, integrated over
    4 kHz, gives this ratio — and a density is well defined at any fs. The old
    raise made the convention unusable at the symbol-rate sweeps' fs = 2400,
    which is why sixteen of them open-coded their own noise line and drifted.
    The density identity is the assertion: the variance is exactly
    ``S/snr · fs/ref``, so at fs = 2400 / ref = 4000 it is 0.6·S/snr.
    """
    v = noise_power_for_snr(1.0, 0.0, fs=2400.0, ref_bandwidth=4000.0)
    assert v == pytest.approx(2400.0 / 4000.0)
    y = add_awgn(np.ones(64, dtype=complex), 0.0, fs=2400.0, ref_bandwidth=4000.0)
    assert y.shape == (64,) and np.isfinite(y).all()
    # Same density, read at three sample rates: the in-band figure does not move.
    for fs in (2400.0, 4000.0, 48000.0):
        var = snr4k_noise_var(1.0, -6.0, fs, band="complex")
        assert var * (4000.0 / fs) == pytest.approx(10.0 ** (6.0 / 10.0))


@pytest.mark.parametrize("snr4k_db", [-8.0, 0.0, 12.0])
@pytest.mark.parametrize("fs", [8000.0, 48000.0])
def test_snr4k_noise_var_round_trips_real_audio(snr4k_db, fs):
    """Inject at a label on real audio, recover the label by measurement.

    The two duals are ``snr4k_noise_var(..., band="real")`` (``(fs/2)/4000``)
    and ``measure_snr4k_real`` (``4000/(fs/2)``); a mismatch between them is
    exactly the R3-class defect ``run_acq_gate_field_regression`` carried. The
    0.05 dB tolerance is tighter than the 3.01 dB a wrong band would cost and
    the 7.78 dB no band at all costs at 48 kHz.
    """
    rng = np.random.default_rng(11)
    n = 400_000
    audio = rng.standard_normal(n)  # real passband, no silence
    p_tx = tx_power(audio)
    y, var = add_snr4k_noise(audio, p_tx, snr4k_db, fs, rng)
    noise = y - audio
    assert var == pytest.approx(awgn4k_sigma2(p_tx, snr4k_db, fs))
    assert measure_snr4k_real(audio, noise, fs) == pytest.approx(snr4k_db, abs=0.05)
    assert measure_snr4k_real_from_powers(
        p_tx, float(np.mean(noise ** 2)), fs
    ) == pytest.approx(snr4k_db, abs=0.05)


@pytest.mark.parametrize("snr4k_db", [-8.0, 0.0, 12.0])
@pytest.mark.parametrize("fs", [2400.0, 48000.0])
def test_snr4k_noise_var_round_trips_complex_baseband(snr4k_db, fs):
    """Same round trip on complex baseband — **including fs < ref_bw**.

    fs = 2400 is the deployed symbol rate; the pre-P1 module raised there
    (``ref_bandwidth (4000.0) cannot exceed fs (2400.0)``), so this test fails
    on the shipped code. The band is inferred from the dtype, so a caller
    cannot pick the wrong one by accident.
    """
    rng = np.random.default_rng(12)
    n = 400_000
    sig = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    p_tx = tx_power(sig)
    y, var = add_snr4k_noise(sig, p_tx, snr4k_db, fs, rng)
    noise = y - sig
    assert var == pytest.approx(noise_power_for_snr(p_tx, snr4k_db, fs))
    assert float(np.mean(np.abs(noise) ** 2)) == pytest.approx(var, rel=0.02)
    assert measure_band_snr(sig, noise, fs) == pytest.approx(snr4k_db, abs=0.05)


def test_add_snr4k_noise_references_the_transmit_power_not_the_fade():
    """The R3 fix itself: a 10 dB fade must not buy 10 dB of noise relief.

    A frame that fades 10 dB down is a frame the receiver has to survive. With
    the faded power as the reference the injected variance drops with the fade
    and the outage — the actual error mechanism on a slow path, worth 7.6 dB at
    FER 0.05 (rung 3, ``good``, 2400 sps, N = 200) — is divided out of the curve.
    """
    rng = np.random.default_rng(13)
    sig = (rng.standard_normal(8192) + 1j * rng.standard_normal(8192)) / np.sqrt(2)
    p_tx = tx_power(sig)
    faded = sig * 10.0 ** (-10.0 / 20.0)  # a flat 10 dB fade
    _, var_tx = add_snr4k_noise(faded, p_tx, 0.0, 2400.0, rng)
    _, var_faded = add_snr4k_noise(faded, tx_power(faded), 0.0, 2400.0, rng)
    assert 10.0 * np.log10(var_tx / var_faded) == pytest.approx(10.0, abs=0.01)
    # And the positional signature is what makes forgetting it a TypeError.
    with pytest.raises(TypeError):
        add_snr4k_noise(faded, 0.0, 2400.0)  # type: ignore[call-arg]


def test_tx_power_excludes_the_keying_silence():
    """A keyed frame is bracketed with silence; diluting the reference with it
    reads the SNR optimistic — 23.2% silence on the anchor burst is 1.15 dB."""
    rng = np.random.default_rng(14)
    burst = rng.standard_normal(7680)
    audio = np.concatenate([np.zeros(2323), burst])  # 23.2% silence
    assert tx_power(audio) == pytest.approx(float(np.mean(burst ** 2)), rel=1e-12)
    dilution_db = 10.0 * np.log10(tx_power(audio) / float(np.mean(audio ** 2)))
    assert dilution_db == pytest.approx(1.15, abs=0.05)
    assert tx_power(np.zeros(16)) == 0.0  # all-silent: no division by an empty mean


@pytest.mark.parametrize("fs", [2400.0, 8000.0, 48000.0])
@pytest.mark.parametrize("snr4k_db", [-20.0, -3.5, 0.0, 17.0])
@pytest.mark.parametrize("sig_power", [1e-4, 1.0, 3.7])
def test_awgn4k_sigma2_delegates_to_the_helper(sig_power, snr4k_db, fs):
    """Regression pin on the delegation: bit-identical over the grid.

    ``awgn4k_sigma2`` is what ``make_profile`` and every profile-fixture caller
    has used; the P1 consolidation may not move a single one of those numbers.
    """
    assert awgn4k_sigma2(sig_power, snr4k_db, fs) == snr4k_noise_var(
        sig_power, snr4k_db, fs, band="real"
    )


def test_the_two_bands_differ_by_exactly_3_01_db_and_band_is_required():
    """``real`` is ``fs/2``, ``complex`` is ``fs``: the choice is 3.01 dB, and
    it is a required keyword because every wrong choice here was a defaulted one."""
    a = snr4k_noise_var(1.0, 0.0, 48000.0, band="complex")
    b = snr4k_noise_var(1.0, 0.0, 48000.0, band="real")
    assert 10.0 * np.log10(a / b) == pytest.approx(3.0103, abs=1e-3)
    with pytest.raises(TypeError):
        snr4k_noise_var(1.0, 0.0, 48000.0)  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        snr4k_noise_var(1.0, 0.0, 48000.0, band="passband")  # type: ignore[arg-type]


def test_injected_noise_is_approximately_white():
    rng = np.random.default_rng(2)
    fs = 8000.0
    n = 200_000
    # Recover the noise alone by subtracting a known unit reference signal.
    sig = np.ones(n, dtype=complex)
    noise = add_awgn(sig, 0.0, fs=fs, rng=rng) - sig
    from scipy import signal as sp_signal

    _, psd = sp_signal.welch(noise, fs=fs, nperseg=4096, return_onesided=False)
    # Flatness: std/mean of the PSD across the band should be modest.
    assert np.std(psd) / np.mean(psd) < 0.15


def test_reproducible_with_rng():
    sig = np.ones(1000, dtype=complex)
    a = add_awgn(sig, 3.0, fs=8000.0, rng=np.random.default_rng(42))
    b = add_awgn(sig, 3.0, fs=8000.0, rng=np.random.default_rng(42))
    assert np.array_equal(a, b)


def test_tx_power_keeps_exact_zeros_inside_the_keyed_span():
    """BACKLOG 2m (`label_power_2m_2026-12-01.md`): rungs 3 and 10 carry an exact zero on every sixteenth sample of
    their frame; those are waveform, not keying silence. With a lead and trail of silence around such a burst the
    reference is the burst's own mean power, zeros included: 15/16 of the non-zero samples' power, -0.28 dB."""
    rng = np.random.default_rng(3)
    burst = rng.normal(0.0, 1.0, 16 * 600)
    burst[8::16] = 0.0                                         # the rung-3 comb: one exact zero in sixteen, inside the span
    audio = np.concatenate([np.zeros(4000), burst, np.zeros(2500)])
    assert tx_power(audio) == pytest.approx(float(np.mean(burst ** 2)), rel=1e-12)
    nonzero = burst[burst != 0.0]
    assert 10.0 * np.log10(tx_power(audio) / float(np.mean(nonzero ** 2))) == pytest.approx(
        10.0 * np.log10(15.0 / 16.0), abs=1e-9)
