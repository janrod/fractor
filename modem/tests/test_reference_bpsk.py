"""Tests for the reference BPSK validation stub.

The headline test — ``test_awgn_ber_matches_theory`` — is the Phase 0
acceptance check in miniature: BER through the RRC link and the "dB @ 4 kHz"
AWGN calibration must track the closed-form BPSK/AWGN curve.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy.special import erfc

import channel_sim as cs
from modem.reference_bpsk import BPSKModem, root_raised_cosine


def test_rrc_unit_energy():
    h = root_raised_cosine(sps=4, span=10, beta=0.35)
    assert np.sum(h**2) == pytest.approx(1.0, abs=1e-12)


def test_rrc_symmetric():
    h = root_raised_cosine(sps=4, span=8, beta=0.25)
    assert np.allclose(h, h[::-1], atol=1e-12)


def test_rrc_rejects_bad_beta():
    with pytest.raises(ValueError):
        root_raised_cosine(4, 8, 1.5)


def test_raised_cosine_cascade_is_nyquist():
    # RRC * RRC = RC, which has zero ISI: sampling at symbol multiples away from
    # the peak gives ~0.
    sps, span, beta = 4, 12, 0.35
    h = root_raised_cosine(sps, span, beta)
    rc = np.convolve(h, h)
    centre = len(rc) // 2
    for k in range(1, span):
        assert abs(rc[centre + k * sps]) < 1e-2 * rc[centre]


def test_bpsk_roundtrip_noiseless():
    modem = BPSKModem(sps=4, span=10, beta=0.35)
    rng = np.random.default_rng(0)
    bits = rng.integers(0, 2, 5000)
    tx = modem.modulate(bits)
    out = modem.demodulate(tx, len(bits))
    assert np.array_equal(out, bits)


def test_ebn0_to_snr4k_conversion():
    modem = BPSKModem(sps=4, symbol_rate=2400.0)
    # SNR@4k = Eb/N0 + 10log10(2400/4000) = Eb/N0 - 2.218 dB
    assert modem.ebn0_to_snr4k_db(0.0) == pytest.approx(10 * np.log10(2400 / 4000))
    assert modem.ebn0_to_snr4k_db(10.0) == pytest.approx(
        10.0 + 10 * np.log10(2400 / 4000)
    )


@pytest.mark.parametrize("ebn0_db", [0.0, 4.0, 8.0])
def test_awgn_ber_matches_theory(ebn0_db):
    modem = BPSKModem(sps=4, span=10, beta=0.35, symbol_rate=2400.0)
    rng = np.random.default_rng(1234)
    nbits = 400_000
    bits = rng.integers(0, 2, nbits)
    tx = modem.modulate(bits)
    snr4k = modem.ebn0_to_snr4k_db(ebn0_db)
    rx = cs.add_awgn(tx, snr4k, fs=modem.fs, rng=rng)
    out = modem.demodulate(rx, nbits)
    ber = np.mean(out != bits)
    theory = 0.5 * erfc(np.sqrt(10 ** (ebn0_db / 10)))
    # Within 20% relative (plus a small absolute floor for the high-SNR point).
    assert ber == pytest.approx(theory, rel=0.2, abs=5e-5)
