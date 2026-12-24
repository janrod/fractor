"""Purpose-built quasi-cyclic LDPC codes at arbitrary rate — the speed ceiling's FEC.

The project's stock code is the 802.11n **rate-1/2** QC-LDPC (`fec/ldpc.py`). Puncturing
it for higher rate works to ~3/5 and then hits an error floor (dropping most of the
parity starves belief propagation — docs/archive/floor_mode_rethink.md). To push the coherent
*speed* ceiling toward PACTOR-4's ~5.5 kbps we need genuinely high-rate codes, because at
a fixed throughput a **lower constellation with a real high-rate code is more SNR-efficient
than a high constellation with a low-rate code** (e.g. 16-QAM r=3/4 reaches the same bits/s
as 64-QAM r=1/2 at several dB less SNR). This module constructs those codes.

Construction — a lifted protograph with 4-cycle-free circulant shifts:

- A base connectivity of ``m_b × n_b`` blocks, each lifted to a ``Z×Z`` circulant
  (a cyclically shifted identity), so the code is quasi-cyclic. The parity part is a
  bi-diagonal (dual-diagonal) staircase — invertible, so the code is full-rank and
  systematic; the information part carries a fixed column weight of random rows.
- Every non-zero block gets a circulant *shift* chosen so that no two columns sharing two
  rows produce equal shift-differences — the condition for **girth ≥ 6** (no 4-cycles),
  the first requirement of a decodable LDPC. The shift search is deterministic from
  ``seed`` and self-checked: :func:`girth_at_least_6` verifies the finished matrix.

This is a clean-sheet code, not a transcribed standard one — every property (rate, girth,
rank, waterfall) is measured here, never assumed. See `fec/tests/test_qc_ldpc.py` and
`scripts/run_highrate_ldpc_validation.py`.
"""

from __future__ import annotations

import numpy as np

from fec.wire_rng import wire_rng  # W-v5 B1: wire constants from frozen tables

from .gf2 import systematic_generator
from .ldpc import LDPCCode, expand_base_matrix

__all__ = ["make_qc_ldpc", "girth_at_least_6"]


def _four_cycle_free(base: np.ndarray, present: np.ndarray, z: int) -> bool:
    """No 4-cycle among the currently-assigned blocks (``present`` marks assigned).

    A 4-cycle needs two rows r1,r2 and two columns c1,c2 all with non-zero blocks and
    ``s[r1,c1]-s[r1,c2] ≡ s[r2,c1]-s[r2,c2] (mod Z)``. We check every such column pair;
    the shift-differences are compared **mod Z** (two diffs differing by Z are the same
    cyclic shift, hence a real 4-cycle).
    """
    m, n = base.shape
    for c1 in range(n):
        for c2 in range(c1 + 1, n):
            rows = np.where(present[:, c1] & present[:, c2])[0]
            if rows.size < 2:
                continue
            diffs = (base[rows, c1] - base[rows, c2]) % z
            if np.unique(diffs).size < rows.size:  # a repeated diff => a 4-cycle
                return False
    return True


def girth_at_least_6(H: np.ndarray) -> bool:
    """True if the Tanner graph of ``H`` has no 4-cycle (girth ≥ 6).

    A 4-cycle is two variable nodes sharing two check nodes: two columns of ``H`` that
    overlap in ≥ 2 rows. Checked directly on the full matrix (H^T H off-diagonal ≤ 1).
    """
    # float32 through BLAS, exact: every entry of H^T H is a count of shared rows, an integer far
    # below 2**24. The former int64 product ran without BLAS and took tens of minutes at
    # n = 7776 (the N4 long codewords, `g1_chain_diversity_2026-10-10.md`); the result is
    # identical (pinned in `fec/tests/test_qc_ldpc.py`).
    Hf = np.asarray(H, dtype=np.float32)
    gram = Hf.T @ Hf  # (N,N); off-diagonal (c1,c2) = # checks shared by columns c1,c2
    np.fill_diagonal(gram, 0)
    return float(gram.max(initial=0)) <= 1.0


def make_qc_ldpc(rate: str = "3/4", z: int = 81, n_blocks: int = 24,
                 info_col_weight: int = 3, seed: int = 0xC0DE,
                 max_tries: int = 4000) -> LDPCCode:
    """Build a systematic QC-LDPC code of the given rate, girth ≥ 6.

    Parameters
    ----------
    rate:
        Target rate as ``"num/den"`` (e.g. ``"2/3"``, ``"3/4"``). Sets the number of
        parity block-rows ``m_b = round(n_blocks·(1−rate))``; the realised rate is
        ``k/n`` from the systematic generator (≥ target; a rank-deficient H raises it).
    z:
        Circulant lift size; ``n = z·n_blocks``.
    n_blocks:
        Base-matrix columns. ``n = z·n_blocks`` (default 24 → n=1944 at z=81).
    info_col_weight:
        Column weight of the information part (parity part is bi-diagonal, weight ≈ 2).
    seed, max_tries:
        PN seed and per-block shift-search budget for 4-cycle avoidance.

    Returns
    -------
    A :class:`~fec.ldpc.LDPCCode` with the constructed H (girth ≥ 6, systematic G).
    """
    num, den = (int(x) for x in rate.split("/"))
    m_b = int(round(n_blocks * (1 - num / den)))
    if not (1 <= m_b < n_blocks):
        raise ValueError(f"rate {rate} gives m_b={m_b}, out of range for n_blocks={n_blocks}")
    if info_col_weight > m_b:
        raise ValueError(
            f"info_col_weight={info_col_weight} exceeds the {m_b} parity block-rows at rate "
            f"{rate}; a column can't have more distinct check rows than exist "
            f"(lower info_col_weight or the rate)")
    k_b = n_blocks - m_b
    rng = wire_rng(seed)

    # Base connectivity (m_b × n_b): info columns [0..k_b) with `info_col_weight` random
    # rows; parity columns [k_b..n_b) as a bi-diagonal staircase (col j -> rows j, j-1).
    base = np.full((m_b, n_blocks), -1, dtype=np.int64)
    present = np.zeros((m_b, n_blocks), dtype=bool)
    for c in range(k_b):
        rows = rng.choice(m_b, size=info_col_weight, replace=False)
        present[rows, c] = True
    for j in range(m_b):
        c = k_b + j
        present[j, c] = True
        if j > 0:
            present[j - 1, c] = True

    # Assign a girth-6-safe circulant shift to each present block, column by column.
    order = list(range(n_blocks))
    for c in order:
        rows = np.where(present[:, c])[0]
        for r in rows:
            placed = False
            for _ in range(max_tries):
                base[r, c] = int(rng.integers(0, z))
                # only blocks assigned so far participate in the check
                assigned = base >= 0
                if _four_cycle_free(np.where(assigned, base, 0), assigned, z):
                    placed = True
                    break
            if not placed:
                raise RuntimeError(
                    f"could not place a 4-cycle-free shift at ({r},{c}); "
                    f"try a different seed or larger z")

    H = expand_base_matrix(base, z)
    if not girth_at_least_6(H):  # self-check the finished matrix
        raise RuntimeError("constructed H has a 4-cycle despite the guard (bug)")
    G, info_cols, parity_cols = systematic_generator(H)
    return LDPCCode(H=H, G=G, info_cols=info_cols, parity_cols=parity_cols, z=z)
