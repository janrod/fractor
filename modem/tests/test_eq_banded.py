"""The T/2 equalizer's banded Woodbury solve equals the dense MMSE solve (2026-10-20 Woodbury, 2026-11-06 banded).

`equalize_time_varying_fs` solves each block's design through the (nf+L-1)-square Woodbury system, formed from the
branches' tap correlations and factored by a banded Cholesky, instead of the 2·nf-square dense one; the algebra is
exact, so the two must agree to rounding on any input. Decisions identical over the shipped-ladder corpus
(`scripts/validate_fast_convolve.py`, `CORPUS=shipped`, 180 windows) is the record's leg; this pins the arithmetic,
including the high-SNR case where Woodbury's cancellation is largest, and every tap lead."""
from __future__ import annotations

import numpy as np
import pytest

import modem.turbo_eq_fs as eq


def _call(noise_var, la_scale, seed, lead=0, hw=14):
    rng = np.random.default_rng(seed)
    n, L = 400, 6
    h = [(rng.standard_normal((n, L)) + 1j * rng.standard_normal((n, L))) * np.exp(-np.arange(L) / 2)
         for _ in range(2)]
    x = rng.choice([-1.0, 1.0], n) + 0j
    r = [np.convolve(x, h[q][0])[:n] + np.sqrt(noise_var / 2) * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
         for q in range(2)]
    xbar = np.tanh(la_scale * rng.standard_normal(n)) + 0j
    v = 1.0 - np.abs(xbar) ** 2
    return lambda: eq.equalize_time_varying_fs(r, h, noise_var, half_window=hw, block=16, xbar_in=xbar, v_in=v,
                                                return_estimate=True, tap_lead=lead)


@pytest.mark.parametrize("noise_var,la_scale,lead,hw", [(0.3, 0.0, 0, 14), (0.01, 2.0, 1, 20),
                                                        (1e-4, 4.0, 2, 20), (1.0, 0.5, 0, 12)])
def test_banded_equals_the_dense_solve(monkeypatch, noise_var, la_scale, lead, hw):
    call = _call(noise_var, la_scale, seed=7, lead=lead, hw=hw)
    monkeypatch.setattr(eq, "_EQ_DENSE", True)
    xd, md = call()
    monkeypatch.setattr(eq, "_EQ_DENSE", False)
    xw, mw = call()
    assert np.max(np.abs(xw - xd)) <= 1e-10 * np.max(np.abs(xd))
    assert np.max(np.abs(mw - md)) <= 1e-10 * np.max(np.abs(md))


def test_the_default_is_banded():
    assert eq._EQ_DENSE is False


@pytest.mark.parametrize("L,hw,lead", [(12, 14, 0), (12, 20, 3), (1, 5, 0), (2, 1, 1), (8, 0, 7)])
def test_the_banded_design_matches_the_dense_design_at_every_geometry(L, hw, lead):
    """Edge geometries: a single tap (bandwidth 0), a half-window of 0 or 1, the lead at the last tap."""
    rng = np.random.default_rng(L * 100 + hw)
    nb, nf = 9, 2 * hw + 1
    hb = [(rng.standard_normal((nb, L)) + 1j * rng.standard_normal((nb, L))) for _ in range(2)]
    for noise_var, vbar in ((0.5, 1.0), (1e-5, 0.03)):
        gd, ad, dd = eq._block_designs_dense(hb, nf, L, hw, lead, noise_var, vbar)
        gb, ab, db = eq._block_designs_banded(hb, nf, L, hw, lead, noise_var, vbar)
        assert np.max(np.abs(gb - gd)) <= 1e-9 * np.max(np.abs(gd))
        assert np.allclose(ab, ad, rtol=1e-9, atol=1e-12) and np.allclose(db, dd, rtol=1e-9)
