"""Tests for the fractionally-spaced (T/2) MMSE soft-IC turbo equalizer.

The load-bearing claim is that a T/2 equalizer is insensitive to the channel's fractional
delay / sampling phase, where a symbol-spaced one is not — the mechanism behind the baud-sweep
resonance (a 2-path channel at a half-symbol delay collapses symbol-spaced performance). These
validate that (a) one branch reproduces the symbol-spaced equalizer exactly, and (b) at the
pathological half-symbol delay the T/2 equalizer beats symbol-spaced by a wide margin and stays
flat across delay.
"""

from __future__ import annotations

import numpy as np

from modem.channel_est import estimate_channel_ls
from modem.reference_bpsk import root_raised_cosine
from modem.turbo_eq import MMSETurboEqualizer
from modem.turbo_eq_fs import MMSEFractionalTurboEqualizer

SPS, SPAN, BETA = 2, 8, 0.35
RRC = root_raised_cosine(SPS, SPAN, BETA)
FILT_DELAY = SPAN * SPS


def _received(x, delay_symbols, a, esn0_db, rng):
    up = np.zeros(x.size * SPS, dtype=complex)
    up[::SPS] = x
    tx = np.convolve(up, RRC)
    idx = np.arange(tx.size)
    d = delay_symbols * SPS
    delayed = np.interp(idx - d, idx, tx.real) + 1j * np.interp(idx - d, idx, tx.imag)
    faded = tx + a * delayed
    espsym = np.mean(np.abs(faded) ** 2) * SPS
    n0 = espsym / (10 ** (esn0_db / 10))
    noise = np.sqrt(n0 / 2) * (rng.standard_normal(faded.size) + 1j * rng.standard_normal(faded.size))
    return faded + noise


def _branches(r, n_sym):
    base = FILT_DELAY + SPS * np.arange(n_sym)
    return r[base], r[base - 1]        # both causal in x[n]


def _ber_symbol_spaced(x, r0, train, L, nvar):
    h = estimate_channel_ls(r0[:train], x[:train], L, ridge=1e-3)
    le = MMSETurboEqualizer(h, nvar, half_window=10).equalize(r0)
    return np.mean((le[train:] < 0).astype(int) != (x[train:] < 0).astype(int))


def _ber_fractional(x, r0, r1, train, L, nvar):
    c0 = estimate_channel_ls(r0[:train], x[:train], L, ridge=1e-3)
    c1 = estimate_channel_ls(r1[:train], x[:train], L, ridge=1e-3)
    eq = MMSEFractionalTurboEqualizer([c0, c1], nvar, half_window=10)
    le = eq.equalize([r0, r1])
    return np.mean((le[train:] < 0).astype(int) != (x[train:] < 0).astype(int))


def test_one_branch_reproduces_symbol_spaced_equalizer():
    """Q=1 is the symbol-spaced equalizer — the generalization must contain the base case."""
    rng = np.random.default_rng(3)
    h = np.array([1.0, 0.5 - 0.2j, 0.1j], dtype=complex)
    x = (1 - 2 * rng.integers(0, 2, 500)).astype(complex)
    y = np.convolve(x, h)[: x.size] + 0.05 * (rng.standard_normal(x.size)
                                              + 1j * rng.standard_normal(x.size))
    la = 0.3 * rng.standard_normal(x.size)
    le_ss = MMSETurboEqualizer(h, 0.05, half_window=8).equalize(y, la)
    le_fs = MMSEFractionalTurboEqualizer([h], 0.05, half_window=8).equalize([y], la)
    assert np.allclose(le_ss, le_fs, atol=1e-9)


def test_t2_beats_symbol_spaced_at_the_half_symbol_delay():
    """The pathological case: a second path at a half-symbol delay.

    Symbol-spaced inverts a near-null in the aliased spectrum and enhances noise; the T/2
    equalizer sees the signal before aliasing and does not. Demand a clear win — the whole
    point of building it — with a wide margin so noise cannot flip the verdict.
    """
    n_sym, train, a, esn0, L = 4000, 400, 0.8, 12.0, 6
    bss, bfs = [], []
    for seed in range(4):
        x = (1 - 2 * np.random.default_rng(seed).integers(0, 2, n_sym)).astype(complex)
        r = _received(x, 1.5, a, esn0, np.random.default_rng(1500 + seed))
        r0, r1 = _branches(r, n_sym)
        nvar = float(np.mean(np.abs(r0) ** 2)) * 0.1
        bss.append(_ber_symbol_spaced(x, r0, train, L, nvar))
        bfs.append(_ber_fractional(x, r0, r1, train, L, nvar))
    mss, mfs = float(np.mean(bss)), float(np.mean(bfs))
    assert mfs < 0.6 * mss, f"T/2 {mfs:.4f} should beat symbol-spaced {mss:.4f} at half-symbol"


def test_t2_is_flat_across_fractional_delay_where_symbol_spaced_resonates():
    """Across integer→half→integer delay, T/2 barely moves; symbol-spaced has a resonance."""
    n_sym, train, a, esn0, L = 4000, 400, 0.8, 12.0, 6
    x = (1 - 2 * np.random.default_rng(2).integers(0, 2, n_sym)).astype(complex)
    ss, fs = [], []
    for d in (1.0, 1.5, 2.0):
        r = _received(x, d, a, esn0, np.random.default_rng(int(d * 1000) + 7))
        r0, r1 = _branches(r, n_sym)
        nvar = float(np.mean(np.abs(r0) ** 2)) * 0.1
        ss.append(_ber_symbol_spaced(x, r0, train, L, nvar))
        fs.append(_ber_fractional(x, r0, r1, train, L, nvar))
    ss, fs = np.array(ss), np.array(fs)
    # symbol-spaced degrades markedly at the half-symbol; T/2 stays within a tight band.
    assert ss[1] > 2.0 * ss[0], f"symbol-spaced should resonate at 1.5: {ss}"
    assert fs.max() < 2.5 * (fs.min() + 1e-6), f"T/2 should be flat across delay: {fs}"
    assert fs.max() < ss.max(), f"T/2 worst {fs.max():.4f} should beat symbol-spaced worst {ss.max():.4f}"
