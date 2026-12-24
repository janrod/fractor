"""The T/2 decision-directed channel fit solves its blocks together and gets what one lstsq per block gets
(2026-11-06, WS-R algorithms first).

`_dd_channel_fs` fits each block's taps by weighted least squares. Well-conditioned blocks go through their
normal equations, any other through a stacked SVD with lstsq's rank rule; one `np.linalg.lstsq` per block is the
reference (its receiver switch, `FRACTOR_DD_LSTSQ`, was deleted 2026-11-21; the test swaps it in). Decisions identical over the shipped-ladder corpus
(`scripts/validate_fast_convolve.py`, `CORPUS=shipped`) is the record's leg; this pins the arithmetic, the
rank-deficient blocks and the short-block carry."""
from __future__ import annotations

import types

import numpy as np
import pytest

import modem.turbo_qam_fs as qf


def _link(n_taps=12, lead=0, bwin=64, thr=0.0):
    return types.SimpleNamespace(cfg=types.SimpleNamespace(dd_window=bwin, dd_tap_threshold=thr, n_taps=n_taps,
                                                           tap_lead=lead))


def _inputs(n, seed, zero_from=None):
    rng = np.random.default_rng(seed)
    xbar = (rng.choice([-1.0, 1.0], n) + 1j * rng.choice([-1.0, 1.0], n)) / np.sqrt(2)
    xbar *= np.tanh(rng.uniform(0.2, 3.0, n))                       # soft symbols, not all confident
    if zero_from is not None:
        xbar[zero_from:] = 0.0                                      # no information: a rank-deficient tail
    y0 = rng.standard_normal(n) + 1j * rng.standard_normal(n)
    y1 = rng.standard_normal(n) + 1j * rng.standard_normal(n)
    return y0, y1, xbar


@pytest.mark.parametrize("n,lead,bwin,thr,zero_from", [(1536, 0, 64, 0.0, None), (2904, 2, 64, 0.1, None),
                                                       (900, 0, 40, 0.0, 500), (97, 1, 64, 0.0, None),
                                                       (20, 0, 64, 0.0, None)])
def test_the_stacked_fit_equals_one_lstsq_per_block(monkeypatch, n, lead, bwin, thr, zero_from):
    y0, y1, xbar = _inputs(n, seed=n + lead, zero_from=zero_from)
    link = _link(lead=lead, bwin=bwin, thr=thr)
    got = qf._dd_channel_fs(link, y0, y1, xbar, n, lead=lead)
    monkeypatch.setattr(qf, "_wls_blocks", lambda A, Y: np.stack([np.linalg.lstsq(A[b], Y[b], rcond=None)[0]
                                                                  for b in range(A.shape[0])]))
    ref = qf._dd_channel_fs(link, y0, y1, xbar, n, lead=lead)
    for a, b in zip(ref, got):
        assert a.shape == b.shape
        assert np.max(np.abs(b - a)) <= 1e-9 * max(np.max(np.abs(a)), 1e-300)


def test_a_rank_deficient_block_takes_the_minimum_norm_solution():
    """All-zero soft symbols: lstsq's answer is zero taps, and so is the stack's (through the SVD path)."""
    rng = np.random.default_rng(1)
    A = np.zeros((3, 50, 6), dtype=complex)
    A[1] = rng.standard_normal((50, 6)) + 1j * rng.standard_normal((50, 6))
    A[2, :, :3] = rng.standard_normal((50, 3))                      # rank 3 of 6
    Y = rng.standard_normal((3, 50, 2)) + 0j
    got = qf._wls_blocks(A, Y)
    for b in range(3):
        assert np.allclose(got[b], np.linalg.lstsq(A[b], Y[b], rcond=None)[0], atol=1e-12)
    assert np.all(got[0] == 0)

