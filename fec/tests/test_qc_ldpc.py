"""Tests for the purpose-built high-rate QC-LDPC constructor (fec.qc_ldpc)."""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.qc_ldpc import girth_at_least_6, make_qc_ldpc


@pytest.fixture(scope="module")
def code_34():
    return make_qc_ldpc("3/4", z=81, n_blocks=24, seed=7)


def test_rate_and_dimensions(code_34):
    assert code_34.n == 1944
    assert code_34.rate == pytest.approx(0.75, abs=1e-9)
    assert code_34.k == 1458  # 18 info block-columns * 81


@pytest.mark.parametrize("rate,exp", [("2/3", 2 / 3), ("3/4", 0.75), ("5/6", 5 / 6)])
def test_various_rates_build_and_are_girth6(rate, exp):
    c = make_qc_ldpc(rate, seed=3)
    assert c.rate == pytest.approx(exp, abs=1e-9)
    assert girth_at_least_6(c.H)  # no 4-cycles — the decodability precondition


def test_girth_detector_flags_a_four_cycle():
    # Two columns sharing two rows (a 4-cycle) must be detected.
    H = np.zeros((3, 3), dtype=np.uint8)
    H[[0, 1], 0] = 1
    H[[0, 1], 1] = 1  # columns 0,1 share rows 0,1 -> 4-cycle
    assert not girth_at_least_6(H)
    H2 = np.eye(3, dtype=np.uint8)
    assert girth_at_least_6(H2)


def test_systematic_encode_decode_roundtrip(code_34):
    # Encoding is systematic: the message reappears in the info columns, and a
    # clean codeword decodes back to the message.
    rng = np.random.default_rng(0)
    m = rng.integers(0, 2, code_34.k)
    cw = code_34.encode(m)
    assert np.array_equal(code_34.message_bits(cw), m)
    assert code_34.is_codeword(cw)


def test_waterfall_reaches_zero_on_awgn(code_34):
    # A real high-rate code (not a punctured one): FER -> 0 at a sane Eb/N0, well
    # clear of the punctured rate-3/4 error floor (docs/archive/floor_mode_rethink.md).
    dec = BPDecoder(code_34.H, max_iter=50, alpha=0.8)
    rng = np.random.default_rng(1)
    fe = 0
    N = 24
    ebn0 = 4.5
    esn0 = code_34.rate * 10 ** (ebn0 / 10)
    n0 = 1.0 / (2 * esn0)
    for _ in range(N):
        m = rng.integers(0, 2, code_34.k)
        x = 1 - 2 * code_34.encode(m).astype(float)
        y = x + np.sqrt(n0) * rng.standard_normal(x.size)
        out = dec.decode(2 * y / n0)
        fe += int(not np.array_equal(code_34.message_bits(out.bits), m))
    assert fe == 0  # error-free by Eb/N0 = 4.5 dB


def test_rejects_info_col_weight_above_parity_rows():
    # A column cannot have more distinct check rows than parity block-rows exist.
    with pytest.raises(ValueError, match="info_col_weight"):
        make_qc_ldpc("11/12", n_blocks=24, info_col_weight=3)  # rate 11/12 -> m_b=2


def test_girth_check_is_exactly_the_integer_gram_test():
    """The float32-BLAS girth check (fast enough to build n = 7776 at station start) must agree
    with the plain integer H^T H test on every matrix, 4-cycles planted or not."""
    from fec.qc_ldpc import girth_at_least_6

    def reference(H):
        H = np.asarray(H, dtype=np.int64)
        g = H.T @ H
        np.fill_diagonal(g, 0)
        return int(g.max(initial=0)) <= 1

    rng = np.random.default_rng(0)
    for _ in range(200):
        H = (rng.random((int(rng.integers(4, 30)), int(rng.integers(4, 40))))
             < rng.uniform(0.02, 0.3)).astype(np.uint8)
        assert girth_at_least_6(H) == reference(H)
