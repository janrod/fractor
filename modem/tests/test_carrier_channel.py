"""Numerical tests for the passive carrier-sounding leg (PRD §5.1).

Every assertion is against a closed form or against parameters a generator was
*told* to produce — never "does it run". The dangerous failure here is a
confident wrong number: this code exists to say whether the shipped Watterson
profiles describe a real path, so an estimator that is quietly biased would
answer that question wrongly and leave no symptom.

The reference generator is `channel_sim.watterson.gaussian_doppler_process`,
whose own docstring records its validation against ``|R(tau)| = exp(-2*pi^2 *
sigma_f^2 * tau^2)``. That makes this file the other half of the round trip the
repo requires: the model and the implementation asserting against each other
(CLAUDE.md, measurement discipline).

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest modem/tests/test_carrier_channel.py -o addopts=
"""
import numpy as np
import pytest

from channel_sim.watterson import gaussian_doppler_process
from modem.carrier_channel import (
    DEFAULT_GAIN_FS,
    max_resolvable_spread_hz,
    spread_is_resolvable,
    correlation_vs_gaussian,
    gaussian_residual_control,
    gaussian_shape_residual,
    spread_noise_ratio,
    doppler_modes,
    shift_standard_error_hz,
    spread_precision,
    within_capture_stationarity,
    carrier_gain,
    carrier_presence_db,
    coherence_time_s,
    find_carrier_hz,
    measure_carrier_channel,
    rician_k,
)
from modem.doppler import estimate_doppler_shift_hz, estimate_doppler_spread_hz

GAIN_FS = 50.0          # snapshot rate for the fading-process tests
DURATION_S = 400.0      # long enough that the slowest spread here decorrelates
N = int(GAIN_FS * DURATION_S)
DT = 1.0 / GAIN_FS


def _faded(spread_hz, shift_hz, seed, n=N, fs=GAIN_FS):
    return gaussian_doppler_process(n, fs, spread_hz, shift_hz,
                                    rng=np.random.default_rng(seed))


# --- the shift estimator against known shifts --------------------------------

@pytest.mark.parametrize("shift_hz", [-3.0, -0.5, 0.0, 0.25, 2.0])
@pytest.mark.parametrize("spread_hz", [0.5, 2.0])
def test_recovers_the_shift_it_was_given(shift_hz, spread_hz):
    """The quantity every shipped profile sets to zero, recovered from the gain."""
    g = _faded(spread_hz, shift_hz, seed=11)
    got = estimate_doppler_shift_hz(g, DT)
    assert got is not None
    # Tolerance scales with the spread: a wider spectrum localises its own centre
    # less well, which is a property of the channel, not of the estimator.
    assert got == pytest.approx(shift_hz, abs=0.08 * max(spread_hz, 1.0))


def test_pure_rotating_tone_is_exact():
    """With no fading, R(tau) is a pure rotation and the fit has nothing to trade off."""
    f = 1.234
    g = np.exp(2j * np.pi * f * np.arange(N) * DT)
    assert estimate_doppler_shift_hz(g, DT) == pytest.approx(f, abs=1e-9)


def test_shift_and_spread_are_separable():
    """|R| carries the spread, arg R carries the shift; neither may leak into the other.

    This is the property that lets one record answer both questions, and it is
    the reason the two estimators can share a lag computation.
    """
    spread = 1.0
    zero = _faded(spread, 0.0, seed=3)
    shifted = _faded(spread, 2.5, seed=3)
    # Spread estimate must not notice the shift...
    s0 = estimate_doppler_spread_hz(zero, DT)
    s1 = estimate_doppler_spread_hz(shifted, DT)
    assert s0 is not None and s1 is not None
    assert s1 == pytest.approx(s0, rel=0.15)
    # ...and the shift estimate must not notice a change of spread.
    wide = _faded(4.0, 2.5, seed=3)
    assert estimate_doppler_shift_hz(wide, DT) == pytest.approx(2.5, abs=0.4)


def test_additive_noise_does_not_bias_the_shift():
    """The lag-domain claim: white noise lands on R(0) alone, so m >= 1 stays clean.

    A spectral-centroid estimator would fail this — a noise floor pulls the
    first moment toward the band centre, i.e. toward reporting no Doppler.
    """
    rng = np.random.default_rng(7)
    g = _faded(1.0, 2.0, seed=5)
    clean = estimate_doppler_shift_hz(g, DT)
    for snr_db in (20.0, 10.0, 0.0):
        nvar = 10 ** (-snr_db / 10.0)
        n = np.sqrt(nvar / 2) * (rng.standard_normal(N) + 1j * rng.standard_normal(N))
        got = estimate_doppler_shift_hz(g + n, DT)
        assert got is not None
        assert got == pytest.approx(clean, abs=0.15), f"biased at {snr_db} dB"


def test_unknown_is_none_never_zero():
    """A shift of 0.0 Hz and 'cannot tell' are different answers (CLAUDE.md)."""
    assert estimate_doppler_shift_hz(np.ones(3, dtype=complex), DT) is None   # too short
    assert estimate_doppler_shift_hz(np.zeros(100, dtype=complex), DT) is None  # no power
    bad = _faded(1.0, 0.0, seed=1).copy()
    bad[17] = np.nan
    assert estimate_doppler_shift_hz(bad, DT) is None
    assert estimate_doppler_shift_hz(_faded(1.0, 0.0, seed=1), 0.0) is None   # bad dt


def test_ambiguity_limit_is_the_documented_one():
    """Unambiguous below 1/(2*dt); above it the per-lag rotation aliases."""
    nyq = 1.0 / (2.0 * DT)
    inside = nyq * 0.8
    g = np.exp(2j * np.pi * inside * np.arange(N) * DT)
    assert estimate_doppler_shift_hz(g, DT) == pytest.approx(inside, abs=1e-9)
    outside = nyq * 1.2
    g2 = np.exp(2j * np.pi * outside * np.arange(N) * DT)
    got = estimate_doppler_shift_hz(g2, DT)
    assert got is not None
    assert got == pytest.approx(outside - 2 * nyq, abs=1e-6)   # aliased, as documented


# --- carrier extraction from IQ ---------------------------------------------

def test_end_to_end_shift_through_the_iq_front_end():
    """Nominal-frequency mixing preserves the Doppler through decimation."""
    fs, nominal, shift = 12000.0, 1000.0, 1.5
    n = int(fs * 120.0)
    g = _faded(1.0, shift, seed=9, n=int(GAIN_FS * 120.0), fs=GAIN_FS)
    gi = np.interp(np.arange(n) / fs, np.arange(g.size) / GAIN_FS, g.real) + 1j * np.interp(
        np.arange(n) / fs, np.arange(g.size) / GAIN_FS, g.imag)
    iq = gi * np.exp(2j * np.pi * nominal * np.arange(n) / fs)

    gain, dt = carrier_gain(iq, fs, nominal, gain_fs=DEFAULT_GAIN_FS)
    assert dt == pytest.approx(1.0 / DEFAULT_GAIN_FS, rel=1e-6)
    assert estimate_doppler_shift_hz(gain, dt) == pytest.approx(shift, abs=0.2)


def test_mixing_at_the_measured_peak_destroys_the_measurement():
    """Guards the API's central warning, so nobody 'simplifies' it later.

    Centring on the observed carrier subtracts the bulk Doppler by construction
    and reports zero, with no symptom. That is why carrier_gain takes a nominal
    frequency and find_carrier_hz is documented as acquisition-only.
    """
    fs, nominal, shift = 12000.0, 1000.0, 2.0
    n = int(fs * 60.0)
    iq = np.exp(2j * np.pi * (nominal + shift) * np.arange(n) / fs)

    peak = find_carrier_hz(iq, fs)
    assert peak == pytest.approx(nominal + shift, abs=0.5)

    honest, dt = carrier_gain(iq, fs, nominal)
    assert estimate_doppler_shift_hz(honest, dt) == pytest.approx(shift, abs=0.02)

    wrong, dt2 = carrier_gain(iq, fs, peak)          # the mistake, made deliberately
    assert abs(estimate_doppler_shift_hz(wrong, dt2)) < 0.5   # Doppler gone


def test_carrier_gain_rejects_impossible_rates():
    iq = np.ones(1000, dtype=complex)
    with pytest.raises(ValueError):
        carrier_gain(iq, 1000.0, 0.0, gain_fs=2000.0)
    with pytest.raises(ValueError):
        carrier_gain(iq.reshape(2, 500), 1000.0, 0.0)


# --- fading statistics -------------------------------------------------------

@pytest.mark.parametrize("seed", range(6))
def test_rayleigh_fading_stays_under_the_documented_floor(seed):
    """A diffuse path with no dominant ray sits at gamma = 2, K = 0.

    The estimator is one-sided, so finite records can only bias K upward; the
    docstring's measured floor (read K < 0.5 as Rayleigh) is what this pins.
    At ~4000 independent fades the observed spread was 0.0-0.17 over 6 seeds.
    """
    k = rician_k(_faded(10.0, 0.0, seed=seed))
    assert k is not None
    assert 0.0 <= k < 0.25


@pytest.mark.parametrize("k_true", [1.0, 4.0, 10.0])
def test_recovers_a_known_rician_k(k_true):
    """One specular ray of power K over unit diffuse scatter."""
    rng = np.random.default_rng(31)
    n = 400_000
    los = np.sqrt(k_true / (k_true + 1.0)) * np.exp(2j * np.pi * 0.3 * np.arange(n) / GAIN_FS)
    dif = np.sqrt(1.0 / (k_true + 1.0)) * np.sqrt(0.5) * (
        rng.standard_normal(n) + 1j * rng.standard_normal(n))
    assert rician_k(los + dif) == pytest.approx(k_true, rel=0.15)


def test_noise_biases_k_downward_and_the_correction_removes_it():
    """Unmodelled noise makes a path look more diffuse than it is."""
    rng = np.random.default_rng(41)
    n, k_true, nvar = 400_000, 8.0, 0.25
    los = np.sqrt(k_true / (k_true + 1.0)) * np.ones(n, dtype=complex)
    dif = np.sqrt(1.0 / (k_true + 1.0)) * np.sqrt(0.5) * (
        rng.standard_normal(n) + 1j * rng.standard_normal(n))
    noise = np.sqrt(nvar / 2) * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    naive = rician_k(los + dif + noise)
    corrected = rician_k(los + dif + noise, noise_var=nvar)
    assert naive is not None and corrected is not None
    assert naive < k_true * 0.8                       # the bias is real and downward
    assert corrected == pytest.approx(k_true, rel=0.2)


def test_k_outside_the_rician_family_is_unknown():
    assert rician_k(np.exp(2j * np.pi * 0.1 * np.arange(1000))) is None   # unfaded tone
    assert rician_k(np.zeros(100, dtype=complex)) is None
    assert rician_k(np.array([1 + 0j])) is None


# --- coherence time against the generator's own closed form ------------------

@pytest.mark.parametrize("spread_hz", [0.5, 1.0, 4.0])
def test_coherence_time_is_where_the_correlation_actually_halves(spread_hz):
    """Check the inversion against |R| measured on a realisation, not just algebra."""
    tau = coherence_time_s(spread_hz)
    assert tau is not None
    g = _faded(spread_hz, 0.0, seed=13)
    m = int(round(tau / DT))
    r0 = np.mean(np.abs(g) ** 2)
    rm = np.abs(np.mean(np.conj(g[:-m]) * g[m:]))
    assert rm / r0 == pytest.approx(0.5, abs=0.07)


def test_coherence_time_of_a_static_channel_is_unknown_not_zero():
    assert coherence_time_s(0.0) is None
    assert coherence_time_s(-1.0) is None
    with pytest.raises(ValueError):
        coherence_time_s(1.0, level=1.5)


def test_faster_fading_means_shorter_coherence():
    assert coherence_time_s(0.1) > coherence_time_s(1.0) > coherence_time_s(30.0)


# --- the assembled measurement ----------------------------------------------

def test_measure_carrier_channel_round_trips_a_known_path():
    fs, nominal, shift, spread = 12000.0, 1000.0, 1.5, 1.0
    n = int(fs * 120.0)
    g = _faded(spread, shift, seed=17, n=int(GAIN_FS * 120.0), fs=GAIN_FS)
    t = np.arange(n) / fs
    gi = (np.interp(t, np.arange(g.size) / GAIN_FS, g.real)
          + 1j * np.interp(t, np.arange(g.size) / GAIN_FS, g.imag))
    iq = gi * np.exp(2j * np.pi * nominal * t)

    m = measure_carrier_channel(iq, fs, nominal)
    assert m.doppler_shift_hz == pytest.approx(shift, abs=0.2)
    assert m.doppler_spread_hz == pytest.approx(spread, rel=0.35)
    assert m.coherence_time_s == pytest.approx(coherence_time_s(m.doppler_spread_hz))
    assert m.duration_s == pytest.approx(120.0, rel=0.02)
    assert m.n_snapshots == pytest.approx(120.0 * DEFAULT_GAIN_FS, rel=0.02)
    assert m.rician_k_db is not None


# --- the carrier-presence gate ----------------------------------------------
#
# Added after the first real capture: RWM 9.996 MHz into Tokyo with no
# propagation produced a confident "Doppler shift 8.718 Hz, spread 10.298 Hz"
# from pure noise. Every estimator in this module answers a question it was not
# asked whether to answer, so presence has to be gated separately.

def test_noise_alone_does_not_look_like_a_carrier():
    """The measured empty channel read 10.9 dB; synthetic noise must be comparable."""
    rng = np.random.default_rng(101)
    n = 1 << 19
    noise = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    assert carrier_presence_db(noise, 12000.0) < 20.0


def test_a_real_carrier_stands_far_clear_of_the_floor():
    rng = np.random.default_rng(102)
    n, fs = 1 << 19, 12000.0
    noise = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    tone = 3.0 * np.exp(2j * np.pi * 1.7 * np.arange(n) / fs)
    assert carrier_presence_db(tone + noise, fs) > 40.0


def test_presence_rises_monotonically_with_carrier_power():
    rng = np.random.default_rng(103)
    n, fs = 1 << 19, 12000.0
    noise = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    got = [carrier_presence_db(a * np.exp(2j * np.pi * 2.0 * np.arange(n) / fs) + noise, fs)
           for a in (0.01, 0.1, 1.0, 10.0)]
    assert got == sorted(got)


def test_presence_looks_where_it_is_told():
    """An off-nominal carrier must not be credited to the nominal frequency."""
    rng = np.random.default_rng(104)
    n, fs = 1 << 19, 12000.0
    noise = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    iq = 3.0 * np.exp(2j * np.pi * 900.0 * np.arange(n) / fs) + noise
    assert carrier_presence_db(iq, fs, nominal_hz=900.0) > 40.0
    assert carrier_presence_db(iq, fs, nominal_hz=0.0) < 20.0


def test_presence_of_an_unusable_record_is_minus_infinity():
    assert carrier_presence_db(np.ones(4, dtype=complex), 12000.0) == -np.inf


# --- the precision bound, which is set by fades and not by seconds ------------

def test_precision_improves_with_independent_fades_not_with_duration():
    """A spread estimate's precision is set by how many fades it saw.

    This is the calibration behind `spread_precision`, and it is what decides
    which campaign figures may be quoted: a fast equatorial path gives a solid
    number from 15 s, while a quiet mid-latitude one does not from 60 s.
    """
    fs, true = 100.0, 1.0
    bands = {}
    for fades in (5, 20, 100):
        dur = fades / true
        est = []
        for seed in range(40):
            g = gaussian_doppler_process(int(fs * dur), fs, true, 0.0,
                                         rng=np.random.default_rng(2000 + seed))
            v = estimate_doppler_spread_hz(g, 1.0 / fs)
            if v is not None:
                est.append(v)
        lo, hi = np.percentile(est, 10), np.percentile(est, 90)
        bands[fades] = (lo, hi, float(np.median(est)))

    # Median-unbiased from ~10 fades up: the problem is scatter, not bias.
    assert bands[20][2] == pytest.approx(true, rel=0.15)
    assert bands[100][2] == pytest.approx(true, rel=0.10)
    # And the scatter must shrink monotonically with fades.
    widths = [bands[f][1] - bands[f][0] for f in (5, 20, 100)]
    assert widths[0] > widths[1] > widths[2], f"scatter did not shrink: {widths}"
    # Below five fades the estimate is not worth quoting at all.
    assert spread_precision(4) is None
    assert spread_precision(100) is not None


def test_spread_precision_band_brackets_the_measured_scatter():
    """The published band must not be narrower than what was actually measured."""
    for fades, worst_lo, worst_hi in ((10, 0.69, 1.13), (50, 0.91, 1.06)):
        lo, hi = spread_precision(fades)
        assert lo <= worst_lo + 1e-9 and hi >= worst_hi - 1e-9


def test_precision_band_widens_as_fades_fall():
    wide = spread_precision(10)
    narrow = spread_precision(200)
    assert (wide[1] - wide[0]) > (narrow[1] - narrow[0])


# --- within-capture stationarity, and refusing to fake it --------------------

def test_a_record_too_short_to_split_says_so():
    """The first version used fixed 4 s windows and reported a "4.1x change" on a
    quiet path whose windows held less than one independent fade each. That
    number was entirely estimator scatter, so the window is sized in fades now
    and a record that cannot supply them returns ratio None."""
    g = _faded(0.05, 0.0, seed=71, n=int(GAIN_FS * 60), fs=GAIN_FS)   # 3 fades total
    r = within_capture_stationarity(g, DT)
    assert r["ratio"] is None
    assert r["window_s"] is not None and r["window_s"] > 60.0   # needs far longer


def test_a_stationary_channel_reports_a_ratio_near_the_noise_floor():
    """A genuinely fixed-spread process must not look like a changing one."""
    g = _faded(2.0, 0.0, seed=73, n=int(GAIN_FS * 400), fs=GAIN_FS)
    r = within_capture_stationarity(g, DT)
    assert r["ratio"] is not None, "400 s at 2 Hz should support the test"
    assert len(r["windows"]) >= 3
    assert r["ratio"] < 1.6 * r["expected_noise_iqr"]


def test_the_headline_ratio_is_robust_to_a_dropout():
    """One window where the carrier fades out must not read as a moving channel.

    On a real 400 s auroral capture the windows sat steadily at 1.6-2.5 Hz apart
    from two reading ~0.01, where the carrier dropped into the noise. max/min
    turned that into "269x". The IQR ratio read 1.30 against a static-channel
    floor of 1.15 — the spread was in fact nearly stationary.
    """
    g = _faded(2.0, 0.0, seed=81, n=int(GAIN_FS * 400), fs=GAIN_FS)
    g = np.asarray(g, dtype=complex).copy()
    n = int(10.0 / DT)
    g[5 * n:6 * n] *= 1e-4                      # a deep fade in one window
    r = within_capture_stationarity(g, DT)
    assert r["ratio"] is not None
    assert r["ratio"] < 2.0 * r["expected_noise_iqr"], (
        f"a single dropout moved the robust ratio to {r['ratio']}")
    # The fragile statistic should show the dropout, which is why it is kept.
    assert r["ratio_max_min"] is None or r["ratio_max_min"] > r["ratio"]


def test_the_static_channel_noise_floors_are_published_and_shrink_with_fades():
    """Every window ratio is meaningless without the ratio a STATIC channel gives."""
    assert spread_noise_ratio(20, "iqr") == pytest.approx(1.152, abs=0.01)
    assert spread_noise_ratio(20, "p10p90") == pytest.approx(1.351, abs=0.01)
    assert spread_noise_ratio(200, "iqr") < spread_noise_ratio(10, "iqr")
    # The interquartile floor must be tighter than the tail floor, always.
    for fades in (10, 20, 50, 100, 200):
        assert spread_noise_ratio(fades, "iqr") < spread_noise_ratio(fades, "p10p90")
    assert spread_noise_ratio(0) is None


def test_the_expected_noise_ratio_is_published_with_every_answer():
    """A measured ratio means nothing without the ratio noise alone would give."""
    g = _faded(2.0, 0.0, seed=75, n=int(GAIN_FS * 400), fs=GAIN_FS)
    r = within_capture_stationarity(g, DT)
    assert r["expected_noise_ratio"] is not None
    assert r["expected_noise_ratio"] > 1.0


def test_a_channel_that_actually_changes_beats_the_noise_floor():
    """Concatenate a quiet stretch and a fast one: the ratio must exceed the floor."""
    quiet = _faded(0.5, 0.0, seed=77, n=int(GAIN_FS * 200), fs=GAIN_FS)
    fast = _faded(8.0, 0.0, seed=79, n=int(GAIN_FS * 200), fs=GAIN_FS)
    g = np.concatenate([quiet, fast])
    r = within_capture_stationarity(g, DT)
    assert r["ratio"] is not None
    assert r["ratio"] > 2.0 * r["expected_noise_ratio"], (
        f"a 16x change in spread was not distinguished from noise: {r}")


def test_no_signal_is_unknown_not_stable():
    assert within_capture_stationarity(np.zeros(4000, dtype=complex), DT)["ratio"] is None


# --- how well a Doppler shift is pinned down ---------------------------------

@pytest.mark.parametrize("spread,fades", [(0.5, 30), (2.0, 100)])
def test_shift_standard_error_matches_the_measured_scatter(spread, fades):
    """The published SE must describe the estimator's actual scatter.

    This is what says whether a per-path shift differs from the zero every
    channel_sim profile assumes, so a formula that flattered itself would turn
    noise into a finding.
    """
    fs, true_shift = GAIN_FS, 0.3
    dur = fades / spread
    est = []
    for seed in range(40):
        g = gaussian_doppler_process(int(fs * dur), fs, spread, true_shift,
                                     rng=np.random.default_rng(4000 + seed))
        v = estimate_doppler_shift_hz(g, 1.0 / fs)
        if v is not None:
            est.append(v)
    measured = float(np.std(est))
    predicted = shift_standard_error_hz(spread, fades)
    assert predicted == pytest.approx(measured, rel=0.6), (
        f"predicted {predicted:.4f} vs measured {measured:.4f}")
    # And unbiased: the mean must sit on the true shift within a few SE.
    assert abs(float(np.mean(est)) - true_shift) < 3 * measured


def test_shift_error_shrinks_with_fades_and_grows_with_spread():
    assert shift_standard_error_hz(1.0, 100) < shift_standard_error_hz(1.0, 10)
    assert shift_standard_error_hz(2.0, 100) > shift_standard_error_hz(0.5, 100)


def test_shift_error_is_unknown_for_a_channel_with_no_spread():
    assert shift_standard_error_hz(0.0, 100) is None
    assert shift_standard_error_hz(1.0, 0) is None
    assert shift_standard_error_hz(None, 100) is None


# --- multiple Doppler modes: the row that would break a single-CFO tracker ---
#
# These tests exist because the first version of doppler_modes used a single
# periodogram and, on a KNOWN single-mode channel, reported a median of FOUR
# modes at the spread and duration of a real equatorial capture. The separations
# it invented were 0.38-0.56 Hz — entirely plausible-looking, entirely noise.

@pytest.mark.parametrize("spread,dur", [(0.15, 58), (0.3, 14), (1.24, 15),
                                        (0.5, 300), (2.0, 600)])
def test_a_single_mode_channel_is_not_split(spread, dur):
    """The control. A known single-mode channel must not grow a second mode.

    Swept across spread and duration because both drive the false-alarm rate:
    wide spectra have noisy tops, and long records get finer resolution and so
    more independent bins to false-alarm in.
    """
    counts = []
    for seed in range(20):
        g = gaussian_doppler_process(int(GAIN_FS * dur), GAIN_FS, spread, 0.0,
                                     rng=np.random.default_rng(5000 + seed))
        counts.append(len(doppler_modes(g, DT)))
    assert statistics_median(counts) == 1, f"single mode split: {counts}"
    assert max(counts) <= 2, f"single mode split badly: {counts}"


@pytest.mark.parametrize("dur", [30, 120, 300])
def test_two_real_modes_are_found(dur):
    """Two carriers 0.8 Hz apart at equal power — what differential Doppler is."""
    counts = []
    for seed in range(10):
        rng = np.random.default_rng(6000 + seed)
        a = gaussian_doppler_process(int(GAIN_FS * dur), GAIN_FS, 0.2, -0.4, rng=rng)
        b = gaussian_doppler_process(int(GAIN_FS * dur), GAIN_FS, 0.2, +0.4, rng=rng)
        counts.append(len(doppler_modes(a + b, DT)))
    assert statistics_median(counts) == 2, f"two modes not resolved: {counts}"


def test_modes_closer_than_the_resolution_are_one_peak():
    """Held resolution is the price of a flat false-alarm rate; say so honestly."""
    rng = np.random.default_rng(6100)
    a = gaussian_doppler_process(int(GAIN_FS * 120), GAIN_FS, 0.1, -0.02, rng=rng)
    b = gaussian_doppler_process(int(GAIN_FS * 120), GAIN_FS, 0.1, +0.02, rng=rng)
    assert len(doppler_modes(a + b, DT)) == 1


def test_a_record_too_short_for_averaging_returns_nothing():
    """Unknown, not 'one mode' — the test needs averages the record cannot give."""
    g = gaussian_doppler_process(200, GAIN_FS, 1.0, 0.0, rng=np.random.default_rng(1))
    assert doppler_modes(g, DT) == []
    assert doppler_modes(np.zeros(5000, dtype=complex), DT) == []


def statistics_median(xs):
    import statistics as _s
    return _s.median(xs)


# --- is the Doppler spectrum Gaussian, as Watterson assumes? -----------------

@pytest.mark.parametrize("sigma", [0.25, 0.92])
def test_a_true_gaussian_spectrum_scores_near_its_control(sigma):
    """The control must describe a genuinely Gaussian process at that width.

    It is not zero and not flat: a wider spectrum is less well resolved by a
    fixed analysis band, so a real residual is evidence only in RATIO to the
    control at its own sigma. Without that matching, the measured growth of
    residual with width would look like a finding.
    """
    res = []
    for seed in range(6):
        g = gaussian_doppler_process(int(GAIN_FS * 400), GAIN_FS, 2 * sigma, 0.0,
                                     rng=np.random.default_rng(9100 + seed))
        r = gaussian_shape_residual(g, DT, band_hz=6.0)
        assert r["residual"] is not None
        res.append(r["ratio"])
    assert statistics_median(res) < 2.0, f"a true Gaussian scored {res} x its control"


def test_a_two_lobed_spectrum_is_flagged_as_non_gaussian():
    """The shape test must actually detect a departure it is meant to catch."""
    rng = np.random.default_rng(9200)
    a = gaussian_doppler_process(int(GAIN_FS * 400), GAIN_FS, 0.4, -1.0, rng=rng)
    b = gaussian_doppler_process(int(GAIN_FS * 400), GAIN_FS, 0.4, +1.0, rng=rng)
    r = gaussian_shape_residual(a + b, DT, band_hz=6.0)
    assert r["ratio"] is not None and r["ratio"] > 3.0, r


def test_the_control_grows_with_width_and_is_clamped_outside_its_range():
    assert gaussian_residual_control(0.18) < gaussian_residual_control(1.20)
    assert gaussian_residual_control(0.01) == gaussian_residual_control(0.18)
    assert gaussian_residual_control(99.0) == gaussian_residual_control(1.20)
    assert gaussian_residual_control(0.0) is None


def test_a_record_too_short_to_average_gives_no_residual():
    g = gaussian_doppler_process(200, GAIN_FS, 1.0, 0.0, rng=np.random.default_rng(3))
    assert gaussian_shape_residual(g, DT)["residual"] is None


# --- what the wrong spectrum shape costs a receiver --------------------------

@pytest.mark.parametrize("spread", [0.2, 2.0])
def test_a_true_gaussian_channel_matches_its_own_prediction(spread):
    """The control that stops this being circular.

    sigma comes from fitting a Gaussian to the same |R| the ratio is then taken
    against, so the pipeline could in principle return 1.0 by construction — or
    a bias by construction. On a genuinely Gaussian process it returns 0.99-1.01
    at every lag, which is what makes a real departure meaningful.
    """
    got = []
    for seed in range(6):
        g = gaussian_doppler_process(int(GAIN_FS * 400), GAIN_FS, spread, 0.0,
                                     rng=np.random.default_rng(9300 + seed))
        r = correlation_vs_gaussian(g, DT)
        assert all(v is not None for v in r["ratios"])
        got.append(r["ratios"][1])
    assert statistics_median(got) == pytest.approx(1.0, abs=0.08)


def test_a_faster_decorrelating_channel_reads_below_one():
    """A spectrum with more high-Doppler energy than its fitted Gaussian must
    show correlation BELOW the prediction — the direction the real captures go."""
    rng = np.random.default_rng(9400)
    n = int(GAIN_FS * 400)
    # A narrow core plus a broad skirt: same rough width, heavier tails.
    core = gaussian_doppler_process(n, GAIN_FS, 0.3, 0.0, rng=rng)
    skirt = gaussian_doppler_process(n, GAIN_FS, 3.0, 0.0, rng=rng)
    r = correlation_vs_gaussian(core + 0.5 * skirt, DT)
    assert r["ratios"][1] is not None
    assert r["ratios"][1] < 0.95, r


def test_a_record_too_short_for_a_lag_reports_none_there():
    g = gaussian_doppler_process(300, GAIN_FS, 0.02, 0.0, rng=np.random.default_rng(5))
    r = correlation_vs_gaussian(g, DT)
    assert any(v is None for v in r["ratios"])


# --- spread_is_resolvable: the control that asks whether the band resolved it ---
#
# Every other gate in this module asks whether the carrier is strong. This one
# asks whether the reported width was resolvable at all, because the spread
# estimator returns an ordinary looking number from an empty channel: white
# noise decorrelates in one sample. Two captures in the 24 h corpus did exactly
# that at 27.9 and 34.7 Hz, both above the 20 dB presence gate.


def test_max_resolvable_spread_is_the_band_over_twice_the_margin():
    assert max_resolvable_spread_hz(200.0) == pytest.approx(20.0)
    assert max_resolvable_spread_hz(100.0) == pytest.approx(10.0)
    assert max_resolvable_spread_hz(200.0, margin=2.0) == pytest.approx(50.0)
    for bad in (0.0, -1.0):
        with pytest.raises(ValueError):
            max_resolvable_spread_hz(bad)


def test_spread_is_resolvable_admits_real_paths_and_rejects_the_band():
    """The two 24 h artifacts must fail; every real measurement must pass.

    The corpus's widest resolvable spread is 2.757 Hz, so the gate at 20 Hz has
    an order of magnitude of clearance — it is not a threshold tuned to sit just
    above the data.
    """
    for fd in (0.008, 0.5, 2.757, 19.9):
        assert spread_is_resolvable(fd, DEFAULT_GAIN_FS), fd
    for fd in (27.903, 34.741, 200.0):        # the two artifacts, and worse
        assert not spread_is_resolvable(fd, DEFAULT_GAIN_FS), fd
    # An unknown spread is not a resolvable one — it must never read as a pass.
    assert not spread_is_resolvable(None, DEFAULT_GAIN_FS)
    assert not spread_is_resolvable(float("nan"), DEFAULT_GAIN_FS)


def test_the_gate_scales_with_the_gain_rate_not_with_a_constant():
    """A spread rejected at one gain rate is admitted at a wide enough one.

    This is what makes the criterion a resolution statement rather than a
    plausibility opinion about HF: 30 Hz is unmeasurable through a 200 Hz gain
    process and perfectly measurable through a 600 Hz one.
    """
    assert not spread_is_resolvable(30.0, 200.0)
    assert spread_is_resolvable(30.0, 600.0)


def test_white_noise_often_reports_a_spread_the_band_cannot_resolve():
    """Noise in, unresolvable number out — and the measured rate, not a hoped one.

    **This gate is a partial defence and the test says so.** Over 60 realisations
    the estimator returns 0-92 Hz from pure noise (median 10.2), and the gate
    catches 38% of them. The other 62% report something a real path could have
    produced; 28% land under 3 Hz and are simply indistinguishable from a
    measurement. Nothing downstream may assume "passed the gate" means "is a
    carrier" — it means "this particular failure was not detected".

    The threshold is asserted well below the measured rate so the test pins the
    mechanism rather than the sampling noise of any one seed block.
    """
    dt = 1.0 / DEFAULT_GAIN_FS
    caught = sum(
        not spread_is_resolvable(
            estimate_doppler_spread_hz(
                (lambda r: r.normal(size=int(DEFAULT_GAIN_FS * 300))
                 + 1j * r.normal(size=int(DEFAULT_GAIN_FS * 300)))(
                    np.random.default_rng(seed)), dt),
            DEFAULT_GAIN_FS)
        for seed in range(40))
    assert caught >= 10, f"the gate caught only {caught}/40 pure-noise records"


def test_the_two_campaign_artifacts_are_rejected():
    """The regression: the exact values that entered the 24 h corpus as measurements.

    Both were verified noise from the raw IQ — the Thailand record sat flat at
    -76 dB across all ten tenths of its 300 s and spread its gain-process power
    evenly over the full +/-100 Hz band. Both passed the 20 dB presence gate, at
    20.8 and 21.4 dB, because `carrier_presence_db` responds to any narrow
    spectral peak and a receiver birdie is one.
    """
    assert not spread_is_resolvable(27.903, DEFAULT_GAIN_FS)   # bpm10 -> thailand
    assert not spread_is_resolvable(34.741, DEFAULT_GAIN_FS)   # bpm5 -> philippines


def test_added_white_noise_does_not_move_the_spread_estimate():
    """Why the gate keys on resolvability and not on signal quality.

    Noise contributes a delta at lag zero while the fit reads the decay over
    nonzero lags, so the estimate is unmoved even when the noise dominates. A
    low-presence record whose spread *is* resolvable is therefore trustworthy,
    and gating on presence alone would throw away good measurements.
    """
    n, dt, fd = int(DEFAULT_GAIN_FS * 300), 1.0 / DEFAULT_GAIN_FS, 1.0
    f = np.fft.fftfreq(n, dt)
    rng = np.random.default_rng(4)
    g = np.fft.ifft(np.exp(-f**2 / (2.0 * (fd / 2.0) ** 2))
                    * (rng.normal(size=n) + 1j * rng.normal(size=n)))
    g /= np.sqrt(np.mean(np.abs(g) ** 2))
    noise = rng.normal(size=n) + 1j * rng.normal(size=n)
    noise /= np.sqrt(np.mean(np.abs(noise) ** 2))

    clean = estimate_doppler_spread_hz(g, dt)
    for snr_db in (10.0, 0.0, -10.0, -15.0):
        buried = estimate_doppler_spread_hz(g + noise * 10 ** (-snr_db / 20.0), dt)
        assert buried == pytest.approx(clean, rel=0.10), f"moved at {snr_db} dB"
        assert spread_is_resolvable(buried, DEFAULT_GAIN_FS)
