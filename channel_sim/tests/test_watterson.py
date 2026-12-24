"""Numerical tests for the Watterson channel core.

These check *statistics against closed form*, per the repo convention that
Phase 0/1 tests compare to known expectations rather than "does it run":
Rayleigh envelope, zero-mean complex-Gaussian marginals, unit average power,
the Gaussian Doppler-spectrum width (which pins down the 2σ convention), and
exact fractional-delay behaviour.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy import signal as sp_signal

from channel_sim.watterson import (
    ChannelProfile,
    WattersonChannel,
    WattersonTap,
    fractional_delay,
    gaussian_doppler_process,
)


# --------------------------------------------------------------------------- #
# Fractional delay
# --------------------------------------------------------------------------- #
def test_fractional_delay_integer_is_exact_shift():
    rng = np.random.default_rng(0)
    x = rng.standard_normal(100) + 1j * rng.standard_normal(100)
    y = fractional_delay(x, 5)
    assert np.allclose(y[5:], x[:-5], atol=1e-9)
    assert np.allclose(y[:5], 0.0, atol=1e-9)


def test_fractional_delay_zero_is_identity():
    rng = np.random.default_rng(1)
    x = rng.standard_normal(64) + 1j * rng.standard_normal(64)
    assert np.allclose(fractional_delay(x, 0.0), x, atol=1e-9)


def test_fractional_delay_phase_shift_on_sinusoid():
    # A complex exponential delayed by d samples picks up phase -2π f d / fs
    # (evaluated away from the edge transient), with magnitude preserved.
    fs = 8000.0
    f0 = 1000.0
    n = 4096
    t = np.arange(n)
    x = np.exp(1j * 2 * np.pi * f0 * t / fs)
    d = 3.4
    y = fractional_delay(x, d)

    mid = slice(200, n - 200)
    expected_phase = -2 * np.pi * f0 * d / fs
    ratio = y[mid] / x[mid]
    assert np.allclose(np.angle(ratio), expected_phase, atol=1e-2)
    assert np.allclose(np.abs(y[mid]), 1.0, atol=1e-2)


def test_fractional_delay_rejects_negative():
    with pytest.raises(ValueError):
        fractional_delay(np.ones(8), -1.0)


# --------------------------------------------------------------------------- #
# Gaussian-Doppler tap process
# --------------------------------------------------------------------------- #
def test_doppler_process_unit_average_power():
    rng = np.random.default_rng(2)
    g = gaussian_doppler_process(200_000, fs=8000.0, doppler_spread_hz=20.0, rng=rng)
    assert np.mean(np.abs(g) ** 2) == pytest.approx(1.0, abs=0.03)


def test_doppler_process_zero_mean_complex_gaussian_marginals():
    # Estimator error scales with 1/sqrt(independent fades) where
    # #fades ~ duration * doppler = (n/fs) * doppler. Here 125 s * 50 Hz ~ 6250
    # fades, so the sample mean has std ~ 0.7/sqrt(6250) ~ 0.009; tolerances
    # below are set a few sigma above that.
    rng = np.random.default_rng(3)
    g = gaussian_doppler_process(1_000_000, fs=8000.0, doppler_spread_hz=50.0, rng=rng)
    # Circular complex Gaussian, E[|g|^2]=1 => real,imag ~ N(0, 1/2).
    assert np.mean(g.real) == pytest.approx(0.0, abs=0.03)
    assert np.mean(g.imag) == pytest.approx(0.0, abs=0.03)
    assert np.var(g.real) == pytest.approx(0.5, abs=0.03)
    assert np.var(g.imag) == pytest.approx(0.5, abs=0.03)
    # Real/imag uncorrelated (proper complex => uniform phase).
    corr = np.mean(g.real * g.imag)
    assert corr == pytest.approx(0.0, abs=0.02)


def test_doppler_process_rayleigh_envelope_moments():
    # Envelope R=|g| of a unit-power complex Gaussian is Rayleigh(sigma=1/sqrt2):
    #   E[R]=sqrt(pi)/2 ~ 0.8862, E[R^2]=1, E[R^4]=2.
    rng = np.random.default_rng(4)
    g = gaussian_doppler_process(400_000, fs=8000.0, doppler_spread_hz=40.0, rng=rng)
    r = np.abs(g)
    assert np.mean(r) == pytest.approx(np.sqrt(np.pi) / 2, abs=0.02)
    assert np.mean(r**2) == pytest.approx(1.0, abs=0.03)
    assert np.mean(r**4) == pytest.approx(2.0, abs=0.1)


def test_doppler_spectrum_width_matches_2sigma_convention():
    # RMS bandwidth of a zero-centred Gaussian PSD equals its sigma. With the
    # 2σ convention, sigma_f = doppler_spread/2, so the measured RMS bandwidth
    # should be ~ doppler_spread/2. This is the test that pins the convention.
    rng = np.random.default_rng(5)
    fs = 8000.0
    doppler = 60.0
    g = gaussian_doppler_process(400_000, fs=fs, doppler_spread_hz=doppler, rng=rng)

    freqs, psd = sp_signal.welch(
        g, fs=fs, nperseg=16384, return_onesided=False, detrend=False
    )
    order = np.argsort(freqs)
    freqs, psd = freqs[order], psd[order]
    # Restrict to the Doppler neighbourhood to avoid noise-floor bias.
    band = np.abs(freqs) < 5 * (doppler / 2)
    f, p = freqs[band], psd[band]
    rms_bw = np.sqrt(np.sum(f**2 * p) / np.sum(p))
    assert rms_bw == pytest.approx(doppler / 2, rel=0.15)


def test_doppler_shift_moves_spectrum_centre():
    rng = np.random.default_rng(6)
    fs = 8000.0
    shift = 100.0
    g = gaussian_doppler_process(
        400_000, fs=fs, doppler_spread_hz=30.0, doppler_shift_hz=shift, rng=rng
    )
    freqs, psd = sp_signal.welch(
        g, fs=fs, nperseg=16384, return_onesided=False, detrend=False
    )
    centroid = np.sum(freqs * psd) / np.sum(psd)
    assert centroid == pytest.approx(shift, abs=10.0)


def test_static_tap_is_constant():
    rng = np.random.default_rng(7)
    g = gaussian_doppler_process(1000, fs=8000.0, doppler_spread_hz=0.0, rng=rng)
    assert np.allclose(g, g[0])
    assert g[0] != 0


# ``test_under_resolved_doppler_warns`` retired here (P1 E4): the generator now
# synthesises on a low-rate grid spanning >= 8 coherence times, so >= 8 bins inside
# the 2σ width is an invariant, not a condition a caller can violate. What used to
# be a warning the caller was expected to act on (and which every sweep script
# suppressed wholesale) is an internal assert in ``_ifft_doppler``. The statistics
# the warning was standing in for are asserted directly below.


# --------------------------------------------------------------------------- #
# Fade DYNAMICS against closed form (engineering review 2026-09-05 R11).
#
# The pre-P1 generator synthesised at ``fs`` over one frame, so its frequency
# resolution was fs/n_samples and the Doppler spectrum fell inside a fraction of
# one bin: at fd = 0.1 Hz over 1.725 s that is 0.17 bins, i.e. a static Rayleigh
# draw per frame. Unit power, Rayleigh marginals and the rms bandwidth (the
# checks above) all PASSED on that process — they are marginal statistics and say
# nothing about the fade *rate*. These are the tests that do.
# --------------------------------------------------------------------------- #
_ACF_FS = 2400.0
_ACF_T = 1.725          # one anchor frame at 2400 sps
_ACF_N = int(_ACF_FS * _ACF_T)


def _gaussian_acf(fd, tau):
    """|R(τ)| for a Gaussian Doppler spectrum of 2σ width ``fd``: exp(−2π²σ_f²τ²)."""
    return np.exp(-2 * np.pi**2 * (fd / 2.0) ** 2 * tau**2)


def _rice_lcr(fd, rho):
    """Level crossings/s of R = ρ·R_rms for a Gaussian spectrum.

    Rice: N(ρ) = sqrt(b₂/(π·b₀))·ρ·e^(−ρ²) with b₂ = −R''(0) = 4π²σ_f², giving
    **2·sqrt(π)·σ_f·ρ·e^(−ρ²)**. (The ``sqrt(2π)·σ_f`` form quoted in some
    briefs is Jakes' constant with f_m replaced by σ_f and reads √2 low; against
    it both the old and the new generator come out at ~1.4×, which is the tell.)
    """
    return 2 * np.sqrt(np.pi) * (fd / 2.0) * rho * np.exp(-(rho**2))


def _ensemble_acf(gains, lags_s, fs):
    num = np.zeros(len(lags_s), dtype=complex)
    den = 0.0
    for g in gains:
        den += float(np.mean(np.abs(g) ** 2))
        n = g.size
        for i, tau in enumerate(lags_s):
            m = int(round(tau * fs))
            num[i] += np.mean(g[: n - m] * np.conj(g[m:]))
    return np.abs(num / len(gains)) / (den / len(gains))


def _upward_crossings(gains, rho, fs):
    """(rate per second, count) of upward crossings of the ensemble rms level.

    The generator normalises E|g|² = 1, so the ensemble rms level *is* ρ. Using
    each frame's own rms instead would divide out the very fade being counted.
    """
    total, secs = 0, 0.0
    for g in gains:
        r = np.abs(g)
        total += int(np.sum((r[:-1] < rho) & (r[1:] >= rho)))
        secs += g.size / fs
    return total / secs, total


@pytest.mark.parametrize("fd", [1.0, 0.5, 0.1])
def test_autocorrelation_matches_the_gaussian_closed_form(fd):
    """|R(τ)| within 0.05 of exp(−2π²σ_f²τ²) at the deployed frame geometry.

    600 realisations of one 1.725 s frame at 2400 sps — the geometry the ladder's
    FER surface is measured on. Measured max deviation 0.016. The pre-P1
    generator read |R(0.86 s)| = 0.611 at fd 1.0 against a theoretical 0.291, and
    1.000 against 0.964 at fd 0.1: more coherent than its label everywhere.
    """
    gains = [
        gaussian_doppler_process(_ACF_N, _ACF_FS, fd, rng=np.random.default_rng(70_000 + i))
        for i in range(600)
    ]
    lags = (0.2, 0.4, 0.86)
    measured = _ensemble_acf(gains, lags, _ACF_FS)
    for tau, r in zip(lags, measured):
        assert r == pytest.approx(_gaussian_acf(fd, tau), abs=0.05), (
            f"fd={fd} Hz, τ={tau} s: |R| {r:.3f} vs closed form "
            f"{_gaussian_acf(fd, tau):.3f}"
        )


@pytest.mark.parametrize("fd", [1.0, 0.5])
def test_level_crossing_rate_matches_rice(fd):
    """Crossing rate within ±3/sqrt(N_crossings) of the Rice closed form.

    The ACF pins how fast the process decorrelates; the LCR pins how often it
    actually crosses a level, which is what an outage is. ~1200 s of record per
    row; measured ratios 0.975–1.034 (the pre-P1 generator read 0.77–0.81× at
    fd 0.5). The tolerance is the counting error of the measurement itself, so
    the test tightens automatically if the record grows.
    """
    gains = [
        gaussian_doppler_process(_ACF_N, _ACF_FS, fd, rng=np.random.default_rng(50_000 + i))
        for i in range(700)
    ]
    for rho in (0.5, 1.0, 1.5):
        rate, n_cross = _upward_crossings(gains, rho, _ACF_FS)
        theory = _rice_lcr(fd, rho)
        assert n_cross > 100, "too few crossings to test against"
        assert rate == pytest.approx(theory, rel=3.0 / np.sqrt(n_cross)), (
            f"fd={fd} Hz, ρ={rho}: {rate:.4f}/s vs Rice {theory:.4f}/s "
            f"(N={n_cross})"
        )


@pytest.mark.slow
def test_level_crossing_rate_matches_rice_at_the_good_profile_doppler():
    """The fd = 0.1 Hz leg — the `good` profile, and the sharpest statement of R11.

    Needs a long record (0.065 crossings/s means 20 000 s for ~1300 crossings),
    so it is marked slow and kept out of the fast gate. This is the operating
    point where the pre-P1 generator produced **zero** crossings in 2070 s: every
    good-channel rung's floor was measured on a block-Rayleigh channel.
    """
    fd, rho_set = 0.1, (0.5, 1.0, 1.5)
    reps = int(np.ceil(20_000.0 / _ACF_T))
    counts = {rho: 0 for rho in rho_set}
    secs = 0.0
    for i in range(reps):
        g = gaussian_doppler_process(_ACF_N, _ACF_FS, fd, rng=np.random.default_rng(80_000 + i))
        r = np.abs(g)
        secs += g.size / _ACF_FS
        for rho in rho_set:
            counts[rho] += int(np.sum((r[:-1] < rho) & (r[1:] >= rho)))
    assert secs >= 20_000.0
    for rho in rho_set:
        rate, theory = counts[rho] / secs, _rice_lcr(fd, rho)
        assert rate == pytest.approx(theory, rel=3.0 / np.sqrt(counts[rho])), (
            f"fd=0.1 Hz, ρ={rho}: {rate:.5f}/s vs Rice {theory:.5f}/s "
            f"(N={counts[rho]} over {secs:.0f} s)"
        )


def test_the_shipped_generator_would_fail_this():
    """Negative control: the pre-P1 synthesis produces a STATIC tap at fd 0.1 Hz.

    Reimplemented inline (four lines — the whole of it) rather than imported, so
    the control cannot rot with the module. Synthesising at fs over one frame
    puts 0.17 bins inside the 2σ width; the result is one Rayleigh draw held
    constant, which crosses no level at all. If this control ever starts
    crossing, the two tests above are no longer measuring what they claim.
    """
    fs, n, fd = _ACF_FS, _ACF_N, 0.1
    rng = np.random.default_rng(1)
    total = 0
    for _ in range(100):
        w = rng.standard_normal(n) + 1j * rng.standard_normal(n)
        psd = np.exp(-(np.fft.fftfreq(n, 1.0 / fs) ** 2) / (2.0 * (fd / 2.0) ** 2))
        g = np.fft.ifft(w * np.sqrt(psd)) / (np.sqrt(2.0 * np.sum(psd)) / n)
        r = np.abs(g)
        total += int(np.sum((r[:-1] < 1.0) & (r[1:] >= 1.0)))
    assert total == 0, f"the pre-P1 synthesis crossed {total} times — control broken"
    # ...and the shipped one does cross, on the same record length.
    fixed = sum(
        int(np.sum((np.abs(g)[:-1] < 1.0) & (np.abs(g)[1:] >= 1.0)))
        for g in (
            gaussian_doppler_process(n, fs, fd, rng=np.random.default_rng(90_000 + i))
            for i in range(100)
        )
    )
    assert fixed > 0


def test_the_spline_introduces_no_in_band_image():
    """The failure mode a spline can have and an FFT cannot: an interpolation image.

    The process is synthesised at f_lo = 8·fd and read with a cubic spline at fs,
    so an imperfect interpolant would put energy near ±f_lo and its harmonics.
    Welch PSD over the whole ±fs/2 at fd = 10 Hz (flutter, the fastest standard
    profile): measured 5.6e-05 of the power outside ±2·fd and 1.4e-07 outside
    ±4·fd, with the largest out-of-band bin 4.4e-09 of the peak.
    """
    fs, fd = 2400.0, 10.0
    g = gaussian_doppler_process(400_000, fs, fd, rng=np.random.default_rng(4))
    f, psd = sp_signal.welch(g, fs=fs, nperseg=16384, return_onesided=False, detrend=False)
    total = float(psd.sum())
    assert float(psd[np.abs(f) <= 2 * fd].sum()) / total > 0.999
    assert float(psd[np.abs(f) > 4 * fd].sum()) / total < 1e-5
    assert float(psd[np.abs(f) > 8 * fd].max()) / float(psd.max()) < 1e-6


def test_successive_apply_calls_are_temporally_continuous():
    """One channel object is one physical path: the fade continues across apply().

    Correlation at lag 1 sample across an ``apply()`` seam, over 200 independent
    channels. Before P1 each call drew an independent realisation and this read
    **0.0374** (≈ 1/sqrt(200), i.e. zero) against a theoretical 1.0 — while
    ``modem.doppler.DopplerTracker`` accumulates snapshots across frames on the
    continuity assumption. Measured after: 0.99.
    """
    prof = ChannelProfile("c", (WattersonTap(0.0, 0.0, 1.0),))
    fs, n = 2400.0, 2400
    num, den = 0.0 + 0j, 0.0
    for seed in range(200):
        ch = WattersonChannel(prof, fs=fs, seed=seed)
        a = ch.tap_gains(n)[0]
        b = ch.tap_gains(n)[0]
        num += a[-1] * np.conj(b[0])
        den += 0.5 * (abs(a[-1]) ** 2 + abs(b[0]) ** 2)
    rho = abs(num) / den
    assert rho >= 0.95, f"|ρ| across an apply() seam is {rho:.4f} — the fade restarts"

    # ...and the escape hatch still gives independent realisations per call.
    num, den = 0.0 + 0j, 0.0
    for seed in range(200):
        ch = WattersonChannel(prof, fs=fs, seed=seed, continuous=False)
        a = ch.tap_gains(n)[0]
        b = ch.tap_gains(n)[0]
        num += a[-1] * np.conj(b[0])
        den += 0.5 * (abs(a[-1]) ** 2 + abs(b[0]) ** 2)
    assert abs(num) / den < 0.2


def test_the_fade_stays_continuous_when_the_low_rate_buffer_is_exhausted():
    """A session longer than the realisation's span must still be one path.

    The low-rate buffer spans ~12 coherence times (12 s at fd = 1 Hz), so a
    30-call session runs off the end of it and the reader extends. The extension
    is a fresh realisation cross-faded into the tail over ~2 coherence times, with
    weights running exactly (1,0) → (0,1) and ``a² + b² = 1``, so neither the fade
    nor the power steps at the join. Measured worst seam over 20 objects × 29
    seams: **0.995** (an unguarded concatenation gives ~0.79 at the worst seam).
    """
    prof = ChannelProfile("c", (WattersonTap(0.0, 0.0, 1.0),))
    fs, n = 2400.0, 2400
    worst, powers = 1.0, []
    for seed in range(20):
        ch = WattersonChannel(prof, fs=fs, seed=seed)
        segs = [ch.tap_gains(n)[0] for _ in range(30)]      # 30 s at a 12 s span
        for a, b in zip(segs, segs[1:]):
            worst = min(worst, abs(a[-1] * np.conj(b[0]))
                        / (0.5 * (abs(a[-1]) ** 2 + abs(b[0]) ** 2)))
        powers.append(float(np.mean(np.abs(np.concatenate(segs)) ** 2)))
    assert worst >= 0.95, f"worst seam {worst:.4f} — a buffer extension put a step in the fade"
    assert float(np.mean(powers)) == pytest.approx(1.0, abs=0.08)

    # A single call longer than the whole span extends inside one take().
    ch = WattersonChannel(prof, fs=fs, seed=99)
    big = ch.tap_gains(100 * n)[0]
    assert big.size == 100 * n
    assert float(np.mean(np.abs(big) ** 2)) == pytest.approx(1.0, abs=0.15)


def test_tap_gains_contract_is_unchanged_for_session_fade():
    """``arq.par_bench._SessionFade`` calls ``tap_gains(n)`` directly — pin its contract.

    Shape ``(n_taps, n_samples)``, each row unit average power *before* the
    profile's relative-power scaling, complex dtype, and one call able to realise
    a whole session in one go (``_SessionFade`` asks for ``(span_s + 1)·fade_fs``
    samples at ``fade_fs = max(20·doppler_2σ, 200)`` Hz). The P1 rewrite changes
    how the rows are made; it may not change what they are.
    """
    prof = ChannelProfile(
        "two", (WattersonTap(0.0, 0.0, 0.5), WattersonTap(2e-3, -3.0, 0.5))
    )
    fade_fs = max(20.0 * 0.5, 200.0)
    n = int(np.ceil((120.0 + 1.0) * fade_fs))       # a 2-minute session
    powers = []
    for seed in range(8):
        ch = WattersonChannel(prof, fs=fade_fs, seed=seed, normalize_power=True)
        gains = ch.tap_gains(n)
        assert gains.shape == (2, n)
        assert np.iscomplexobj(gains)
        powers.append([float(np.mean(np.abs(row) ** 2)) for row in gains])
    powers = np.asarray(powers)
    # Unit average power over the ensemble. One 121 s window at fd 0.5 Hz holds
    # only ~60 coherence times, so a SINGLE window's sample power carries ~13%
    # spread about 1 — that is the fading, not a normalisation error, which is
    # why the pin is on the mean over 8 realisations.
    assert powers.mean() == pytest.approx(1.0, abs=0.08)
    # Both rows are unit-power BEFORE the profile's relative-power scaling: the
    # second tap's -3 dB must not be baked into the row (`_SessionFade` applies
    # `_normalised_tap_amps` itself, so a row that carried it would double-count).
    assert powers[:, 1].mean() == pytest.approx(powers[:, 0].mean(), rel=0.15)


# --------------------------------------------------------------------------- #
# Full channel
# --------------------------------------------------------------------------- #
def _bandlimited_qpsk(n, sps, rng):
    """A crude band-limited test signal (upsampled QPSK, no shaping filter)."""
    syms = (rng.integers(0, 2, n // sps) * 2 - 1) + 1j * (
        rng.integers(0, 2, n // sps) * 2 - 1
    )
    syms = syms / np.sqrt(2)
    x = np.zeros(n, dtype=complex)
    x[:: sps] = syms[: len(x[::sps])]
    # simple lowpass to keep it well inside the band
    b = sp_signal.firwin(65, 1.0 / sps)
    return sp_signal.lfilter(b, 1, x)


def test_single_tap_channel_is_multiplicative():
    rng = np.random.default_rng(8)
    n = 50_000
    fs = 8000.0
    x = rng.standard_normal(n) + 1j * rng.standard_normal(n)
    prof = ChannelProfile(
        "flat", (WattersonTap(delay_s=0.0, gain_db=0.0, doppler_spread_hz=30.0),)
    )
    ch = WattersonChannel(prof, fs=fs, seed=9, normalize_power=True)
    y = ch.apply(x)
    g = ch._last_gains[0]
    # Zero-delay tap => output is an exact per-sample multiply by the gain.
    assert np.allclose(y, g * x, atol=1e-9)
    # Single 0 dB tap, power-normalised => unit-power gain (empirical average
    # over ~n/fs*doppler ~ 190 fades, so a few % tolerance).
    assert np.mean(np.abs(g) ** 2) == pytest.approx(1.0, abs=0.08)


def test_channel_preserves_average_power_bandlimited():
    rng = np.random.default_rng(10)
    n = 200_000
    fs = 8000.0
    x = _bandlimited_qpsk(n, sps=4, rng=rng)
    # Use a Doppler high enough that the record contains many independent fades
    # (25 s * 30 Hz ~ 750 per tap) so the empirical average power converges.
    ch = WattersonChannel(
        ChannelProfile(
            "poor2",
            (
                WattersonTap(0.0, 0.0, 30.0),
                WattersonTap(2e-3, 0.0, 30.0),
            ),
        ),
        fs=fs,
        seed=11,
    )
    y = ch.apply(x)
    p_in = np.mean(np.abs(x) ** 2)
    p_out = np.mean(np.abs(y) ** 2)
    # Two independent equal-power taps, power-normalised: average out ~ in.
    # (A few % low is expected — the fractional-delay interpolator is mildly
    # low-pass, trimming a little of the delayed tap's band-edge energy.)
    assert p_out == pytest.approx(p_in, rel=0.1)


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_channel_applies_delay_spread():
    # A delta impulse through a 2-path channel should show energy at both the
    # zero-delay and the delay-spread sample positions.
    fs = 8000.0
    n = 2000
    x = np.zeros(n, dtype=complex)
    x[100] = 1.0
    delay_s = 2e-3  # 16 samples at 8 kHz
    ch = WattersonChannel(
        ChannelProfile(
            "d", (WattersonTap(0.0, 0.0, 1.0), WattersonTap(delay_s, 0.0, 1.0))
        ),
        fs=fs,
        seed=12,
    )
    y = ch.apply(x)
    energy = np.abs(y) ** 2
    peak0 = 100
    peak1 = 100 + int(round(delay_s * fs))
    # Both echo positions carry significant energy.
    assert energy[peak0] > 0.05 * energy.max() or energy[peak1] > 0.05 * energy.max()
    assert energy[peak1 - 1 : peak1 + 2].sum() > 0.05 * energy.sum()


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_reproducible_with_seed():
    fs = 8000.0
    x = np.ones(1000, dtype=complex)
    from channel_sim.profiles import get_profile

    y1 = WattersonChannel(get_profile("poor"), fs=fs, seed=123).apply(x)
    y2 = WattersonChannel(get_profile("poor"), fs=fs, seed=123).apply(x)
    assert np.array_equal(y1, y2)
