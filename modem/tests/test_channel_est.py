"""Tests for least-squares channel estimation."""

from __future__ import annotations

import numpy as np
import pytest

from modem.channel_est import estimate_channel_ls


def test_recovers_channel_noiseless():
    rng = np.random.default_rng(0)
    h = np.array([0.8, 0.5j, 0.3, 0.2])
    t = (1 - 2 * rng.integers(0, 2, 300)).astype(complex)
    r = np.convolve(t, h)[:300]
    h_hat = estimate_channel_ls(r, t, len(h))
    assert np.allclose(h_hat, h, atol=1e-9)


def test_error_shrinks_with_snr():
    rng = np.random.default_rng(1)
    h = np.array([0.8, 0.5j, 0.3, 0.2])
    P = 300
    errs = {}
    for snr_db in (0.0, 20.0):
        t = (1 - 2 * rng.integers(0, 2, P)).astype(complex)
        r = np.convolve(t, h)[:P]
        s2 = np.mean(np.abs(r) ** 2) / 10 ** (snr_db / 10)
        r = r + np.sqrt(s2 / 2) * (rng.standard_normal(P) + 1j * rng.standard_normal(P))
        h_hat = estimate_channel_ls(r, t, len(h))
        errs[snr_db] = np.linalg.norm(h_hat - h) / np.linalg.norm(h)
    assert errs[20.0] < errs[0.0]
    assert errs[20.0] < 0.05


def test_overspecified_taps_are_near_zero():
    rng = np.random.default_rng(2)
    h = np.array([0.9, 0.4])
    t = (1 - 2 * rng.integers(0, 2, 400)).astype(complex)
    r = np.convolve(t, h)[:400]
    h_hat = estimate_channel_ls(r, t, 5)
    assert np.allclose(h_hat[:2], h, atol=1e-6)
    assert np.all(np.abs(h_hat[2:]) < 1e-6)


def test_too_short_training_raises():
    with pytest.raises(ValueError):
        estimate_channel_ls(np.zeros(3, complex), np.ones(3, complex), 5)
