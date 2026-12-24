"""Numerical validation of the channel + impairment profile suite (WS0.2).

Two test groups, matching the two layers of ``channel_sim.profiles``:

1. **Static parameter table** (the pre-existing CCIR/PACTOR-4 ``ChannelProfile``
   table): checks delay/Doppler *parameters* against the docs/design.md §3 table,
   so a silent edit to a figure is caught.

2. **Callable fixture registry** (the WS0.2 deliverable): asserts each profile's
   and overlay's **defining statistic numerically** against its label —
   - the AWGN calibration recovers the requested SNR@4k (the one that matters
     most; the 7.78 dB / 3.01 dB band-convention traps are what it guards),
   - Watterson profiles hit their delay spread and (where resolvable) Doppler
     width, and hold SNR@4k averaged over fade realisations,
   - QRN impulse duty == crash_len·density, carrier C/S == request, dial offset
     shifts the passband, clock ppm sets the length ratio.

Per the repo convention these are *numerical* — a defining statistic against a
reference value, never "does it run". The tolerances are set from the estimator
physics (fade count, spectral leakage, Poisson/threshold miss), noted inline.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy import signal as sp_signal
from scipy.signal import hilbert

from channel_sim.profiles import (
    PROFILE_FACTORIES,
    PROFILES,
    ProfileSpec,
    _active_power,
    _watterson_real,
    awgn4k_sigma2,
    carrier,
    clock_ppm,
    compose,
    dial_offset_hz,
    get_profile,
    list_profiles,
    make_profile,
    measure_snr4k_real,
    qrn_impulses,
    two_path_profile,
)

FS = 48000.0  # station/TNC real-audio rate (radio.tnc.Tnc keys 48 kHz).


# =========================================================================== #
# Layer 1 — static parameter table (preserved; guards the docs §3 figures).
# =========================================================================== #
# (name, delay spread ms, Doppler spread Hz) from docs/design.md §3.
EXPECTED = {
    "good": (0.5, 0.1),
    "moderate": (1.0, 0.5),
    "poor": (2.0, 1.0),
    "flutter": (0.5, 10.0),
    "disturbed": (7.0, 30.0),
    "pactor4": (8.8, 30.0),
}


def test_all_expected_static_profiles_present():
    assert set(PROFILES) == set(EXPECTED)


@pytest.mark.parametrize("name,delay_ms,doppler", [(k, *v) for k, v in EXPECTED.items()])
def test_static_profile_parameters(name, delay_ms, doppler):
    p = get_profile(name)
    assert p.delay_spread_s == pytest.approx(delay_ms * 1e-3)
    assert p.max_doppler_spread_hz == pytest.approx(doppler)


@pytest.mark.parametrize("name", list(EXPECTED))
def test_two_equal_power_taps(name):
    p = get_profile(name)
    assert len(p.taps) == 2
    assert all(t.gain_db == 0.0 for t in p.taps)
    assert p.taps[0].delay_s == 0.0


def test_pactor4_exceeds_standard_disturbed_delay():
    assert get_profile("pactor4").delay_spread_s > get_profile("disturbed").delay_spread_s


def test_pactor4_is_8p8ms():
    assert get_profile("pactor4").delay_spread_s == pytest.approx(8.8e-3)


def test_get_profile_case_insensitive():
    assert get_profile("POOR") is get_profile("poor")
    assert get_profile("  Moderate ") is get_profile("moderate")


def test_get_profile_unknown_raises():
    with pytest.raises(KeyError):
        get_profile("nonexistent")


def test_two_path_builder():
    p = two_path_profile("x", delay_ms=3.0, doppler_hz=2.0)
    assert p.delay_spread_s == pytest.approx(3e-3)
    assert p.taps[1].doppler_spread_hz == 2.0
    assert p.taps[0].doppler_spread_hz == 2.0


# =========================================================================== #
# Layer 2 — the callable fixture registry.
# =========================================================================== #
def _keyed_audio(n_active: int, rng, amp: float = 0.3) -> tuple[np.ndarray, slice]:
    """A keyed broadband real-audio burst with lead/trail silence.

    Returns the audio and the slice of the active (keyed) region — the thing the
    references are measured over, matching how :class:`radio.tnc.Tnc` keys a frame.
    """
    lead = int(FS * 0.5)
    tail = 4800
    sig = amp * rng.standard_normal(n_active)
    audio = np.concatenate([np.zeros(lead), sig, np.zeros(tail)])
    return audio, slice(lead, lead + n_active)


def test_registry_has_the_briefed_profiles():
    expected = {
        "awgn4k",
        "ccir_good",
        "ccir_moderate",
        "ccir_poor",
        "watterson_2ms_1hz",
        "watterson_4ms_1hz",
        "watterson_8p8ms_1hz",
        # WS5.2 delay-spread isolation variants (0.1 Hz Doppler; near-static fade).
        "watterson_2ms_0p1hz",
        "watterson_4ms_0p1hz",
        "watterson_8p8ms_0p1hz",
        "flutter_10hz",
    }
    assert set(list_profiles()) == expected
    assert all(isinstance(v, ProfileSpec) for v in PROFILE_FACTORIES.values())


@pytest.mark.parametrize(
    "name,delay_ms",
    [
        ("watterson_2ms_0p1hz", 2.0),
        ("watterson_4ms_0p1hz", 4.0),
        ("watterson_8p8ms_0p1hz", 8.8),
    ],
)
def test_low_doppler_isolation_variants(name, delay_ms):
    """WS5.2 isolation fixtures: right delay, low (0.1 Hz) Doppler, same channel as 1 Hz.

    These re-run the delay-spread points at the ccir_good 0.1 Hz Doppler so the
    delay-spread cliff is read without the flat-fading confound of the 1 Hz fixtures.
    Same delay spread as the 1 Hz sibling, differing only in Doppler width.
    """
    spec = PROFILE_FACTORIES[name]
    assert spec.kind == "watterson"
    assert spec.profile.delay_spread_s == pytest.approx(delay_ms * 1e-3)
    # 0.1 Hz 2σ Doppler on both taps (near-static over a ~1.7 s frame).
    assert spec.profile.max_doppler_spread_hz == pytest.approx(0.1)
    sibling = PROFILE_FACTORIES[name.replace("0p1hz", "1hz")]
    assert spec.profile.delay_spread_s == pytest.approx(sibling.profile.delay_spread_s)
    assert spec.profile.max_doppler_spread_hz < sibling.profile.max_doppler_spread_hz


def test_ccir_poor_and_2ms_1hz_are_the_same_channel():
    # Documented equivalence: both name the 2 ms / 1 Hz two-path channel.
    poor = PROFILE_FACTORIES["ccir_poor"].profile
    w = PROFILE_FACTORIES["watterson_2ms_1hz"].profile
    assert poor.delay_spread_s == pytest.approx(w.delay_spread_s)
    assert poor.max_doppler_spread_hz == pytest.approx(w.max_doppler_spread_hz)


def test_make_profile_unknown_raises():
    with pytest.raises(KeyError):
        make_profile("does_not_exist", FS, snr4k_db=0.0)


# --------------------------------------------------------------------------- #
# The calibration test — the one that matters most (docs/LESSONS.md gotcha).
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("snr_db", [-6.0, 0.0, 10.0, 17.0])
def test_awgn4k_calibration_recovers_the_label(snr_db):
    # On pure AWGN the realised SNR@4k must equal the label. This is what the
    # (fs/2)/4000 real-audio convention buys; the complex-baseband dual would read
    # 3.01 dB optimistic, "no factor at all" 7.78 dB (docs/LESSONS.md).
    rng = np.random.default_rng(0)
    audio, act = _keyed_audio(int(FS * 4), rng)
    ch = make_profile("awgn4k", FS, snr4k_db=snr_db, seed=1)
    out = ch(audio)
    noise = out[act] - audio[act]
    measured = measure_snr4k_real(audio[act], noise, FS)
    assert measured == pytest.approx(snr_db, abs=0.15)


def test_awgn4k_sigma2_matches_make_hf_channel_convention():
    # Direct check of the load-bearing line against radio.tnc.make_hf_channel, run END TO END
    # rather than re-derived inline. Reviewer finding (fixup rev:dsp #8): re-computing "theirs"
    # from the same formula and only asserting the NAME exists (dir(...)) anchors nothing — if
    # make_hf_channel's noise line drifted, every profile SNR label would silently diverge from
    # the station channel while this test stayed green. So actually RUN make_hf_channel on a
    # known active signal (no echo/CFO/ppm — noise is then the only difference from the input),
    # measure the variance of the noise it added, and assert that measured variance equals
    # awgn4k_sigma2's prediction. This fails the moment tnc.py:105 drifts from profiles.py.
    from radio.tnc import make_hf_channel

    fs, snr = FS, 8.0
    rng = np.random.default_rng(0)
    # A long keyed burst so the sample variance of the added noise is tight (N = 12 s at 48 kHz
    # => the empirical variance is within ~0.4% of the true sigma^2, well inside our 3% band).
    audio, act = _keyed_audio(int(fs * 12), rng, amp=0.3)
    sig_power = _active_power(audio)

    # Defaults are echo_ms=0, cfo_hz=0, clock_ppm=0 — so the ONLY thing make_hf_channel does to
    # the active region is add AWGN. The added noise is therefore out - audio, exactly.
    ch = make_hf_channel(fs, snr4k_db=snr, seed=1)
    added_noise = ch(audio)[act] - audio[act]
    measured_sigma2 = float(np.mean(added_noise ** 2))

    predicted_sigma2 = awgn4k_sigma2(sig_power, snr, fs)
    # 3% band: pure sample-variance scatter on 12 s of noise (no estimator bias), the (fs/2)/4000
    # factor is either present (agrees) or absent (off by 10*log10(6) = 7.78 dB, ~6x — nowhere
    # near 3%). So this catches a dropped factor loudly and passes a correct one comfortably.
    assert measured_sigma2 == pytest.approx(predicted_sigma2, rel=0.03), (
        f"make_hf_channel added-noise variance {measured_sigma2:.3e} != awgn4k_sigma2 "
        f"prediction {predicted_sigma2:.3e} — the (fs/2)/4000 convention has drifted between "
        "radio.tnc.make_hf_channel and channel_sim.profiles.awgn4k_sigma2")


def test_snr4k_independent_of_fs():
    # The whole point of the band convention: same label, different fs, same SNR.
    snr_db = -4.0
    for fs in (16000.0, 48000.0):
        rng = np.random.default_rng(2)
        n = int(fs * 3)
        sig = 0.3 * rng.standard_normal(n)
        audio = np.concatenate([np.zeros(int(fs * 0.3)), sig, np.zeros(2400)])
        act = slice(int(fs * 0.3), int(fs * 0.3) + n)
        out = make_profile("awgn4k", fs, snr4k_db=snr_db, seed=1)(audio)
        measured = measure_snr4k_real(audio[act], out[act] - audio[act], fs)
        assert measured == pytest.approx(snr_db, abs=0.15)


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_faded_profiles_hold_snr4k_over_realisations():
    # The noise is calibrated on input power, so SNR@4k referenced to the input
    # signal recovers the label on every faded profile — the fading redistributes
    # power (per-realisation faded/clean scatters ~1) but adds none on average.
    for name in ("ccir_moderate", "ccir_poor", "watterson_8p8ms_1hz", "flutter_10hz"):
        snrs = []
        for seed in range(6):
            rng = np.random.default_rng(1000 + seed)
            audio, act = _keyed_audio(int(FS * 5), rng)
            faded = make_profile(name, FS, snr4k_db=None, seed=seed)(audio)
            noisy = make_profile(name, FS, snr4k_db=10.0, seed=seed)(audio)
            noise = noisy[act] - faded[act]
            snrs.append(measure_snr4k_real(audio[act], noise, FS))
        # Referenced to input power the noise floor is exact per realisation;
        # the tiny spread is the crash-free AWGN estimator variance only.
        assert np.mean(snrs) == pytest.approx(10.0, abs=0.2)


# --------------------------------------------------------------------------- #
# Delay spread — the profile's defining multipath statistic.
# --------------------------------------------------------------------------- #
@pytest.mark.filterwarnings("ignore::RuntimeWarning")
@pytest.mark.parametrize(
    "name,delay_ms",
    [
        ("ccir_good", 0.5),
        ("ccir_moderate", 1.0),
        ("ccir_poor", 2.0),
        ("watterson_4ms_1hz", 4.0),
        ("watterson_8p8ms_1hz", 8.8),
    ],
)
def test_delay_spread_matches_label(name, delay_ms):
    # Probe an impulse; the spread of the response envelope over threshold is the
    # differential delay. The fractional-delay sinc adds a small (<0.1 ms) edge.
    profile = PROFILE_FACTORIES[name].profile
    n = 8000
    x = np.zeros(n)
    x[2000] = 1.0
    y = _watterson_real(profile, x, FS, seed=5)
    env = np.abs(hilbert(y)) ** 2
    idx = np.where(env > 0.05 * env.max())[0]
    measured_ms = (idx.max() - idx.min()) / FS * 1e3
    assert measured_ms == pytest.approx(delay_ms, abs=0.1)


# --------------------------------------------------------------------------- #
# Doppler width — resolvable on the fast profile; ordering elsewhere.
# --------------------------------------------------------------------------- #
@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_flutter_doppler_width_matches_2sigma_convention():
    # A CW tone through the channel is broadened by the Doppler spectrum. RMS
    # bandwidth of a Gaussian PSD = its sigma; with the 2σ convention that is
    # doppler/2. Flutter (10 Hz) has ~hundreds of fades in the record so it is
    # cleanly resolved; label 10 Hz => expect RMS ≈ 5 Hz.
    profile = PROFILE_FACTORIES["flutter_10hz"].profile
    n = int(FS * 30)
    t = np.arange(n)
    x = np.cos(2 * np.pi * 1500 * t / FS)
    y = _watterson_real(profile, x, FS, seed=7)
    bb = hilbert(y) * np.exp(-2j * np.pi * 1500 * t / FS)
    f, psd = sp_signal.welch(
        bb, fs=FS, nperseg=1 << 16, return_onesided=False, detrend=False
    )
    o = np.argsort(f)
    f, psd = f[o], psd[o]
    band = np.abs(f) < 25.0
    rms = np.sqrt(np.sum(f[band] ** 2 * psd[band]) / np.sum(psd[band]))
    assert rms == pytest.approx(5.0, rel=0.15)


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_doppler_ordering_slow_below_flutter():
    # The slow profiles (0.1-1 Hz) are near the spectral-resolution floor of any
    # feasible record, so pin the *ordering* rather than a fragile absolute width:
    # a slower-Doppler profile fades more slowly (lower level-crossing rate) than
    # flutter. Measured via the tap-gain zero-crossing rate of the real envelope.
    def fade_rate(name: str) -> float:
        profile = PROFILE_FACTORIES[name].profile
        n = int(FS * 20)
        t = np.arange(n)
        x = np.cos(2 * np.pi * 1500 * t / FS)
        y = _watterson_real(profile, x, FS, seed=9)
        env = np.abs(hilbert(y) * np.exp(-2j * np.pi * 1500 * t / FS))
        env = env - np.mean(env)
        crossings = np.sum(np.abs(np.diff(np.sign(env))) > 0)
        return crossings / (n / FS)  # crossings per second

    r_good = fade_rate("ccir_good")
    r_poor = fade_rate("ccir_poor")
    r_flutter = fade_rate("flutter_10hz")
    assert r_good < r_poor < r_flutter


# --------------------------------------------------------------------------- #
# Overlays — each against its defining statistic.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("c_over_s_db", [-20.0, -6.0, 0.0, 10.0, 20.0])
def test_carrier_c_over_s_matches_request(c_over_s_db):
    rng = np.random.default_rng(0)
    audio, act = _keyed_audio(int(FS * 3), rng)
    base = make_profile("awgn4k", FS, snr4k_db=100.0, seed=1)  # ~noiseless
    ch = carrier(base, FS, c_over_s_db=c_over_s_db, freq_offset_hz=800.0, seed=2)
    tone = ch(audio)[act] - base(audio)[act]
    tone_power = float(np.mean(tone**2))
    sig_power = _active_power(audio)
    measured = 10.0 * np.log10(tone_power / sig_power)
    assert measured == pytest.approx(c_over_s_db, abs=0.1)


def test_carrier_rejects_out_of_range():
    base = make_profile("awgn4k", FS, snr4k_db=10.0)
    with pytest.raises(ValueError):
        carrier(base, FS, c_over_s_db=25.0)


@pytest.mark.parametrize(
    "crash_len_s,density_per_s",
    [(0.005, 5.0), (0.001, 20.0), (0.00025, 50.0), (0.02, 2.0)],
)
def test_qrn_impulse_duty_matches_crashlen_times_density(crash_len_s, density_per_s):
    # Defining statistic: duty cycle = crash_len_s · density_per_s. Averaged over
    # seeds to smooth the Poisson onset count; crashes are +30 dB so a low
    # threshold catches essentially every crash sample. A few % low is the
    # Gaussian crash dipping below threshold at isolated samples plus rare overlap.
    rng = np.random.default_rng(0)
    audio, act = _keyed_audio(int(FS * 10), rng)
    base = make_profile("awgn4k", FS, snr4k_db=100.0, seed=1)
    clean = base(audio)[act]
    sig_power = _active_power(audio)
    crash_sigma = np.sqrt(sig_power * 10 ** (30 / 10))
    duties = []
    for s in range(12):
        ch = qrn_impulses(
            base,
            FS,
            crash_len_s=crash_len_s,
            density_per_s=density_per_s,
            c_over_s_db=30.0,
            seed=200 + s,
        )
        extra = ch(audio)[act] - clean
        duties.append(float(np.mean(np.abs(extra) > 0.05 * crash_sigma)))
    expected = crash_len_s * density_per_s
    assert np.mean(duties) == pytest.approx(expected, rel=0.12)


def test_qrn_crash_len_clamped_to_characterised_range():
    base = make_profile("awgn4k", FS, snr4k_db=10.0)
    with pytest.raises(ValueError):
        qrn_impulses(base, FS, crash_len_s=0.1)  # 100 ms > 50 ms cap
    with pytest.raises(ValueError):
        qrn_impulses(base, FS, crash_len_s=1e-4)  # 0.1 ms < 0.25 ms floor


@pytest.mark.parametrize("offset_hz", [-150.0, -50.0, 50.0, 150.0])
def test_dial_offset_shifts_passband(offset_hz):
    # A probe tone at 1500 Hz shifts rigidly to 1500+offset.
    rng = np.random.default_rng(0)
    n = int(FS * 2)
    t = np.arange(n)
    probe = np.cos(2 * np.pi * 1500 * t / FS)
    audio = np.concatenate([np.zeros(int(FS * 0.3)), probe, np.zeros(2400)])
    act = slice(int(FS * 0.3), int(FS * 0.3) + n)
    base = make_profile("awgn4k", FS, snr4k_db=100.0, seed=1)
    out = dial_offset_hz(base, FS, offset_hz=offset_hz)(audio)[act]
    freqs = np.fft.rfftfreq(out.size, 1.0 / FS)
    peak = freqs[np.argmax(np.abs(np.fft.rfft(out)))]
    assert peak == pytest.approx(1500.0 + offset_hz, abs=2.0)


def test_dial_offset_rejects_out_of_range():
    base = make_profile("awgn4k", FS, snr4k_db=10.0)
    with pytest.raises(ValueError):
        dial_offset_hz(base, FS, offset_hz=200.0)


@pytest.mark.parametrize("ppm", [-200.0, -50.0, 50.0, 200.0])
def test_clock_ppm_length_ratio(ppm):
    rng = np.random.default_rng(0)
    audio, _ = _keyed_audio(int(FS * 2), rng)
    base = make_profile("awgn4k", FS, snr4k_db=100.0, seed=1)
    out = clock_ppm(base, FS, ppm=ppm)(audio)
    assert out.size / audio.size == pytest.approx(1.0 / (1.0 + ppm * 1e-6), rel=1e-4)


def test_clock_ppm_rejects_out_of_range():
    base = make_profile("awgn4k", FS, snr4k_db=10.0)
    with pytest.raises(ValueError):
        clock_ppm(base, FS, ppm=250.0)


# --------------------------------------------------------------------------- #
# Composition — overlays stack in order and each contributes.
# --------------------------------------------------------------------------- #
def test_compose_applies_overlays_in_order():
    rng = np.random.default_rng(0)
    audio, act = _keyed_audio(int(FS * 2), rng)
    base = make_profile("awgn4k", FS, snr4k_db=20.0, seed=1)
    stacked = compose(
        base,
        lambda ch: carrier(ch, FS, c_over_s_db=0.0, freq_offset_hz=900.0, seed=2),
        lambda ch: dial_offset_hz(ch, FS, offset_hz=50.0),
    )
    out = stacked(audio)
    # Length unchanged (no ppm); output differs from base (both overlays landed).
    assert out.size == audio.size
    assert not np.allclose(out[act], base(audio)[act])


def test_reproducible_with_seed():
    rng = np.random.default_rng(0)
    audio, _ = _keyed_audio(int(FS * 2), rng)
    a = make_profile("ccir_poor", FS, snr4k_db=6.0, seed=42)(audio)
    b = make_profile("ccir_poor", FS, snr4k_db=6.0, seed=42)(audio)
    assert np.array_equal(a, b)


def test_make_profile_advances_the_fade():
    """Two calls on one fixture are two *later* stretches of one path, not a replay.

    P1 D-4 / engineering review R11(c): ``make_profile`` captured ``seed`` in its
    closure and rebuilt the channel per call, so two noiseless calls returned
    bit-identical audio (measured ``max|diff| = 0.0``) — a retransmission saw the
    *same* fade as the frame it was repeating, which is precisely the correlation
    an ARQ harness must not assume. The channel is now built once outside the
    closure.

    The fade must also actually move: at ccir_moderate (0.5 Hz) over 1 s the two
    calls differ materially, not in the last bit.
    """
    rng = np.random.default_rng(0)
    audio, act = _keyed_audio(int(FS * 1), rng, amp=0.3)
    ch = make_profile("ccir_moderate", FS, snr4k_db=None, seed=3)
    first, second = ch(audio), ch(audio)
    assert not np.array_equal(first, second)
    rel = float(np.max(np.abs(first[act] - second[act]))) / float(
        np.max(np.abs(first[act]))
    )
    assert rel > 0.05, f"the fade barely moved between calls (max rel diff {rel:.3g})"

    # single_shot=True is the documented escape hatch: the repeatable one-off.
    one = make_profile("ccir_moderate", FS, snr4k_db=None, seed=3, single_shot=True)
    assert np.array_equal(one(audio), one(audio))


def test_reproducible_with_seed_across_fixture_instances():
    """Two fixtures built with the same seed still track each other call for call.

    Continuity must not cost reproducibility: the campaign's common-random-numbers
    pairing depends on two separately built channels at the same seed producing
    the same realisation in the same call order.
    """
    rng = np.random.default_rng(0)
    audio, _ = _keyed_audio(int(FS * 1), rng, amp=0.3)
    a = make_profile("ccir_poor", FS, snr4k_db=6.0, seed=42)
    b = make_profile("ccir_poor", FS, snr4k_db=6.0, seed=42)
    assert np.array_equal(a(audio), b(audio))
    assert np.array_equal(a(audio), b(audio))   # ...and again, one call later
