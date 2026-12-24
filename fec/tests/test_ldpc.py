"""Tests for the 802.11n QC-LDPC code construction.

The girth-6 check is also the integrity check on the base-matrix transcription:
a mis-typed shift value would almost certainly create a length-4 cycle.
"""

from __future__ import annotations

import numpy as np

from fec.ldpc import LDPCCode, expand_base_matrix
from fec.wifi_matrices import BASE_MATRIX_R12, Z_R12


def test_expand_shapes_and_block_structure():
    base = np.array([[0, -1], [1, 0]])
    H = expand_base_matrix(base, 3)
    assert H.shape == (6, 6)
    # -1 block is all zero.
    assert not H[0:3, 3:6].any()
    # shift-0 block is identity.
    assert np.array_equal(H[0:3, 0:3], np.eye(3, dtype=np.uint8))
    # shift-1 block is identity right-rolled by 1.
    assert np.array_equal(H[3:6, 0:3], np.roll(np.eye(3, dtype=np.uint8), 1, axis=1))


def test_802_11n_dimensions():
    code = LDPCCode.from_802_11n("1/2")
    assert code.n == 1944
    assert code.m == 972
    assert code.k == 972
    assert abs(code.rate - 0.5) < 1e-9
    assert code.z == Z_R12


def test_systematic_encode_roundtrip():
    code = LDPCCode.from_802_11n("1/2")
    rng = np.random.default_rng(0)
    m = rng.integers(0, 2, code.k)
    c = code.encode(m)
    assert code.is_codeword(c)
    assert np.array_equal(code.message_bits(c), m)


def test_generator_satisfies_parity():
    code = LDPCCode.from_802_11n("1/2")
    assert not np.any((code.H @ code.G.T) & 1)


def test_base_matrix_row_weights_are_7_or_8():
    weights = (BASE_MATRIX_R12 >= 0).sum(axis=1)
    assert set(np.unique(weights)).issubset({7, 8})


def test_girth_at_least_6_no_length_4_cycles():
    # Two variables sharing >= 2 checks would be a length-4 cycle. 802.11n codes
    # are girth-6, so the max shared-check count between distinct columns is 1.
    code = LDPCCode.from_802_11n("1/2")
    H = code.H.astype(np.int32)
    overlap = H.T @ H  # (N,N): shared checks between column pairs
    np.fill_diagonal(overlap, 0)
    assert overlap.max() <= 1


def test_high_degree_column_present():
    # 802.11n rate-1/2 has a very-high-degree first data column (degree 11);
    # a good integrity signal that the matrix is the real one.
    col_deg = (BASE_MATRIX_R12 >= 0).sum(axis=0)
    assert col_deg.max() >= 11
