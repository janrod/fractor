"""Tests for GF(2) systematic-generator construction."""

from __future__ import annotations

import numpy as np

from fec.gf2 import gf2_rank, systematic_generator


def test_rank_small():
    H = np.array([[1, 0, 1], [0, 1, 1], [1, 1, 0]], dtype=np.uint8)  # rank 2 (rows sum=0)
    assert gf2_rank(H) == 2


def test_hamming_7_4_generator():
    # Hamming(7,4) parity check (columns are binary 1..7).
    H = np.array(
        [
            [1, 0, 1, 0, 1, 0, 1],
            [0, 1, 1, 0, 0, 1, 1],
            [0, 0, 0, 1, 1, 1, 1],
        ],
        dtype=np.uint8,
    )
    G, info_cols, parity_cols = systematic_generator(H)
    assert G.shape == (4, 7)
    # Every generator row is a codeword.
    assert not np.any((H @ G.T) & 1)
    # Systematic: message recoverable from info columns.
    rng = np.random.default_rng(0)
    for _ in range(20):
        m = rng.integers(0, 2, 4)
        c = (m @ G) & 1
        assert not np.any((H @ c) & 1)
        assert np.array_equal(c[info_cols], m)


def test_generator_spans_nullspace_dimension():
    rng = np.random.default_rng(1)
    H = rng.integers(0, 2, (6, 12)).astype(np.uint8)
    G, info_cols, parity_cols = systematic_generator(H)
    assert G.shape[0] == 12 - gf2_rank(H)
    assert not np.any((H @ G.T) & 1)
    assert info_cols.size + parity_cols.size == 12
