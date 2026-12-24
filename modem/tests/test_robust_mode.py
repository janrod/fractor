"""Tests for the robust spread-mode mechanism and SNR accounting.

The substantive test is Eb/N0 conservation: spreading with coherent combining
must leave the coded BER-vs-Eb/N0 curve unchanged (the whole basis of the
robust-mode reachability argument).
"""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.ldpc import LDPCCode
from modem.robust_mode import (
    despread_llr,
    ebn0_from_snr4khz_db,
    snr4khz_from_ebn0_db,
    spread,
    spread_factor_for_snr4khz,
)


def test_spread_despread_coherent_gain():
    rng = np.random.default_rng(0)
    s = (1 - 2 * rng.integers(0, 2, 100)).astype(float)
    chips = spread(s, 8)
    combined = despread_llr(chips, 8)  # noiseless: chip "LLR" == chip value
    assert np.array_equal((combined < 0), (s < 0))
    assert np.allclose(combined, 8 * s)  # coherent combining gain = factor


def test_snr_accounting_roundtrip():
    for R in (1, 10, 100):
        snr = snr4khz_from_ebn0_db(6.0, 0.5, R)
        assert ebn0_from_snr4khz_db(snr, 0.5, R) == pytest.approx(6.0, abs=1e-9)
    # Each 10x spreading lowers SNR@4k by 10 dB.
    assert snr4khz_from_ebn0_db(6.0, 0.5, 100) == pytest.approx(
        snr4khz_from_ebn0_db(6.0, 0.5, 10) - 10.0, abs=1e-9
    )


def test_spread_factor_solver():
    R = spread_factor_for_snr4khz(-20.0, 6.0, 0.5)
    assert snr4khz_from_ebn0_db(6.0, 0.5, R) == pytest.approx(-20.0, abs=1e-6)


def test_ebn0_conserved_under_spreading_awgn():
    # BER at a fixed Eb/N0 must be ~independent of the spreading factor.
    code = LDPCCode.from_802_11n("1/2")
    dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
    rng = np.random.default_rng(1)
    r = code.rate
    ebn0_db = 2.0

    def ber(R, n_blocks=12):
        esn0_chip = 10 ** (ebn0_db / 10) * r / R
        sigma = np.sqrt(1 / (2 * esn0_chip))
        errs = 0
        for _ in range(n_blocks):
            m = rng.integers(0, 2, code.k)
            c = code.encode(m)
            x = 1 - 2 * c.astype(float)
            chips = np.repeat(x, R)
            y = chips + sigma * rng.standard_normal(chips.size)
            comb = y.reshape(-1, R).sum(axis=1)
            out = dec.decode(2 * comb / sigma**2)
            errs += int(np.sum(code.message_bits(out.bits) != m))
        return errs / (n_blocks * code.k)

    # At 2 dB the rate-1/2 code is essentially error-free regardless of R.
    assert ber(1) < 1e-3
    assert ber(8) < 1e-3
