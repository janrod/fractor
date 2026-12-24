"""Numerical tests for the active leg's channel extraction (PRD §3, §7.3).

Every assertion is against a channel this file **built**, so the truth is known
rather than plausible. That matters more here than usual: this module is the
instrument that will turn radio day's recordings into the delay-spread answer,
and a confidently wrong delay spread would settle the rate-controller ceiling
question in the wrong direction with no symptom.

The reference fading generator is `channel_sim.watterson.gaussian_doppler_process`,
whose own docstring records its validation against the closed forms — so these
tests are the other half of the round trip the repo requires: the model and the
implementation asserting against each other (CLAUDE.md, measurement discipline).

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest modem/tests/test_wideband_channel.py -o addopts=
"""
import numpy as np
import pytest

from channel_sim.watterson import gaussian_doppler_process
from modem.passband import PassbandModem
from modem.wideband_channel import (
    DEFAULT_HOP_SYMBOLS,
    align_known_signal,
    DEFAULT_WINDOW_SYMBOLS,
    delay_spread_floor_s,
    estimate_h_tau_t,
    measure_wideband_channel,
    power_delay_profile,
    rms_delay_spread_s,
    scattering_function,
    symbols_from_recording,
    to_complex_baseband,
)

SYMBOL_RATE = 2400.0
T = 1.0 / SYMBOL_RATE


def bpsk(n: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return (2 * rng.integers(0, 2, n) - 1).astype(complex)


def apply_taps(tx: np.ndarray, gains: dict[int, np.ndarray]) -> np.ndarray:
    """Push symbols through a time-varying tap set: r[n] = Σ g_l[n]·t[n−l]."""
    r = np.zeros(tx.size, dtype=complex)
    for lag, g in gains.items():
        r[lag:] += g[lag:] * tx[: tx.size - lag]
    return r


# --- the delay-spread floor: the control, before any measurement ----------- #


def test_the_delay_spread_floor_is_a_property_of_the_pulse_not_the_window():
    """It must not move with tap count, or it is measuring the truncation.

    The first version sampled taps only from the pulse peak forward, truncating
    the pre-cursor, and read 452 µs at 8 taps against 188 µs at 12 — a window
    artifact wearing the costume of a physical floor.
    """
    floors = [delay_spread_floor_s(SYMBOL_RATE, L) for L in (6, 8, 12, 16, 24)]
    assert max(floors) - min(floors) < 1e-9, f"floor moved with tap count: {floors}"


def test_the_floor_is_near_the_half_symbol_split_and_below_the_cases_that_matter():
    """A half-symbol path splits between two taps: RMS ≈ T/2 = 208 µs.

    And the floor must sit well below the two delay spreads this campaign exists
    to tell apart — 0.5 ms and 2 ms — or the active leg cannot answer the
    question it was built for (`measured_surface_2026-09-19.md`).
    """
    floor = delay_spread_floor_s(SYMBOL_RATE, 12)
    assert 0.5 * T < floor < 0.8 * T
    assert 0.0005 / floor > 1.8, "0.5 ms is not distinguishable from the floor"
    assert 0.0020 / floor > 5.0, "2 ms is not comfortably above the floor"


def test_a_flat_channel_measures_at_or_below_the_floor():
    """The claim the floor licenses: no multipath in, nothing above it out."""
    tx = bpsk(6000, 3)
    g = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.5,
                                 rng=np.random.default_rng(1))
    rx = apply_taps(tx, {0: g})
    ch = measure_wideband_channel(rx, tx, SYMBOL_RATE, n_taps=12)
    assert ch.rms_delay_spread_s is None or ch.rms_delay_spread_s <= ch.delay_spread_floor_s


# --- h(tau, t): recover a channel we built -------------------------------- #


def test_the_power_delay_profile_finds_the_taps_that_were_transmitted():
    """Two paths at 0 and 2 symbols, 6 dB apart — both position and level."""
    tx = bpsk(9000, 5)
    rng = np.random.default_rng(7)
    g0 = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.4, rng=rng)
    g2 = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.4, rng=rng) * 10 ** (-6 / 20)
    rx = apply_taps(tx, {0: g0, 2: g2})

    ch = measure_wideband_channel(rx, tx, SYMBOL_RATE, n_taps=12)
    p = ch.tap_power / ch.tap_power.max()

    # Against the REALISED powers, not the nominal ones. A finite Rayleigh
    # realisation holding ~12 independent fades has a mean power that scatters
    # by ~1/sqrt(12) = 29%, so the nominal -6 dB is not the truth of *this*
    # draw -- comparing to it tests the generator's luck, not the estimator.
    truth = np.mean(np.abs(g2) ** 2) / np.mean(np.abs(g0) ** 2)
    assert np.argmax(p) == 0
    assert p[2] == pytest.approx(truth, rel=0.20), "second path level"
    for empty in (1, 3, 4, 5):
        assert p[empty] < 0.05, f"tap {empty} should be empty, got {p[empty]:.3f}"


def test_rms_delay_spread_matches_the_two_path_geometry():
    """Two taps at 0 and D·T: the RMS spread is the power-weighted second moment.

    Computed from the **realised** tap powers rather than from `D·T/2`, which is
    only the answer for exactly equal taps; a finite fading realisation is never
    exactly equal, and asserting the idealised value would test the generator's
    luck rather than the estimator.
    """
    tx = bpsk(12000, 11)
    rng = np.random.default_rng(13)
    for lag in (1, 2, 4):
        g0 = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.3, rng=rng)
        gl = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.3, rng=rng)
        rx = apply_taps(tx, {0: g0, lag: gl})
        ch = measure_wideband_channel(rx, tx, SYMBOL_RATE, n_taps=12)

        p0, pl = np.mean(np.abs(g0) ** 2), np.mean(np.abs(gl) ** 2)
        mean_tau = pl * lag * T / (p0 + pl)
        expected = np.sqrt((p0 * mean_tau ** 2
                            + pl * (lag * T - mean_tau) ** 2) / (p0 + pl))
        assert ch.rms_delay_spread_s == pytest.approx(expected, rel=0.20), (
            f"lag {lag}: got {ch.rms_delay_spread_s * 1e6:.0f} µs, "
            f"expected {expected * 1e6:.0f} µs")


def test_per_tap_doppler_recovers_a_different_spread_on_each_path():
    """The measurement a carrier structurally cannot make.

    One tone is one unresolved tap, so the passive leg's "single Doppler mode"
    null said nothing about whether two *hops* differ. Here they are built to
    differ and must come back apart.
    """
    tx = bpsk(60000, 17)
    rng = np.random.default_rng(19)
    g0 = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.4, rng=rng)
    g3 = gaussian_doppler_process(tx.size, SYMBOL_RATE, 1.6, rng=rng)
    rx = apply_taps(tx, {0: g0, 3: g3})

    ch = measure_wideband_channel(rx, tx, SYMBOL_RATE, n_taps=12)
    assert ch.tap_doppler_spread_hz[0] == pytest.approx(0.4, rel=0.45)
    assert ch.tap_doppler_spread_hz[3] == pytest.approx(1.6, rel=0.45)
    assert ch.tap_doppler_spread_hz[3] > 2.0 * ch.tap_doppler_spread_hz[0]


def test_differential_doppler_shift_is_recovered_between_taps():
    """Two hops with different bulk shifts fit no single CFO correction.

    That is the row that would actually hurt the receiver, and the one the
    passive leg could not test.
    """
    tx = bpsk(60000, 23)
    rng = np.random.default_rng(29)
    g0 = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.3,
                                  doppler_shift_hz=-1.0, rng=rng)
    g2 = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.3,
                                  doppler_shift_hz=+1.5, rng=rng)
    rx = apply_taps(tx, {0: g0, 2: g2})

    ch = measure_wideband_channel(rx, tx, SYMBOL_RATE, n_taps=12)
    assert ch.tap_doppler_shift_hz[0] == pytest.approx(-1.0, abs=0.35)
    assert ch.tap_doppler_shift_hz[2] == pytest.approx(+1.5, abs=0.35)
    assert ch.differential_doppler_hz == pytest.approx(2.5, abs=0.5)


def test_a_flat_channel_reports_no_differential_doppler():
    """The null must come back null, or the positive result above means nothing."""
    tx = bpsk(40000, 31)
    g = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.5, doppler_shift_hz=0.8,
                                 rng=np.random.default_rng(37))
    ch = measure_wideband_channel(tx * 0 + apply_taps(tx, {0: g}), tx,
                                  SYMBOL_RATE, n_taps=12)
    diff = ch.differential_doppler_hz
    assert diff is None or diff < 0.4


# --- the scattering function ---------------------------------------------- #


def test_the_scattering_function_puts_each_tap_at_its_own_doppler():
    """S(τ, ν) is the deliverable; its peaks must land where the paths were built."""
    tx = bpsk(60000, 41)
    rng = np.random.default_rng(43)
    g0 = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.3,
                                  doppler_shift_hz=-2.0, rng=rng)
    g2 = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.3,
                                  doppler_shift_hz=+2.0, rng=rng)
    rx = apply_taps(tx, {0: g0, 2: g2})

    h, _t, rate = estimate_h_tau_t(rx, tx, 8, SYMBOL_RATE)
    S, nu = scattering_function(h, rate)
    assert S.shape[0] == 8 and nu.size == S.shape[1]
    assert nu[int(np.argmax(S[0]))] == pytest.approx(-2.0, abs=0.6)
    assert nu[int(np.argmax(S[2]))] == pytest.approx(+2.0, abs=0.6)


# --- the end-to-end path, through real pulse shaping and real audio -------- #


def test_extraction_survives_the_whole_passband_chain():
    """Symbols -> RRC -> audio -> channel -> audio -> matched filter -> extraction.

    The symbol-domain tests above validate the estimator; this validates the
    *pipeline*, including the pulse shaping that manufactures apparent delay
    spread and is the reason `delay_spread_floor_s` exists.
    """
    pm = PassbandModem(symbol_rate=SYMBOL_RATE)
    n = 12000
    tx = bpsk(n, 47)
    audio = pm.to_audio(tx)

    # A two-ray channel applied in the AUDIO domain at an integer symbol delay,
    # so the truth is unambiguous when read back at symbol spacing.
    lag_symbols = 3
    d = lag_symbols * pm.sps
    rng = np.random.default_rng(53)
    g0 = gaussian_doppler_process(audio.size, pm.audio_fs, 0.5, rng=rng)
    g1 = gaussian_doppler_process(audio.size, pm.audio_fs, 0.5, rng=rng)
    faded = np.real(audio * g0)
    faded[d:] += np.real(audio[: audio.size - d] * g1[d:])

    rx = pm.from_audio(faded, n)
    ch = measure_wideband_channel(rx, tx, SYMBOL_RATE, n_taps=12)

    p = ch.tap_power / ch.tap_power.max()
    assert p[0] > 0.4 and p[lag_symbols] > 0.4, f"PDP lost a path: {p[:6].round(3)}"
    expected = lag_symbols * T / 2.0
    assert ch.rms_delay_spread_s == pytest.approx(expected, rel=0.35)
    assert ch.rms_delay_spread_s > ch.delay_spread_floor_s


# --- the guards ------------------------------------------------------------ #


def test_noise_taps_are_excluded_from_the_delay_spread():
    """Without a threshold, the receiver's own noise reads as delay spread.

    Every tap carries noise; over twelve taps that alone produces a confident
    several-hundred-µs figure from a channel with one path in it.
    """
    tau = np.arange(12) / SYMBOL_RATE
    # A single path with a noise floor 13 dB down — low enough to be obviously
    # noise, high enough that eleven taps of it carry real weight in a
    # power-weighted moment.
    pdp = np.full(12, 0.05)
    pdp[0] = 1.0
    assert rms_delay_spread_s(pdp, tau, threshold=0.10) is None
    unguarded = rms_delay_spread_s(pdp, tau, threshold=0.0)
    assert unguarded > delay_spread_floor_s(SYMBOL_RATE, 12), (
        f"noise-only spread {unguarded * 1e6:.0f} µs did not clear the floor — "
        f"the threshold would be guarding nothing")


def test_an_unresolvable_tap_doppler_reads_as_unknown_not_as_a_number():
    """The passive leg's guard, applied per tap.

    A tap that is mostly noise decorrelates in one sample and reports a spread
    comparable to the band that measured it. `CarrierChannel` already forbids an
    unknown reading as a number; the same rule holds here.
    """
    tx = bpsk(20000, 59)
    rng = np.random.default_rng(61)
    g0 = gaussian_doppler_process(tx.size, SYMBOL_RATE, 0.4, rng=rng)
    rx = apply_taps(tx, {0: g0})
    rx = rx + (rng.standard_normal(rx.size) + 1j * rng.standard_normal(rx.size)) * 3.0

    ch = measure_wideband_channel(rx, tx, SYMBOL_RATE, n_taps=12)
    spreads = ch.tap_doppler_spread_hz
    finite = spreads[np.isfinite(spreads)]
    assert np.all(finite <= ch.h_rate_hz / 10.0 + 1e-9), (
        "a spread past the resolvable limit was reported as a measurement")


def test_window_labels_are_centres_so_the_shift_is_not_biased():
    """Labelling a window by its start biases every Doppler shift by half a window."""
    tx = bpsk(4000, 67)
    h, times, rate = estimate_h_tau_t(tx, tx, 4, SYMBOL_RATE)
    assert times[0] == pytest.approx(DEFAULT_WINDOW_SYMBOLS / 2.0 / SYMBOL_RATE)
    assert np.diff(times) == pytest.approx(DEFAULT_HOP_SYMBOLS / SYMBOL_RATE)
    assert rate == pytest.approx(SYMBOL_RATE / DEFAULT_HOP_SYMBOLS)
    assert h.shape == (times.size, 4)


def test_it_refuses_an_ill_posed_request():
    tx = bpsk(500, 71)
    with pytest.raises(ValueError):
        estimate_h_tau_t(tx[:10], tx[:10], 4, SYMBOL_RATE)      # shorter than a window
    with pytest.raises(ValueError):
        estimate_h_tau_t(tx, tx, 200, SYMBOL_RATE)              # taps >= window
    with pytest.raises(ValueError):
        estimate_h_tau_t(tx, tx, 4, 0.0)                        # no symbol rate
    with pytest.raises(ValueError):
        power_delay_profile(np.zeros(10))                       # not 2-D


# --- the front end: a receiver's IQ recording -> aligned symbols ----------- #
#
# The receivers are public KiwiSDRs recording complex baseband around a dial
# frequency. These tests synthesise that recording — our real transmitted audio,
# placed at an offset, delayed, frequency-shifted and buried in noise — and
# require the channel to come back out of the far end.


def _kiwi_like(tx_audio, pm, *, fs_iq=12000.0, offset_hz=1500.0, delay_s=0.31,
               cfo_hz=11.3, snr_db=25.0, taps=None, seed=101):
    """A recording as a KiwiSDR would have made it, from our transmitted audio.

    Returns complex baseband at ``fs_iq`` with our signal at ``offset_hz``, the
    way an SSB transmission at dial+1500 Hz appears in a Kiwi's IQ.
    """
    rng = np.random.default_rng(seed)
    bb = to_complex_baseband(tx_audio, pm.audio_fs, pm.carrier_hz,
                             bw_hz=pm.symbol_rate * (1 + pm.rolloff) * 1.1)
    if taps:                                     # {lag_in_symbols: gain process}
        out = np.zeros(bb.size, dtype=complex)
        for lag, g in taps.items():
            d = lag * pm.sps
            out[d:] += bb[: bb.size - d] * g[d:]
        bb = out
    dec = int(round(pm.audio_fs / fs_iq))
    bb = bb[::dec]                               # 48k -> 12k, already band-limited
    t = np.arange(bb.size) / fs_iq
    bb = bb * np.exp(2j * np.pi * (offset_hz + cfo_hz) * t)
    lead = int(round(delay_s * fs_iq))
    rec = np.zeros(lead + bb.size + lead // 2, dtype=complex)
    rec[lead:lead + bb.size] = bb
    p = np.mean(np.abs(bb) ** 2)
    n = np.sqrt(p / 10 ** (snr_db / 10) / 2) * (
        rng.standard_normal(rec.size) + 1j * rng.standard_normal(rec.size))
    return rec + n, fs_iq


def test_alignment_recovers_the_delay_and_the_frequency_offset():
    """Both, from a recording with neither annotated — the radio-day starting point."""
    pm = PassbandModem(symbol_rate=SYMBOL_RATE)
    tx = bpsk(4000, 73)
    audio = pm.to_audio(tx)
    delay_s, cfo = 0.31, 11.3
    rec, fs_iq = _kiwi_like(audio, pm, delay_s=delay_s, cfo_hz=cfo)

    # The known reference, in the same representation as the recording.
    ref = to_complex_baseband(audio, pm.audio_fs, pm.carrier_hz,
                              bw_hz=pm.symbol_rate * 1.35 * 1.1)
    dec = int(round(pm.audio_fs / fs_iq))
    ref = ref[::dec] * np.exp(2j * np.pi * 1500.0 * np.arange(ref[::dec].size) / fs_iq)

    lag, cfo_hat, peak = align_known_signal(rec, ref, fs_iq)
    assert lag == pytest.approx(delay_s * fs_iq, abs=2), f"lag {lag}"
    assert cfo_hat == pytest.approx(cfo, abs=1.0), f"cfo {cfo_hat}"
    assert peak > 0.5, f"correlation peak {peak:.3f} — alignment is not trustworthy"


def test_alignment_reports_a_low_peak_when_the_signal_is_absent():
    """The gate a caller must check before believing anything downstream.

    A session keyed into a dead band, or a receiver that dropped, must not
    produce a confident channel estimate of its own noise.
    """
    pm = PassbandModem(symbol_rate=SYMBOL_RATE)
    tx = bpsk(4000, 79)
    ref = to_complex_baseband(pm.to_audio(tx), pm.audio_fs, pm.carrier_hz,
                              bw_hz=pm.symbol_rate * 1.35 * 1.1)[::4]
    rng = np.random.default_rng(83)
    noise = (rng.standard_normal(ref.size * 3)
             + 1j * rng.standard_normal(ref.size * 3))
    _lag, _cfo, peak = align_known_signal(noise, ref, 12000.0)
    assert peak < 0.2, f"pure noise correlated at {peak:.3f}"


def test_the_whole_chain_recovers_a_two_path_channel_from_a_simulated_recording():
    """End to end: our audio -> a Kiwi-like IQ recording -> h(τ, t) -> delay spread.

    This is the radio-day pipeline with the radio replaced by a channel we built,
    and it is the test that says the extraction is usable rather than merely
    correct on clean symbols.
    """
    pm = PassbandModem(symbol_rate=SYMBOL_RATE)
    n = 9000
    tx = bpsk(n, 89)
    audio = pm.to_audio(tx)

    lag_symbols = 3
    rng = np.random.default_rng(97)
    g0 = gaussian_doppler_process(audio.size, pm.audio_fs, 0.5, rng=rng)
    g1 = gaussian_doppler_process(audio.size, pm.audio_fs, 0.5, rng=rng)
    rec, fs_iq = _kiwi_like(audio, pm, delay_s=0.2, cfo_hz=-7.4, snr_db=30.0,
                            taps={0: g0, lag_symbols: g1})

    ref_bb = to_complex_baseband(audio, pm.audio_fs, pm.carrier_hz,
                                 bw_hz=pm.symbol_rate * 1.35 * 1.1)
    dec = int(round(pm.audio_fs / fs_iq))
    ref = ref_bb[::dec]
    ref = ref * np.exp(2j * np.pi * 1500.0 * np.arange(ref.size) / fs_iq)

    lag, cfo_hat, peak = align_known_signal(rec, ref, fs_iq)
    assert peak > 0.3

    # De-rotate to baseband at the known offset, then hand to the extractor.
    t = np.arange(rec.size) / fs_iq
    base = rec * np.exp(-2j * np.pi * 1500.0 * t)
    rx_sym = symbols_from_recording(base, fs_iq, n - 40, SYMBOL_RATE, lag, cfo_hat)
    ch = measure_wideband_channel(rx_sym, tx[: rx_sym.size], SYMBOL_RATE, n_taps=12)

    p = ch.tap_power / ch.tap_power.max()
    assert p[0] > 0.3 and p[lag_symbols] > 0.3, f"PDP lost a path: {p[:6].round(3)}"
    assert ch.rms_delay_spread_s > ch.delay_spread_floor_s
    assert ch.rms_delay_spread_s == pytest.approx(lag_symbols * T / 2.0, rel=0.40)


def test_symbols_from_recording_refuses_a_short_or_misaligned_record():
    rng = np.random.default_rng(103)
    rec = rng.standard_normal(5000) + 1j * rng.standard_normal(5000)
    with pytest.raises(ValueError):
        symbols_from_recording(rec, 12000.0, 4000, SYMBOL_RATE, 0, 0.0)   # too short
    with pytest.raises(ValueError):
        symbols_from_recording(rec, 12000.0, 100, SYMBOL_RATE, -5, 0.0)   # bad lag
    with pytest.raises(ValueError):
        symbols_from_recording(rec, 11999.0, 100, SYMBOL_RATE, 0, 0.0)    # not a multiple
