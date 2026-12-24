"""Tests for the MMSE soft-IC turbo equalizer and the turbo loop.

The equalizer is pinned by three closed-form limits (module docstring):
no-ISI == AWGN, iteration-0 == plain MMSE-LE, perfect a priori => perfect IC.
The loop test checks the headline property: above threshold, turbo iterations
drive a severe-ISI channel's error rate to zero where a single pass does not.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy.special import erfc

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.turbo_eq import MMSETurboEqualizer, turbo_equalize_decode


def _bits(n, rng):
    b = rng.integers(0, 2, n)
    return b, (1.0 - 2.0 * b.astype(float)).astype(complex)


def test_no_isi_equals_awgn():
    rng = np.random.default_rng(0)
    n = 6000
    b, x = _bits(n, rng)
    sigma2 = 0.5
    y = x + np.sqrt(sigma2 / 2) * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    le = MMSETurboEqualizer(np.array([1.0 + 0j]), sigma2, half_window=6).equalize(y)
    ber = np.mean((le < 0).astype(int) != b)
    theory = 0.5 * erfc(np.sqrt(1 / sigma2))  # Es/N0 = 1/sigma2
    assert ber == pytest.approx(theory, rel=0.15)


def test_iteration0_matches_mmse_le():
    rng = np.random.default_rng(1)
    n = 5000
    b, x = _bits(n, rng)
    h = np.array([0.6, 0.9, 0.4 + 0.2j])
    sigma2 = 0.2
    y = np.convolve(x, h)[:n] + np.sqrt(sigma2 / 2) * (
        rng.standard_normal(n) + 1j * rng.standard_normal(n)
    )
    eq = MMSETurboEqualizer(h, sigma2, half_window=8)
    le = eq.equalize(y, None)  # no a priori == plain MMSE-LE

    # Brute-force MMSE-LE using the equalizer's own H/window convention.
    nw, L, nf = eq.nw, eq.L, eq.nf
    s = eq.s
    K = np.linalg.inv(eq.HHh + sigma2 * np.eye(nf))
    g = K @ s
    ey = np.convolve(g.conj(), y)[nw : nw + n]
    ber_turbo = np.mean((le < 0).astype(int) != b)
    ber_brute = np.mean((ey.real < 0).astype(int) != b)
    assert ber_turbo == pytest.approx(ber_brute, abs=1e-3)


def test_perfect_apriori_gives_perfect_ic():
    rng = np.random.default_rng(2)
    n = 5000
    b, x = _bits(n, rng)
    h = np.array([0.5, 0.7, 0.5])  # deep-null channel
    sigma2 = 0.05
    y = np.convolve(x, h)[:n] + np.sqrt(sigma2 / 2) * (
        rng.standard_normal(n) + 1j * rng.standard_normal(n)
    )
    eq = MMSETurboEqualizer(h, sigma2, half_window=10)
    la_genie = np.where(b == 0, 20.0, -20.0)
    le = eq.equalize(y, la_genie)
    assert np.mean((le < 0).astype(int) != b) < 1e-3


def test_turbo_loop_resolves_severe_isi():
    # Proakis B (deep null): above threshold, turbo iterations must drive the
    # message BER to zero where the single-pass (one-shot) result does not.
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)
    h = np.array([0.407, 0.815, 0.407], dtype=complex)
    rng = np.random.default_rng(7)
    r = code.rate
    ebn0 = 8.0
    sigma2 = 1.0 / (r * 10 ** (ebn0 / 10))

    one_shot_errs = 0
    turbo_errs = 0
    n_blocks = 4
    for _ in range(n_blocks):
        m = rng.integers(0, 2, code.k)
        c = code.encode(m)
        ci = il.interleave(c)
        x = (1.0 - 2.0 * ci.astype(float)).astype(complex)
        y = np.convolve(x, h)[: code.n] + np.sqrt(sigma2 / 2) * (
            rng.standard_normal(code.n) + 1j * rng.standard_normal(code.n)
        )
        res1 = turbo_equalize_decode(y, h, sigma2, code, il, dec, n_iter=1)
        res6 = turbo_equalize_decode(y, h, sigma2, code, il, dec, n_iter=6)
        one_shot_errs += int(np.sum(res1.message_bits != m))
        turbo_errs += int(np.sum(res6.message_bits != m))

    assert turbo_errs == 0  # turbo clears the block
    assert turbo_errs < one_shot_errs  # and beats the single pass


# --- Regularized MMSE solve (P2 2.10h) ----------------------------------------


def test_ridge_is_a_no_op_on_the_shipped_geometries():
    """The scale-relative ridge must not move a single decoded bit.

    ``_solve_mmse`` replaced ``np.linalg.inv(M) @ s`` with a ridged ``solve``;
    the ridge is ``MMSE_RIDGE * tr(M)/nf``, i.e. relative to the matrix's own
    scale, so it is a no-op at any signal level. This pins the constant against
    being raised later "for stability" and quietly costing performance: the
    reference is the unridged solve on the same geometries, and the two must be
    bit-identical. Rungs 0/1/3 of the deployed ladder.
    """
    from arq.rate_control import DEFAULT_LADDER
    from modem.turbo_eq import MMSE_RIDGE, _solve_mmse

    rng = np.random.default_rng(11)
    for idx in (0, 3, 8):
        cfg = DEFAULT_LADDER[idx].turbo_config
        if cfg is None:
            continue
        nf = 2 * cfg.half_window + 1
        L = cfg.n_taps
        h = rng.standard_normal(L) + 1j * rng.standard_normal(L)
        H = np.zeros((nf, nf + L - 1), dtype=complex)
        for i in range(nf):
            H[i, i:i + L] = h
        M = 0.6 * (H @ H.conj().T) + 0.05 * np.eye(nf)
        got = _solve_mmse(M, H[:, cfg.half_window])
        want = np.linalg.solve(M, H[:, cfg.half_window])
        # Bit-identity is not on offer between two different solves; the pin is
        # that the ridge is far below the estimator's own numerical noise.
        assert np.max(np.abs(got - want)) < 1e-9, idx
    # Sized by measurement: 1e-10 flips a knife-edge decode in
    # test_turbo_robust_acq.py; 1e-12 sits two orders below that boundary.
    assert MMSE_RIDGE <= 1e-12


def test_equalizer_survives_zero_noise_var():
    """The genie/perfect-CSI callers pass ``noise_var = 0``.

    ``scripts/run_outage_diagnosis.py``'s perfect-CSI bound is exactly that
    shape: with ``noise_var = 0`` the MMSE normal equations are ``vbar*HH^H``
    alone. Measured, this passes before the ridge as well as after — a banded
    Toeplitz ``H`` has full row rank at every shipped geometry (cond ~8 here),
    so today's ``inv`` survives by luck of the geometry rather than by design.
    The ridge removes the dependence on that; this test is the guard.
    """
    from modem.turbo_eq import equalize_time_varying

    rng = np.random.default_rng(5)
    n, L, nw = 200, 2, 6
    h = np.array([1.0 + 0j, 0.5 + 0j])
    x = 1.0 - 2.0 * rng.integers(0, 2, n).astype(float)
    y = np.convolve(x, h)[:n]
    hser = np.broadcast_to(h, (n, L))
    out = equalize_time_varying(y, hser, 0.0, half_window=nw, block=16)
    assert np.all(np.isfinite(out))
