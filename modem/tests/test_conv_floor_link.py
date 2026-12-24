"""ConvFloorLink (modem.conv_floor_link): round-trip + rate bookkeeping."""

from __future__ import annotations

import numpy as np
import pytest

from modem.conv_floor_link import ConvFloorLink, ConvFloorLinkConfig


def _cfg(**kw):
    base = dict(message_len=120, conv_code="k9_r12", repeat=4, m=2,
                baud=12.0, fs=1000.0, f0=200.0, tone_spacing=48.0)
    base.update(kw)
    return ConvFloorLinkConfig(**base)


def test_roundtrip_high_snr():
    """At a comfortable SNR the conv floor decodes bit-exact (complex baseband)."""
    link = ConvFloorLink(_cfg())
    rng = np.random.default_rng(0)
    msg = rng.integers(0, 2, link.message_bits)
    tx = link.modulate(msg)
    nv = link.noise_var_for_snr4k(6.0, float(np.mean(np.abs(tx) ** 2)))
    y = tx + np.sqrt(nv / 2) * (rng.standard_normal(tx.size) + 1j * rng.standard_normal(tx.size))
    assert np.array_equal(link.demodulate(y, nv), msg)


def test_noiseless_roundtrip_exact():
    link = ConvFloorLink(_cfg())
    msg = np.random.default_rng(1).integers(0, 2, link.message_bits)
    tx = link.modulate(msg)
    # tiny noise var just sets the LLR scale; the tones are clean.
    assert np.array_equal(link.demodulate(tx, 1e-6), msg)


def test_info_bps_formula():
    link = ConvFloorLink(_cfg(message_len=100, repeat=8))
    k = 100
    n_coded = link.conv.encoded_len(k) * 8
    expected = link.fsk.effective_baud * link.fsk.bits_per_symbol * k / n_coded
    assert link.info_bps == pytest.approx(expected)
    # more repetition => lower info rate
    assert ConvFloorLink(_cfg(repeat=16)).info_bps < ConvFloorLink(_cfg(repeat=4)).info_bps


def test_n_symbols_consistent():
    link = ConvFloorLink(_cfg())
    assert link.modulate(np.zeros(link.message_bits, int)).size == link.n_symbols * link.fsk.sps


def test_wrong_length_raises():
    link = ConvFloorLink(_cfg(message_len=120))
    with pytest.raises(ValueError):
        link.modulate(np.zeros(119, int))


def test_k13_default_constructs():
    """The default (K=13) config builds and round-trips noiselessly on a short msg."""
    link = ConvFloorLink(ConvFloorLinkConfig(message_len=80, repeat=4, fs=1000.0,
                                             f0=200.0, tone_spacing=48.0))
    assert link.cfg.conv_code == "k13_r12"
    msg = np.random.default_rng(2).integers(0, 2, link.message_bits)
    assert np.array_equal(link.demodulate(link.modulate(msg), 1e-6), msg)
