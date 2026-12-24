"""`OTALink._fine_timing` vectorised == the scalar scan it replaced.

The fine-timing scan was a Python ``for`` over ~5360 candidate offsets, each calling
``np.vdot`` on the 60-120-symbol PN preamble; it was the hottest single subsystem of a
receive. The vectorised form must agree with the loop *exactly* on the chosen offset,
because that offset is the frame start every subsequent symbol instant is measured from
— a one-sample slip is a different decode, not a slightly worse one.

Three semantics carry the equivalence and each is asserted here rather than assumed:

* the loop ``break``s at the first offset whose last correlation tap falls past the end
  of ``mf``, so only the prefix of the window is scored (sizes straddling that boundary);
* ties keep the FIRST maximum (``c > best_c`` is strict) and ``np.argmax`` agrees —
  reachable in practice because the correlation is quantised by a +-1 PN;
* an empty scan returns the loop's untouched initialiser ``(lo, -1.0)``.

The peak correlation itself is compared to a relative tolerance, not bitwise: BLAS sums a
matrix-vector product in a different order than 5360 separate ``zdotc`` calls, which is a
~1-ULP difference (measured max 7.1e-15 absolute, 3.8e-16 relative, on the three bench
captures). No vectorised formulation reproduces per-call ``vdot`` bitwise — matmul,
einsum, multiply-and-sum and shifted-slice accumulation each match it on only 16-47% of
offsets — so the offset, not the float, is what is held exact.
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.phy import RungLink


def _scalar_fine_timing(ota, mf: np.ndarray, coarse: int) -> tuple[int, float]:
    """The pre-vectorisation scan, verbatim, as the oracle."""
    pm, cfg = ota.pm, ota.turbo.cfg
    sps = pm.sps
    tpre = ota.turbo._pn(cfg.preamble_len, 0).astype(complex)
    centre = coarse + ota.preamble_symbols * sps
    lo = max(0, coarse - 4 * sps)
    hi = centre + 8 * sps
    best_s, best_c = lo, -1.0
    for s in range(lo, hi):
        idx = s + sps * np.arange(cfg.preamble_len)
        if idx[-1] >= mf.size:
            break
        c = abs(np.vdot(tpre, mf[idx]))
        if c > best_c:
            best_c, best_s = c, s
    return best_s, best_c


@pytest.fixture(scope="module")
def ota():
    # Rung 0's geometry (sps 20, 60-symbol PN); rung 3 doubles the PN and is covered by
    # the bench-capture gate rather than here, where the oracle loop costs seconds.
    return RungLink(0, frac_spaced=True).ota


def _geometry(ota, coarse: int) -> tuple[int, int, int]:
    sps, plen = ota.pm.sps, ota.turbo.cfg.preamble_len
    lo = max(0, coarse - 4 * sps)
    hi = coarse + ota.preamble_symbols * sps + 8 * sps
    return lo, hi, sps * (plen - 1)          # lo, hi, correlation tail


def test_matches_scalar_scan_on_a_noise_like_capture(ota):
    """Same offset, same peak to 1 ULP, on a full-width scan."""
    rng = np.random.default_rng(20260913)
    coarse = 1000
    _lo, hi, tail = _geometry(ota, coarse)
    mf = rng.standard_normal(hi + tail + 64) + 1j * rng.standard_normal(hi + tail + 64)
    s_new, c_new = ota._fine_timing(mf, coarse)
    s_ref, c_ref = _scalar_fine_timing(ota, mf, coarse)
    assert s_new == s_ref
    assert c_new == pytest.approx(c_ref, rel=1e-12)


def test_truncation_boundary_matches_the_loops_break(ota):
    """The loop breaks (not continues) when the correlation tail runs off the end."""
    rng = np.random.default_rng(11)
    coarse = 600
    lo, hi, tail = _geometry(ota, coarse)
    for n in (0, 1, tail, tail + 1, lo + tail, lo + tail + 1, lo + tail + 2,
              hi + tail - 2, hi + tail - 1, hi + tail, hi + tail + 1):
        n = max(0, n)
        mf = rng.standard_normal(n) + 1j * rng.standard_normal(n)
        s_new, c_new = ota._fine_timing(mf, coarse)
        s_ref, c_ref = _scalar_fine_timing(ota, mf, coarse)
        assert s_new == s_ref, f"offset differs at mf.size={n}"
        assert c_new == pytest.approx(c_ref, rel=1e-12), f"peak differs at mf.size={n}"


def test_empty_scan_returns_the_loops_initialiser(ota):
    """Too short to score even one offset: (lo, -1.0), with no exception."""
    coarse = 600
    lo, _hi, tail = _geometry(ota, coarse)
    mf = np.zeros(lo + tail, dtype=complex)   # one sample short of the first offset
    assert ota._fine_timing(mf, coarse) == (lo, -1.0)
    assert _scalar_fine_timing(ota, mf, coarse) == (lo, -1.0)


def test_exact_tie_keeps_the_first_offset(ota):
    """A constant matched filter ties every offset; both forms keep the earliest."""
    coarse = 600
    lo, hi, tail = _geometry(ota, coarse)
    mf = np.ones(hi + tail + 4, dtype=complex)
    s_new, c_new = ota._fine_timing(mf, coarse)
    s_ref, c_ref = _scalar_fine_timing(ota, mf, coarse)
    assert s_new == s_ref == lo
    assert c_new == pytest.approx(c_ref, rel=1e-12)


def test_conjugates_the_preamble_not_the_signal(ota):
    """`np.vdot(tpre, x)` conjugates its FIRST argument.

    Getting it backwards still returns plausible magnitudes, so pin it: a matched filter
    built as the PN itself must peak at |sum |tpre|^2| = preamble_len, which only holds
    when the preamble is the conjugated operand.
    """
    sps, plen = ota.pm.sps, ota.turbo.cfg.preamble_len
    tpre = ota.turbo._pn(plen, 0).astype(complex)
    coarse = 600
    lo, hi, tail = _geometry(ota, coarse)
    mf = np.zeros(hi + tail + 4, dtype=complex)
    plant = lo + 137                          # an arbitrary in-window offset
    mf[plant + sps * np.arange(plen)] = tpre
    s_new, c_new = ota._fine_timing(mf, coarse)
    assert s_new == plant
    assert c_new == pytest.approx(float(np.sum(np.abs(tpre) ** 2)), rel=1e-9)
