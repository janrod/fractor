"""In-burst N0 for the robust (split-baud) family, checked against known truth.

`modem.snr.fsk_inburst_snr4k` measures the SNR@4k inside a non-coherent M-FSK payload whose tones are
known (the decoded frame, re-encoded). Every test here synthesises audio with each ladder rung's own
modulator at an exactly known SNR@4k -- real white Gaussian noise of per-sample variance
``(fs/2) / 4000 / 10^(snr/10)`` against unit signal power, the 4 kHz calibration of
`radio.tnc.make_hf_channel` -- and checks the estimate against that truth, the closed-form spread,
and the two failure modes the design names: tone leakage and sync offsets. Evidence class: sim.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy.signal import butter, sosfilt

from arq.phy import RungLink
from modem.snr import (INBURST_CFO_STEP_BAUD, PACTOR4_REF_BW, fsk_inburst_snr4k)


def _fsk(rung: int):
    rl = RungLink(rung)
    return rl.ota.fsk


def _synth(fsk, n_sym: int, snr4k_db: float, rng, *, tau: int = 0, cfo_hz: float = 0.0,
           colour=None):
    """``(audio, nominal start, tones, sigma^2)``. The payload truly starts ``tau`` samples after the
    nominal start handed to the estimator, and carries a residual CFO of ``cfo_hz``."""
    bits = rng.integers(0, 2, n_sym * fsk.bits_per_symbol)
    tones = fsk.symbol_indices(bits)
    t = np.arange(n_sym * fsk.sps)
    s = np.sqrt(2.0) * np.real(fsk.modulate(bits) * np.exp(2j * np.pi * cfo_hz * t / fsk.fs))
    pad = 2 * fsk.sps
    x = np.concatenate([np.zeros(pad + max(tau, 0)), s, np.zeros(pad + max(-tau, 0))])
    sigma2 = (fsk.fs / 2.0) / PACTOR4_REF_BW / 10 ** (snr4k_db / 10.0)
    w = rng.normal(0.0, np.sqrt(sigma2), x.size)
    if colour is not None:
        w = colour(w)
    return x + w, pad + max(-tau, 0), tones, sigma2


def _timing_slack(fsk) -> int:
    """Timing the search may miss by at deep SNR: 3 % of a symbol (2 samples on rungs 4/5).

    Rung 6 since its P9 re-point (2026-10-02) is the exception, recorded rather than averaged in:
    208 payload symbols of 564 samples, against rung 5's 936 of 80, give the raw argmax far fewer
    symbols to settle on, and it wanders up to 23 samples (4.1 %) at -20.0 and -22.5 dB@4k over 24
    seeds while the estimate still meets the closed-form mean and spread below. 4.5 % covers it.
    Rung 5 since its 2026-10-11 re-point is the same case (78 payload symbols of 480 samples): 15
    samples (3.1 %) on one seed of 24 at -17 dB@4k.
    """
    frac = 0.045 if fsk.sps in (480, 564) else 0.03
    return max(2, int(round(frac * fsk.sps)))


def _estimate(fsk, audio, start, tones):
    return fsk_inburst_snr4k(audio, start, tones, sps=fsk.sps, tone_hz=fsk.tone_hz,
                             audio_fs=fsk.fs)


def _predicted_spread_db(snr4k_db: float, fsk, n_sym: int) -> float:
    """Closed-form spread of the estimate (delta method, known tones, no offsets).

    In units of the per-dimension noise energy Nd: the occupied pair of a symbol holds a noncentral
    chi-square with 2 degrees of freedom, mean S + 2, variance 4 + 4S, where S = 2 Es/N0; the
    2M-2 other dimensions hold chi-square noise, variance 2 each. The estimate is
    r = (mean pair - 2 nd) / (2 nd).
    """
    es_n0 = 10 ** (snr4k_db / 10.0) * PACTOR4_REF_BW / fsk.effective_baud
    s = 2.0 * es_n0
    var_nd = 2.0 / (n_sym * (2 * fsk.m - 2))
    var_a = (4.0 + 4.0 * s) / n_sym + 4.0 * var_nd
    cov_a_nd = -2.0 * var_nd
    rel = var_a / s ** 2 + var_nd - 2.0 * cov_a_nd / s
    return 10.0 / np.log(10.0) * np.sqrt(rel)


# Every family's geometry at its operating floor, plus 0 dB where the leakage and offsets bite.
POINTS = [(4, -17.0), (5, -17.0), (6, -22.5), (7, -11.0), (4, 0.0), (6, 0.0), (7, 0.0)]


@pytest.mark.parametrize("rung,snr4k_db", POINTS)
def test_recovers_the_injected_snr_with_the_closed_form_spread(rung, snr4k_db):
    fsk = _fsk(rung)
    n_sym = min(RungLink(rung).ota.n_symbols,
                2000)
    errs = []
    for seed in range(24):
        audio, start, tones, _ = _synth(fsk, n_sym, snr4k_db, np.random.default_rng(seed))
        r = _estimate(fsk, audio, start, tones)
        assert r is not None and r.n_symbols == n_sym
        assert abs(r.timing_offset) <= _timing_slack(fsk), r.timing_offset
        errs.append(r.snr4k_db - snr4k_db)
    errs = np.asarray(errs)
    pred = _predicted_spread_db(snr4k_db, fsk, n_sym)
    # Mean within 3 standard errors (plus the search's measured +0.05 dB selection bias allowance).
    assert abs(errs.mean()) <= 3.0 * pred / np.sqrt(errs.size) + 0.05, (errs.mean(), pred)
    # Spread within +-40 % of the closed form (24 seeds put the sample std within ~+-30 % at 2 sigma).
    assert 0.6 * pred <= errs.std(ddof=1) <= 1.4 * pred + 0.02, (errs.std(ddof=1), pred)


def test_the_projection_removes_the_crawl_tone_leakage_the_bin_form_suffers():
    """Rung 4's 120 Hz spacing at baud 50 is 2.4 cycles: not orthogonal. The classic unoccupied-bin
    energy then counts 1.6 % of every symbol's energy as noise, which dominates at high SNR."""
    fsk = _fsk(4)
    snr = 10.0
    proj, bins = [], []
    for seed in range(8):
        audio, start, tones, _ = _synth(fsk, 312, snr, np.random.default_rng(seed))
        proj.append(_estimate(fsk, audio, start, tones).snr4k_db - snr)
        seg = audio[start:start + 312 * fsk.sps].reshape(312, fsk.sps)
        ref = np.exp(-2j * np.pi * np.outer(fsk.tone_hz, np.arange(fsk.sps)) / fsk.fs)
        e = np.abs(seg @ ref.T) ** 2
        occ = e[np.arange(312), tones]
        un = e.sum(1) - occ
        p = 2.0 * (occ.mean() - un.mean()) / fsk.sps ** 2
        n0 = 2.0 * un.mean() / (fsk.sps * fsk.fs)
        bins.append(10 * np.log10(p / (n0 * PACTOR4_REF_BW)) - snr)
    assert abs(np.mean(proj)) <= 0.2, proj
    assert np.mean(bins) < -5.0, f"non-vacuity: the leakage the projection removes must exist: {bins}"


# The acquirers' residuals on d6e9a52 (after eb52fec made their estimates independent of the timing
# grid's phase), read off the wide search on real `RungLink.receive_burst` decodes, static, 8 Hz dial
# offset, 8 seeds (sim, `~/fractor-bench-data/2026-09-17_crawl_surface/narrow_search/acq_residuals.*`):
# crawl rungs -2...0 samples at 0 dB (<= 0.025 symbol) and no CFO residual on the 5 / 2.5 Hz grid;
# floor rung v4-9 +4 samples; floor rung v4-12 at -21 dB -7...+13 samples (0.039 symbol) and 0...+2.4 Hz.
# The search window (+-0.05 symbol, +-2 Hz) covers them. The ca480b5 acquirers left up to 0.34 symbol
# and 8 Hz, which needed the old +-1/2 symbol / +-15 Hz search; that is no longer the case to cover.
@pytest.mark.parametrize("rung,tau,cfo_hz,snr4k_db", [
    (4, -2, 0.0, -17.0),    # the split-baud acquirer's residual, at the crawl floor ...
    (4, -3, 0.0, 0.0),      # ... and where an offset costs most
    (6, -6, 0.0, -20.0),
])
def test_the_search_recovers_the_acquirer_offsets(rung, tau, cfo_hz, snr4k_db):
    fsk = _fsk(rung)
    n_sym = 900 if fsk.sps < 300 else 1500
    step = INBURST_CFO_STEP_BAUD * fsk.effective_baud
    errs = []
    for seed in range(6):
        audio, start, tones, _ = _synth(fsk, n_sym, snr4k_db, np.random.default_rng(seed), tau=tau,
                                        cfo_hz=cfo_hz)
        r = _estimate(fsk, audio, start, tones)
        # At deep SNR the search lands within a few samples and one grid step, which costs under
        # 0.1 dB (`modem.snr` constants); the SNR outcome is the assertion that matters.
        assert abs(r.timing_offset - tau) <= _timing_slack(fsk), (r.timing_offset, tau)
        assert abs(r.cfo_offset_hz - cfo_hz) <= step + 1e-9, (r.cfo_offset_hz, cfo_hz)
        errs.append(r.snr4k_db - snr4k_db)
    assert abs(np.mean(errs)) <= 0.3, errs


def test_n0_is_measured_at_the_tones_under_a_receive_filter():
    """Noise coloured by a band filter: the report must follow the in-band N0 at the tones (the
    convention), not the per-sample variance a flat-to-Nyquist assumption would divide by fs/2."""
    fsk = _fsk(5)
    sos = butter(6, [150.0 / 2000.0, 1000.0 / 2000.0], btype="band", output="sos")
    snr = -10.0
    errs, flat = [], []
    for seed in range(8):
        rng = np.random.default_rng(seed)
        audio, start, tones, sigma2 = _synth(fsk, 936, snr, rng, colour=lambda w: sosfilt(sos, w))
        errs.append(_estimate(fsk, audio, start, tones).snr4k_db - snr)
        tail = audio[start + 936 * fsk.sps + fsk.sps:]      # noise-only after the payload
        flat.append(10 * np.log10(1.0 / (np.mean(tail ** 2) / (fsk.fs / 2) * PACTOR4_REF_BW)) - snr)
    # The tones (300/420 Hz) sit in the filter's passband, so in-band N0 is the injected one.
    assert abs(np.mean(errs)) <= 0.3, errs
    assert np.mean(flat) > 2.0, f"non-vacuity: the flat form must be biased by the filter: {flat}"


def test_no_symbols_inside_the_audio_or_no_noise_subspace_returns_none():
    fsk = _fsk(5)
    audio, start, tones, _ = _synth(fsk, 50, 0.0, np.random.default_rng(1))
    assert _estimate(fsk, audio, audio.size + 10, tones) is None
    assert fsk_inburst_snr4k(audio, start, tones, sps=3, tone_hz=fsk.tone_hz, audio_fs=fsk.fs) is None


@pytest.mark.parametrize("rung", [4, 5, 6, 7])
def test_symbol_tones_are_the_tones_the_modulator_sent(rung):
    """The receiver's re-encode must name, per symbol, the tone the transmitter actually keyed."""
    rl = RungLink(rung)
    link = rl.ota.payload
    msg = np.random.default_rng(_v4(rung)).integers(0, 2, rl.k)
    tx = link.modulate(msg)
    fsk = link.fsk
    seg = tx[: link.n_symbols * fsk.sps].reshape(link.n_symbols, fsk.sps)
    sent = np.argmax(np.abs(seg @ np.conj(fsk._tones).T), axis=1)
    np.testing.assert_array_equal(link.symbol_tones(msg), sent)


def test_crawl_decode_does_not_depend_on_the_noise_variance():
    """The policy keeps the decoder's gap variance. On the crawl rungs that choice cannot cost
    delivery: for M=2 the BICM LLR is linear in the tone energies, repetition sums it and soft Viterbi
    maximises a linear metric, so any positive scale of `noise_var` gives the same decision."""
    rl = RungLink(5)
    link = rl.ota.payload
    rng = np.random.default_rng(5)
    msg = rng.integers(0, 2, rl.k)
    tx = np.sqrt(2.0) * np.real(link.modulate(msg))
    sigma2 = (link.fsk.fs / 2.0) / PACTOR4_REF_BW / 10 ** (-19.0 / 10.0)
    rx = tx + rng.normal(0.0, np.sqrt(sigma2), tx.size)
    ref = link.demodulate(rx, sigma2)
    for scale in (0.05, 0.5, 3.0, 40.0):
        np.testing.assert_array_equal(link.demodulate(rx, sigma2 * scale), ref)


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))
