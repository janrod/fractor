"""GF(2) linear algebra for LDPC encoding.

Just enough to turn a parity-check matrix H into a systematic generator: find a
generator G (K×N) whose rows span the null space of H, arranged so the message
bits sit in identifiable columns. Used once at code-construction time, so
clarity beats speed.
"""

from __future__ import annotations

import numpy as np

__all__ = ["systematic_generator", "gf2_rank"]


def _row_reduce(H: np.ndarray) -> tuple[np.ndarray, list[int]]:
    """Gauss-Jordan reduce H over GF(2). Returns (reduced, pivot_columns).

    The reduced matrix has a leading identity across its pivot columns/rows.
    """
    H = (np.asarray(H) & 1).astype(np.uint8).copy()
    m, n = H.shape
    pivots: list[int] = []
    r = 0
    for c in range(n):
        if r >= m:
            break
        rows = np.nonzero(H[r:, c])[0]
        if rows.size == 0:
            continue
        pr = r + rows[0]
        if pr != r:
            H[[r, pr]] = H[[pr, r]]
        # Eliminate this column from every other row (full Gauss-Jordan).
        col = H[:, c].copy().astype(bool)
        col[r] = False
        H[col] ^= H[r]
        pivots.append(c)
        r += 1
    return H, pivots


def gf2_rank(H: np.ndarray) -> int:
    _, pivots = _row_reduce(H)
    return len(pivots)


def systematic_generator(H: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build a systematic generator for the code with parity-check matrix H.

    Returns ``(G, info_cols, parity_cols)`` such that:

      * ``G`` is (K, N) over GF(2), K = N − rank(H);
      * every row of ``G`` is a codeword: ``(H @ G.T) % 2 == 0``;
      * for a message ``m`` (length K), ``c = (m @ G) % 2`` is a codeword with
        ``c[info_cols] == m`` (systematic in the info columns).

    Works for any H (handles rank-deficient H, as some QC-LDPC matrices are, by
    using the true rank rather than assuming full rank).
    """
    H = (np.asarray(H) & 1).astype(np.uint8)
    m, n = H.shape
    reduced, pivots = _row_reduce(H)
    rank = len(pivots)
    pivot_set = set(pivots)
    info_cols = np.array([c for c in range(n) if c not in pivot_set], dtype=int)
    parity_cols = np.array(pivots, dtype=int)
    k = info_cols.size

    # For pivot row i (pivot column pivots[i]): c[pivots[i]] = sum_j reduced[i,j]*m_j
    # over info columns j. So G has I_K on info columns and reduced[:rank, info]
    # transposed onto the parity columns.
    G = np.zeros((k, n), dtype=np.uint8)
    G[np.arange(k), info_cols] = 1
    if rank > 0:
        G[:, parity_cols] = reduced[:rank][:, info_cols].T & 1
    return G, info_cols, parity_cols
