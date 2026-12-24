"""Tests for the gap-method SNR@4kHz estimator."""

from __future__ import annotations

import numpy as np
import pytest

from modem.snr import SNR_MIN_GAP_S, estimate_snr4k_db


@pytest.mark.parametrize("snr4k_db", [0.0, 6.0, 12.0])
def test_recovers_injected_snr4k(snr4k_db):
    # Build audio with a known band-limited-ish signal power and full-band AWGN
    # at a target SNR@4kHz, then check the estimator inverts the calibration.
    fs = 48000.0
    rng = np.random.default_rng(0)
    n = 400_000
    # "Signal": a tone burst (deterministic power S) in the second half.
    t = np.arange(n)
    burst = np.zeros(n)
    burst[n // 2 :] = np.sqrt(2.0) * np.cos(2 * np.pi * 1500 * t[n // 2 :] / fs)
    s = 1.0  # mean-square of the unit-amplitude-RMS tone
    sigma2 = (s / 10 ** (snr4k_db / 10)) * (fs / 2.0) / 4000.0
    audio = burst + np.sqrt(sigma2) * rng.standard_normal(n)
    est = estimate_snr4k_db(
        audio, slice(1000, n // 2 - 1000), slice(n // 2 + 1000, n - 1000), fs
    )
    assert est == pytest.approx(snr4k_db, abs=0.3)


def test_no_signal_returns_neg_inf():
    fs = 48000.0
    rng = np.random.default_rng(1)
    audio = rng.standard_normal(20000)  # noise everywhere, no burst
    est = estimate_snr4k_db(audio, slice(0, 10000), slice(10000, 20000), fs)
    assert est == float("-inf")


# --------------------------------------------------------------------------- #
# P2 2.11 — the noise-bandwidth convention: N0·ref_bw, not σ²·ref_bw/(fs/2).
#
# The flat form assumes the gap's noise is white to Nyquist. It is, on the AWGN
# bench — which is why every simulated number in RESULTS.md is unaffected — and it is
# not on any real capture in this repo: +9.5 dB high through a modelled SSB receive
# filter on the flown PHY at fs 48000, and −2.7 dB LOW on the repo's own Digirig card
# gaps, whose floor is coloured rather than white. `snr_q` is the sole input to
# `AdaptiveLink._rung_for` on air, so the error is a rung-selection error: measured,
# 1–2 rungs high above +10 dB@4k and 9–10 rungs high below +2 dB@4k.
# --------------------------------------------------------------------------- #
_FS = 48000.0
_N = 400_000
_NOISE = slice(1000, _N // 2 - 1000)
_SIGNAL = slice(_N // 2 + 1000, _N - 1000)


def _synthetic(snr4k_db: float, seed: int = 1) -> np.ndarray:
    """The `test_recovers_injected_snr4k` recording: a 1500 Hz tone burst in AWGN."""
    rng = np.random.default_rng(seed)
    t = np.arange(_N)
    burst = np.zeros(_N)
    burst[_N // 2:] = np.sqrt(2.0) * np.cos(2 * np.pi * 1500 * t[_N // 2:] / _FS)
    sigma2 = (1.0 / 10 ** (snr4k_db / 10)) * (_FS / 2.0) / 4000.0
    return burst + np.sqrt(sigma2) * rng.standard_normal(_N)


def _ssb(audio: np.ndarray, lo: float, hi: float, order: int) -> np.ndarray:
    """A modelled SSB receive filter: zero-phase Butterworth bandpass, SOS (stable at order 8).

    Zero-phase so the burst's timing is untouched and only the noise *shape* changes; the tone
    sits at 1500 Hz, inside every width tested, so the injected SNR@4k remains the truth (the
    filter removes out-of-band noise power, which the convention never counted).
    """
    from scipy.signal import butter, sosfiltfilt
    sos = butter(order, [lo / (_FS / 2), hi / (_FS / 2)], btype="band", output="sos")
    return sosfiltfilt(sos, audio)


@pytest.mark.parametrize("snr4k_db", [0.0, 6.0, 12.0])
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_in_band_psd_matches_the_flat_formula_on_white_noise(snr4k_db, seed):
    """THE NO-REGRESSION PIN for every simulated number in `docs/RESULTS.md`.

    On white-to-Nyquist noise the mean one-sided PSD over any band *is* σ²/(fs/2), so measuring
    N0 tests the assumption rather than replacing it. Because the in-band value is only believed
    when it disagrees by more than its own sampling spread can explain (4σ), a white gap returns
    the flat number **bit-identically** — not "within 0.1 dB". No sim gate, curve or acceptance
    row can move, because the bench's AWGN is generated white. Exact equality is the right pin:
    a `pytest.approx` here would quietly tolerate the drift it exists to forbid.
    """
    audio = _synthetic(snr4k_db, seed=seed)
    flat = estimate_snr4k_db(audio, _NOISE, _SIGNAL, _FS)
    in_band = estimate_snr4k_db(audio, _NOISE, _SIGNAL, _FS, noise_band_hz=(300.0, 2700.0))
    assert in_band == flat, (
        f"the in-band form moved a white-noise reading by {in_band - flat:+.3f} dB — every "
        f"simulated SNR in RESULTS.md rests on the two being the same number here")


@pytest.mark.parametrize("order", [4, 6, 8])
def test_ssb_filtered_noise_biases_the_flat_formula_by_the_predicted_amount(order):
    """The defect, pinned WITH its operating point: fs 48000, a 300–2700 Hz SSB filter.

    Closed form: confining the noise to a band B while still dividing by fs/2 under-states N0 by
    10·log10((fs/2)/B) = 10·log10(24000/2400) = **+10.0 dB**. Measured here at +10.3…+10.5 dB
    (the excess is the filter's own skirts), and +9.5 dB on the flown PHY through the same
    modelled filter (`RungLink(8)`/`RungLink(0)` via `make_hf_channel`, rungs 0 and 3, −2…+10
    dB@4k), which is the operative Stage-2 figure because the station flies the nine 48 kHz
    coherent rungs. At fs 4000 the same closed form gives ≈+1 dB, so the robust family is nearly
    immune — the bias is an fs=48000 problem.

    This test pins the DEFECT, not the fix: it asserts the uncorrected estimator is wrong, so it
    fails loudly if anyone ever changes the fallback path.
    """
    for true_db in (0.0, 6.0, 12.0):
        audio = _ssb(_synthetic(true_db), 300.0, 2700.0, order)
        flat = estimate_snr4k_db(audio, _NOISE, _SIGNAL, _FS)
        assert 9.0 <= flat - true_db <= 10.5, (
            f"Butterworth-{order} 300–2700 Hz at true {true_db:g} dB@4k: the flat formula read "
            f"{flat:.2f} dB ({flat - true_db:+.2f}) — outside the predicted +9.0…+10.5 dB band")


@pytest.mark.parametrize("order", [4, 6, 8])
@pytest.mark.parametrize("width_khz,lo,hi", [(2.1, 450.0, 2550.0),
                                             (2.4, 300.0, 2700.0),
                                             (2.8, 100.0, 2900.0)])
def test_in_band_psd_removes_the_ssb_filter_bias(width_khz, lo, hi, order):
    """Measuring N0 in the waveform's own band removes ~10 dB of filter bias, shape-insensitively.

    The band passed is always the WAVEFORM's −3 dB band (300–2700 Hz — for an RRC
    ``|H(1/2T)| = 1/√2`` at every roll-off, so the −3 dB bandwidth *is* the symbol rate), never
    the receive filter's, because that is what the call sites know. The residual therefore
    depends on how the operator's filter sits against it, and the tolerance below is the measured
    value at each geometry rather than one number pretending to cover all three:

    ==========  =========================================  ==================
    filter      geometry                                   residual (order 4/6/8)
    ==========  =========================================  ==================
    2.8 kHz     wider than the band — band is all passband  +0.40 / +0.24 / +0.15
    2.4 kHz     edges coincide — the −3 dB bins are in it   +0.61 / +0.43 / +0.33
    2.1 kHz     NARROWER — the band includes the skirts     +1.12 / +0.96 / +0.87
    ==========  =========================================  ==================

    All three are an order of magnitude better than the +9.6…+11.1 dB the flat form reads on the
    same audio, which is the assertion that matters and is checked here too. The sign is always
    optimistic when the filter is narrower than the waveform, which is the direction a rate
    controller should not be — the reason the runbook's calibration step measures the residual on
    the actual rig rather than trusting this model (field_campaign_v03.md §"Calibration first").
    """
    tol = 0.5 if width_khz >= 2.8 else (0.7 if width_khz >= 2.4 else 1.2)
    for true_db in (0.0, 6.0, 12.0):
        audio = _ssb(_synthetic(true_db), lo, hi, order)
        flat = estimate_snr4k_db(audio, _NOISE, _SIGNAL, _FS)
        corrected = estimate_snr4k_db(audio, _NOISE, _SIGNAL, _FS,
                                      noise_band_hz=(300.0, 2700.0))
        assert abs(corrected - true_db) <= tol, (
            f"{width_khz} kHz Butterworth-{order} at true {true_db:g} dB@4k: corrected read "
            f"{corrected:.2f} dB ({corrected - true_db:+.2f}), past the {tol:g} dB tolerance")
        assert abs(flat - true_db) - abs(corrected - true_db) >= 8.5, (
            f"the correction bought only {abs(flat - true_db) - abs(corrected - true_db):.2f} dB "
            f"here (flat {flat:.2f}, corrected {corrected:.2f}, true {true_db:g})")


def test_short_gap_falls_back_to_the_flat_formula():
    """A gap too short for a PSD estimate degrades to the status quo, never to noise.

    Measured sensitivity (Butterworth-6, true +6 dB@4k, 8 seeds): the residual's 10–90 spread is
    0.26–0.27 dB for gaps ≥ 0.20 s, 0.61–0.70 dB at 0.05–0.10 s and 1.33 dB at 0.01–0.02 s. Below
    `SNR_MIN_GAP_S` the in-band estimate is worse than the bias it removes, so the estimator
    returns the flat number **exactly** — bit-identical, not merely close. The transmit bracket
    gives 0.30 s (`arq/phy.py` LEAD_SILENCE_S), so no shipped caller is on this path.
    """
    audio = _synthetic(6.0)
    short = slice(1000, 1000 + int(0.02 * _FS))          # 0.02 s, well under SNR_MIN_GAP_S
    assert (short.stop - short.start) < SNR_MIN_GAP_S * _FS
    flat = estimate_snr4k_db(audio, short, _SIGNAL, _FS)
    fallen_back = estimate_snr4k_db(audio, short, _SIGNAL, _FS, noise_band_hz=(300.0, 2700.0))
    assert fallen_back == flat, "a sub-minimum gap must return the flat formula's exact value"


def test_a_band_too_narrow_to_resolve_falls_back_to_the_flat_formula():
    """A band spanning fewer than four PSD bins is not an estimate; it falls back too.

    The other degradation path: with a long gap the Welch bins are ~23 Hz wide, so a caller that
    hands in a band of a few tens of Hz would be averaging two or three chi-squared-distributed
    bins. The guard is the same shape as the short-gap one — return the documented fallback, not
    a number with an unbounded spread.
    """
    audio = _synthetic(6.0)
    # A 0.06 s gap (just over SNR_MIN_GAP_S) gives nperseg 256 → 187.5 Hz bins, so a 200 Hz band
    # is two bins: an average of two chi-squared-2 draws, not a PSD estimate.
    gap = slice(1000, 1000 + int(0.06 * _FS))
    flat = estimate_snr4k_db(audio, gap, _SIGNAL, _FS)
    narrow = estimate_snr4k_db(audio, gap, _SIGNAL, _FS, noise_band_hz=(1400.0, 1600.0))
    assert narrow == flat, "an unresolvable band must return the flat formula's exact value"
    # ...and the guard really is the band width, not the gap: the SAME gap with a resolvable band
    # over demonstrably shaped noise does correct.
    shaped = _ssb(audio, 300.0, 2700.0, 6)
    flat_shaped = estimate_snr4k_db(shaped, gap, _SIGNAL, _FS)
    wide = estimate_snr4k_db(shaped, gap, _SIGNAL, _FS, noise_band_hz=(300.0, 2700.0))
    assert wide < flat_shaped - 8.0, (
        f"a resolvable band over filtered noise must correct: {wide:.2f} vs flat "
        f"{flat_shaped:.2f} on the same {gap.stop - gap.start} sample gap")


def test_reference_bandwidth_is_the_one_channel_sim_uses():
    """`modem.snr.PACTOR4_REF_BW` duplicates `channel_sim.awgn.PACTOR4_REF_BW` because `modem`
    may not import `channel_sim` (one-directional deps). C8's LLR scale depends on the modem
    copy; the SNR@4k labels on every sweep depend on the channel_sim copy. They must agree."""
    from channel_sim.awgn import PACTOR4_REF_BW as ref_channel
    from modem.snr import PACTOR4_REF_BW as ref_modem
    assert ref_modem == ref_channel == 4000.0
