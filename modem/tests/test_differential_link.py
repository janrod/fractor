#!/usr/bin/env python3
"""Numerical tests for the differential (non-coherent) DS-spread PSK link.

These validate against closed-form limits and against the *defining property* of
differential detection — invariance to an unknown constant channel phase — not against
"does it run". A plausible-but-wrong detector is the worst outcome here, because its
symptom is a few dB of sensitivity, which looks like physics.
"""

from __future__ import annotations

import numpy as np
import pytest

from channel_sim.awgn import add_snr4k_noise, tx_power
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.differential_link import (BITS_PER_SYMBOL, DifferentialConfig,
                                     DifferentialLink, differential_config)
from modem.passband import SHIPPED_SYMBOL_RATE


@pytest.fixture(scope="module")
def code():
    return LDPCCode.from_802_11n("1/2")


def link(code, modulation="dqpsk", spread=8, **diff):
    return DifferentialLink(
        code, Interleaver(code.n, seed=1), BPDecoder(code.H, max_iter=25, alpha=0.8),
        differential_config(spread),
        DifferentialConfig(modulation=modulation, **diff),
    )


# --------------------------------------------------------------------------- #
# Geometry
# --------------------------------------------------------------------------- #
def test_chip_rate_is_the_shipped_symbol_rate(code):
    """The family is designed AT the rate the project transmits, not near it."""
    assert link(code).cfg.symbol_rate == SHIPPED_SYMBOL_RATE


@pytest.mark.parametrize("modulation,spread", [("dbpsk", 4), ("dqpsk", 8), ("dqpsk", 32)])
def test_frame_geometry_is_emitter_truth(code, modulation, spread):
    """``frame_chips`` must come from the emitter, not from arithmetic beside it.

    ``info_bps`` is what any future ladder row would declare, and the repo has already
    published a rate that the PHY did not transmit (the 693.5 vs 803 bps split). So the
    property asserted is the identity between the declared figure and the modulated
    stream, not a hand-computed number.
    """
    dl = link(code, modulation, spread)
    stream, meta = dl.modulate(np.zeros(code.k, dtype=int))
    n_sym = code.n // BITS_PER_SYMBOL[modulation]
    assert stream.size == meta["n"] == dl.frame_chips
    # preamble + (reference symbol + data symbols) x R, no pilots
    assert dl.frame_chips == dl.cfg.preamble_len + (n_sym + 1) * spread
    assert dl.info_bps == pytest.approx(code.k / (dl.frame_chips / SHIPPED_SYMBOL_RATE))


def test_pilot_overhead_is_an_order_of_magnitude_below_the_coherent_rungs(code):
    """The second thing differential detection buys, after the fade tolerance.

    Rungs v4-7/3 spend **28.9%** of their symbols on pilots (``pilot_len=20`` against
    ``data_block=48``) because a coherent equalizer needs a channel estimate. A
    differential receiver estimates nothing, so the only in-frame overhead left is the
    timing preamble and one reference symbol.
    """
    dl = link(code, "dqpsk", 16)
    assert dl.known_symbol_fraction < 0.02
    assert link(code, "dbpsk", 4).known_symbol_fraction < 0.05


def test_rake_fingers_cannot_exceed_the_despreading_window(code):
    """A DS correlator resolves delays only inside its own window.

    At R=1 every shifted template has identical despread magnitude, so a power-ranked
    finger selector cannot tell an empty finger from the real one — measured as a failed
    *noiseless* decode before this bound existed.
    """
    assert link(code, "dbpsk", 1).n_fingers == 1
    assert link(code, "dbpsk", 2).n_fingers == 2
    assert link(code, "dqpsk", 32).n_fingers == 6      # cfg.n_taps


# --------------------------------------------------------------------------- #
# The defining property
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("modulation,spread", [("dbpsk", 1), ("dbpsk", 8), ("dqpsk", 16)])
def test_noiseless_round_trip_is_bit_exact(code, modulation, spread):
    dl = link(code, modulation, spread)
    msg = np.random.default_rng(0).integers(0, 2, code.k)
    stream, meta = dl.modulate(msg)
    res = dl.demodulate(np.asarray(stream, dtype=complex), meta, noise_var=1e-12)
    assert not np.any(res.message_bits != msg)
    assert res.converged


@pytest.mark.parametrize("phase", [0.3, 1.7, -2.9, np.pi])
@pytest.mark.parametrize("modulation", ["dbpsk", "dqpsk"])
def test_an_unknown_constant_channel_phase_changes_nothing(code, modulation, phase):
    """THE property. A coherent receiver needs this phase; this one must not notice it.

    Not a smoke test: it is the reason the family exists. If a constant rotation costs
    anything, a channel estimate has crept into the detector and the whole premise —
    that nothing is estimated through the fade — is false.
    """
    dl = link(code, modulation, 8)
    msg = np.random.default_rng(1).integers(0, 2, code.k)
    stream, meta = dl.modulate(msg)
    y = np.asarray(stream, dtype=complex) * np.exp(1j * phase)
    res = dl.demodulate(y, meta, noise_var=1e-12)
    assert not np.any(res.message_bits != msg)


@pytest.mark.parametrize("gain", [0.02, 1.0, 40.0])
def test_an_unknown_channel_gain_changes_nothing(code, gain):
    """Scale invariance: the LLR scale is derived from the received data, not assumed."""
    dl = link(code, "dqpsk", 8)
    msg = np.random.default_rng(2).integers(0, 2, code.k)
    stream, meta = dl.modulate(msg)
    y = np.asarray(stream, dtype=complex) * gain
    res = dl.demodulate(y, meta, noise_var=(gain ** 2) * 1e-12)
    assert not np.any(res.message_bits != msg)


def test_a_carrier_offset_that_would_break_a_coherent_frame_is_absorbed(code):
    """CFO tolerance, against the coherent family's measured cliff.

    ``run_midladder_rungs`` measured a hard cliff between 1.0 Hz (12/12) and 1.5 Hz
    (0/12) of residual CFO at R=8 with genie timing, because a coherent equalizer
    integrates the phase ramp across the whole frame. Differential detection sees the
    ramp only across ONE symbol (``2π·f·R/fs``), so the same residual must be free here.
    """
    dl = link(code, "dqpsk", 16)
    msg = np.random.default_rng(3).integers(0, 2, code.k)
    stream, meta = dl.modulate(msg)
    n = np.arange(meta["n"])
    for f_hz in (1.5, 5.0):
        y = np.asarray(stream, dtype=complex) * np.exp(
            2j * np.pi * f_hz * n / SHIPPED_SYMBOL_RATE)
        res = dl.demodulate(y, meta, noise_var=1e-12)
        assert not np.any(res.message_bits != msg), f"{f_hz} Hz residual broke the frame"


# --------------------------------------------------------------------------- #
# Quantitative behaviour
# --------------------------------------------------------------------------- #
def _fer(dl, code, snr4k_db, n=8, seed=7, genie=True):
    rng = np.random.default_rng(seed)
    errors = 0
    for _ in range(n):
        msg = rng.integers(0, 2, code.k)
        x, meta = dl.modulate(msg)
        x = np.asarray(x, dtype=complex)
        y, nv = add_snr4k_noise(x, tx_power(x), snr4k_db, SHIPPED_SYMBOL_RATE, rng)
        res = dl.demodulate(y, meta, noise_var=nv if genie else None)
        errors += int(np.any(res.message_bits != msg))
    return errors / n


@pytest.mark.parametrize("modulation,r_lo,r_hi", [("dbpsk", 4, 8), ("dqpsk", 8, 16)])
def test_doubling_the_spread_factor_buys_about_3_dB(code, modulation, r_lo, r_hi):
    """Direct-sequence spreading's closed-form claim, measured on AWGN.

    ``modem.robust_mode``: spreading by R lowers the required SNR@4k by ``10·log10(R)``
    at conserved Eb/N0, because the same energy per bit occupies R× the time. So a rung
    that is error-free at ``s`` must have its double error-free at ``s − 3`` (tested with
    1 dB of slack for the finite grid and the squaring-loss curvature, which works in
    this direction).
    """
    lo, hi = link(code, modulation, r_lo), link(code, modulation, r_hi)
    # A point where the shallower rung is clean, and the same point 3 dB down.
    s_clean = {("dbpsk", 4): -2.0, ("dqpsk", 8): -3.0}[(modulation, r_lo)]
    assert _fer(lo, code, s_clean) == 0.0, "the reference rung is not clean at its probe"
    assert _fer(hi, code, s_clean - 3.0) == 0.0


def test_the_despread_noise_estimator_costs_nothing_against_the_truth(code):
    """The receiver's own noise estimate must not be a genie-only result.

    ``_noise_from_despread`` inverts the despreading gain (``E|z|² = R²|h|² + Rσ²``
    against ``E|y|² = |h|² + σ²``). Leg A of the harness runs WITHOUT the true
    ``noise_var`` for exactly this reason, so the estimator is on the measured path and
    has to be shown not to cost a rung its floor.
    """
    dl = link(code, "dqpsk", 16)
    for snr in (-6.0, -8.0):
        assert _fer(dl, code, snr, genie=False) == _fer(dl, code, snr, genie=True)


def test_dqpsk_beats_dbpsk_at_matched_information_rate(code):
    """Why the family's deep rungs are DQPSK, measured rather than assumed.

    ``dqpsk`` R=2Rb and ``dbpsk`` R=Rb carry the same bits per chip, but DQPSK's
    despreading window is twice as long, so the differential detector sees twice the
    pre-detection SNR and pays less squaring loss. Measured at 124 bps on AWGN (8
    frames/point): DBPSK R=8 is clean to −7 dB@4k, DQPSK R=16 to −8.
    """
    dbpsk8, dqpsk16 = link(code, "dbpsk", 8), link(code, "dqpsk", 16)
    assert dbpsk8.info_bps == pytest.approx(dqpsk16.info_bps, rel=0.01)
    assert _fer(dbpsk8, code, -8.0) > 0.0
    assert _fer(dqpsk16, code, -8.0) == 0.0


def test_pi4_rotation_lowers_papr_without_changing_the_bits(code):
    """π/4-DQPSK is a PAPR lever, and an SSB PA is peak-limited, so PAPR is margin."""
    from modem.passband import PassbandModem
    from modem.spectrum import papr_db

    msg = np.random.default_rng(4).integers(0, 2, code.k)
    pm = PassbandModem(symbol_rate=SHIPPED_SYMBOL_RATE)
    papr = {}
    for pi4 in (False, True):
        dl = link(code, "dqpsk", 8, pi4=pi4)
        stream, meta = dl.modulate(msg)
        res = dl.demodulate(np.asarray(stream, dtype=complex), meta, noise_var=1e-12)
        assert not np.any(res.message_bits != msg)
        papr[pi4] = papr_db(pm.to_audio(np.asarray(stream, dtype=complex)))
    assert papr[True] < papr[False]


def test_an_all_noise_frame_fails_cleanly_rather_than_raising(code):
    """A measurement loop must be able to tell a frame error from an exception.

    The harness catches exactly one exception (``OTALink``'s acquisition ``ValueError``)
    and lets everything else propagate, so the detector must not raise on garbage.
    """
    dl = link(code, "dqpsk", 16)
    _, meta = dl.modulate(np.zeros(code.k, dtype=int))
    rng = np.random.default_rng(5)
    y = (rng.standard_normal(meta["n"]) + 1j * rng.standard_normal(meta["n"])) / np.sqrt(2)
    res = dl.demodulate(y, meta)
    assert res.message_bits.shape == (code.k,)
    assert np.all(np.isfinite(res.channel_llr))


def test_an_unknown_modulation_is_refused(code):
    with pytest.raises(ValueError, match="modulation"):
        DifferentialConfig(modulation="d16qam")
