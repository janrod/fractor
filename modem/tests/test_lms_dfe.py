"""Tests for the LMS-DFE stub.

These use *static* ISI channels so the check is deterministic and about the
equalizer, not about tracking a fading channel (LMS tracking is out of scope
for the stub — that's the Phase 1 RLS-DFE's job).
"""

from __future__ import annotations

import numpy as np
import pytest

from modem.lms_dfe import LMSDFE


def _bpsk(nbits, rng):
    bits = rng.integers(0, 2, nbits)
    syms = (1 - 2 * bits).astype(complex)
    return bits, syms


def test_dfe_passes_through_isi_free_channel():
    rng = np.random.default_rng(0)
    bits, syms = _bpsk(5000, rng)
    r = syms + 0.02 * (rng.standard_normal(5000) + 1j * rng.standard_normal(5000))
    dfe = LMSDFE(n_ff=7, n_fb=3, mu=0.02, decision_delay=3)
    res = dfe.equalize(r, training=syms[:500].real)
    payload = slice(1000, 5000)
    assert np.mean(res.bits[payload] != bits[payload]) < 1e-3


def test_dfe_beats_raw_slicing_on_strong_isi():
    # Deep spectral null: h = [1, 0.95] puts a near-null at band edge, which a
    # memoryless slicer handles badly but a DFE cancels via feedback.
    rng = np.random.default_rng(1)
    nbits = 40_000
    bits, syms = _bpsk(nbits, rng)
    h = np.array([1.0, 0.95])
    r = np.convolve(syms, h)[:nbits]
    r = r + 0.05 * (rng.standard_normal(nbits) + 1j * rng.standard_normal(nbits))

    ber_raw = np.mean((r.real < 0).astype(int) != bits)

    dfe = LMSDFE(n_ff=11, n_fb=4, mu=0.01, decision_delay=5)
    res = dfe.equalize(r, training=syms[:4000].real)
    payload = slice(6000, nbits)
    ber_dfe = np.mean(res.bits[payload] != bits[payload])

    assert ber_raw > 0.05  # slicer genuinely struggles
    assert ber_dfe < ber_raw / 10  # DFE recovers the link
    assert ber_dfe < 1e-2


def test_dfe_mse_converges():
    rng = np.random.default_rng(2)
    nbits = 30_000
    bits, syms = _bpsk(nbits, rng)
    h = np.array([1.0, 0.6, 0.3])
    r = np.convolve(syms, h)[:nbits]
    r = r + 0.03 * (rng.standard_normal(nbits) + 1j * rng.standard_normal(nbits))
    dfe = LMSDFE(n_ff=11, n_fb=5, mu=0.01, decision_delay=5)
    res = dfe.equalize(r, training=syms[:3000].real)
    tail_mse = np.nanmean(res.mse[-3000:])
    assert tail_mse < 0.05
