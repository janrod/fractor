"""Tests for the RLS-DFE core.

Deterministic checks on *static* channels (the equalizer's job in isolation);
fade-tracking behaviour is exercised at the modem level in test_serial_tone.py
and in the Phase 1 validation script, where the training frame exists.
"""

from __future__ import annotations

import numpy as np

from modem.rls_dfe import RLSDFE


def _bpsk(nbits, rng):
    bits = rng.integers(0, 2, nbits)
    return bits, (1 - 2 * bits).astype(complex)


def test_rls_passes_through_clean_channel():
    rng = np.random.default_rng(0)
    bits, syms = _bpsk(4000, rng)
    r = syms + 0.02 * (rng.standard_normal(4000) + 1j * rng.standard_normal(4000))
    tr = np.full(4000, np.nan)
    tr[:300] = syms[:300].real
    res = RLSDFE(n_ff=7, n_fb=3, lam=1.0, decision_delay=3).equalize(r, training=tr)
    assert np.mean(res.bits[500:] != bits[500:]) < 1e-3


def test_rls_equalizes_strong_isi():
    rng = np.random.default_rng(1)
    nbits = 20_000
    bits, syms = _bpsk(nbits, rng)
    h = np.array([1.0, 0.9, 0.4])  # strong ISI, deep-ish null
    r = np.convolve(syms, h)[:nbits]
    r = r + 0.05 * (rng.standard_normal(nbits) + 1j * rng.standard_normal(nbits))
    tr = np.full(nbits, np.nan)
    tr[:800] = syms[:800].real
    res = RLSDFE(n_ff=15, n_fb=6, lam=1.0, decision_delay=7).equalize(r, training=tr)
    assert np.mean(res.bits[1000:] != bits[1000:]) < 1e-3


def test_rls_converges_quickly_with_short_training():
    # RLS's selling point over LMS is fast convergence: with only ~100 training
    # symbols it should already be at low BER on a strong-ISI channel
    # (docs/design.md §4.2 — RLS converges fast enough to track the fade rate).
    rng = np.random.default_rng(2)
    nbits = 8000
    bits, syms = _bpsk(nbits, rng)
    h = np.array([0.6, 1.0, 0.6])  # symmetric deep-null channel
    r = np.convolve(syms, h)[:nbits]
    r = r + 0.03 * (rng.standard_normal(nbits) + 1j * rng.standard_normal(nbits))
    n_train = 100
    tr = np.full(nbits, np.nan)
    tr[:n_train] = syms[:n_train].real
    res = RLSDFE(n_ff=13, n_fb=5, lam=1.0, decision_delay=6).equalize(r, training=tr)
    # Immediately after the short preamble, error rate is already low.
    window = slice(n_train, n_train + 1000)
    assert np.mean(res.bits[window] != bits[window]) < 1e-2


def test_rls_growing_memory_is_stable_on_static():
    rng = np.random.default_rng(3)
    bits, syms = _bpsk(8000, rng)
    h = np.array([1.0, 0.5])
    r = np.convolve(syms, h)[:8000]
    r = r + 0.03 * (rng.standard_normal(8000) + 1j * rng.standard_normal(8000))
    tr = np.full(8000, np.nan)
    tr[:500] = syms[:500].real
    res = RLSDFE(n_ff=11, n_fb=4, lam=1.0, decision_delay=5).equalize(r, training=tr)
    # (mse's final `decision_delay` entries are NaN by construction — the last
    # outputs are never produced — so check a converged interior region.)
    tail = np.nanmean(res.mse[-2000:-100])
    assert np.isfinite(tail)
    assert tail < 0.05
