"""Constellations for the higher-order turbo modes (modem.constellation)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from modem import constellation as C


@pytest.mark.parametrize("name,b,M", [("bpsk", 1, 2), ("qpsk", 2, 4),
                                      ("8psk", 3, 8), ("16qam", 4, 16),
                                      ("64qam", 6, 64)])
def test_shape_and_unit_energy(name, b, M):
    c = C.get(name)
    assert c.bits_per_symbol == b
    assert c.points.size == M
    assert c.labels.shape == (M, b)
    assert abs(np.mean(np.abs(c.points) ** 2) - 1.0) < 1e-9  # unit average energy
    assert len({tuple(r) for r in c.labels}) == M  # all labels distinct


@pytest.mark.parametrize("name", ["bpsk", "qpsk", "8psk", "16qam", "64qam"])
def test_map_demap_roundtrip(name):
    c = C.get(name)
    rng = np.random.default_rng(0)
    bits = rng.integers(0, 2, c.bits_per_symbol * 500)
    sym = c.map(bits)
    z = sym + 1e-3 * (rng.standard_normal(sym.size) + 1j * rng.standard_normal(sym.size))
    dec = (c.demap(z, 2e-6) < 0).astype(int)  # LLR<0 => bit 1
    assert np.array_equal(dec, bits)


@pytest.mark.parametrize("name", ["bpsk", "qpsk"])
def test_qpsk_matches_bpsk_awgn_ber(name):
    """Gray QPSK is two orthogonal BPSK, so per-bit BER == BPSK at the same Eb/N0."""
    c = C.get(name)
    b = c.bits_per_symbol
    rng = np.random.default_rng(2)
    ebn0 = 10 ** (5.0 / 10)
    n0 = 1.0 / (ebn0 * b)  # Es/N0 = b*Eb/N0, symbol energy 1
    bits = rng.integers(0, 2, b * 60000)
    z = c.map(bits) + np.sqrt(n0 / 2) * (
        rng.standard_normal(b * 60000 // b) + 1j * rng.standard_normal(b * 60000 // b))
    ber = np.mean((c.demap(z, n0) < 0).astype(int) != bits)
    theory = 0.5 * math.erfc(math.sqrt(ebn0))
    assert abs(ber - theory) < 0.15 * theory + 5e-4


def test_soft_symbol_limits():
    c = C.get("qpsk")
    xb, v = c.soft_symbol(np.array([25.0, 25.0]))  # confident bit0=0,bit1=0
    assert np.allclose(xb, (1 + 1j) / np.sqrt(2), atol=1e-3) and v[0] < 1e-3
    xb, v = c.soft_symbol(np.zeros(2))  # no information
    assert abs(xb[0]) < 1e-6 and abs(v[0] - 1.0) < 1e-6


def test_higher_order_needs_more_ebn0():
    """At a fixed Eb/N0, denser constellations have higher raw BER (as expected)."""
    def ber(name, rng):
        c = C.get(name); b = c.bits_per_symbol
        n0 = 1.0 / (10 ** (6.0 / 10) * b)
        bits = rng.integers(0, 2, b * 40000)
        z = c.map(bits) + np.sqrt(n0 / 2) * (
            rng.standard_normal(bits.size // b) + 1j * rng.standard_normal(bits.size // b))
        return np.mean((c.demap(z, n0) < 0).astype(int) != bits)
    rng = np.random.default_rng(3)
    assert ber("qpsk", rng) < ber("8psk", rng) < ber("16qam", rng)


def test_demap_extrinsic_excludes_own_prior():
    """Extrinsic demapping: a bit's own a priori must NOT appear in its output LLR
    (else the turbo loop double-counts and diverges). A large prior on bit k leaves
    bit k's extrinsic ~unchanged from the no-prior demap."""
    c = C.get("8psk")
    rng = np.random.default_rng(4)
    z = 0.7 * (rng.standard_normal(200) + 1j * rng.standard_normal(200))
    base = c.demap(z, 0.5).reshape(-1, 3)
    la = np.zeros((200, 3)); la[:, 0] = 12.0  # huge prior on bit 0 only
    ext = c.demap(z, 0.5, la.reshape(-1)).reshape(-1, 3)
    # bit 0's extrinsic must be ~unchanged (own prior excluded), not shifted by ~12
    assert np.median(np.abs(ext[:, 0] - base[:, 0])) < 1.0


def test_demap_apriori_on_other_bits_couples():
    """A priori on the OTHER bits of a symbol does move the target bit (BICM-ID)."""
    c = C.get("8psk")
    rng = np.random.default_rng(5)
    z = 0.7 * (rng.standard_normal(200) + 1j * rng.standard_normal(200))
    base = c.demap(z, 0.5).reshape(-1, 3)
    la = np.zeros((200, 3)); la[:, 1] = 10.0; la[:, 2] = 10.0  # priors on bits 1,2
    ext = c.demap(z, 0.5, la.reshape(-1)).reshape(-1, 3)
    assert np.median(np.abs(ext[:, 0] - base[:, 0])) > 0.05


# --- Conditional soft-symbol variance (P2 2.10a) -------------------------------


@pytest.mark.parametrize("name", ["16qam", "64qam"])
def test_soft_symbol_variance_is_the_conditional_second_moment(name):
    """``v`` must be ``E[|x|^2 | La] - |xbar|^2``, with no upper clip.

    The old ``clip(1 - |xbar|^2, 0, 1)`` made two independent errors: it used
    the *unconditional* moment ``E[|x|^2] = 1``, which is exact only for a
    constant-modulus alphabet, and it clipped a value that legitimately reaches
    2.26 on 64-QAM. Measured max absolute error 0.80 (16-QAM) / 1.32 (64-QAM)
    with a priori LLRs ~ N(0, 4^2).
    """
    c = C.get(name)
    rng = np.random.default_rng(3)
    n = 20000
    la = 4.0 * rng.standard_normal(n * c.bits_per_symbol)
    xbar, v = c.soft_symbol(la)

    lpr = c._sym_logpriors(la)
    p = np.exp(lpr - lpr.max(axis=1, keepdims=True))
    p /= p.sum(axis=1, keepdims=True)
    want = p @ (np.abs(c.points) ** 2) - np.abs(xbar) ** 2
    assert np.max(np.abs(v - want)) < 1e-12
    # The upper clip is gone: the true conditional variance must be allowed past 1.
    assert v.max() > 1.0


@pytest.mark.parametrize("name", ["bpsk", "qpsk", "8psk"])
def test_soft_symbol_variance_is_exact_for_constant_modulus(name):
    """Every point has |x|^2 = 1, so the old shortcut and the fix agree exactly.

    Passes today; it is the guard that the correction did not move the three
    constant-modulus rungs the ladder actually flies below rung 0.
    """
    c = C.get(name)
    rng = np.random.default_rng(4)
    la = 4.0 * rng.standard_normal(5000 * c.bits_per_symbol)
    xbar, v = c.soft_symbol(la)
    assert np.max(np.abs(v - (1.0 - np.abs(xbar) ** 2))) < 1e-15


@pytest.mark.parametrize("name", ["bpsk", "qpsk", "8psk", "qam16", "qam64"])
def test_sym_logpriors_is_bit_identical_to_the_selection_sum(name):
    """The bit-by-bit accumulation (2026-11-06) equals summing the (n, b, M) selection over bits, to the last bit."""
    c = C.get(name)
    la = np.random.default_rng(5).normal(0, 6, 300 * c.b)
    la[::9] = 0.0
    lp0, lp1 = -np.logaddexp(0.0, -la.reshape(-1, c.b)), -np.logaddexp(0.0, la.reshape(-1, c.b))
    ref = np.where(c.labels.T[None, :, :] == 0, lp0[:, :, None], lp1[:, :, None]).sum(axis=1)
    assert np.array_equal(c._sym_logpriors(la).view(np.int64), ref.view(np.int64))
