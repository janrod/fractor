"""Quasi-cyclic LDPC code: expand an 802.11n base matrix, encode, inspect.

Phase 2 FEC engine (docs/design.md §7 Phase 2.2). Pairs with
:mod:`fec.bp_decoder` for decoding. The code is built once from a base matrix
and lifting size Z; ``encode`` is systematic (message bits recoverable directly
from the codeword's info columns).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .gf2 import systematic_generator
from .wifi_matrices import get_base_matrix

__all__ = ["LDPCCode", "expand_base_matrix"]


def expand_base_matrix(base: np.ndarray, z: int) -> np.ndarray:
    """Expand a QC base matrix into the full parity-check matrix H.

    Each entry ``s >= 0`` becomes a Z×Z identity cyclically right-shifted by
    ``s``; ``-1`` becomes an all-zero Z×Z block. Result is (rows*Z, cols*Z).
    """
    rows, cols = base.shape
    H = np.zeros((rows * z, cols * z), dtype=np.uint8)
    eye = np.eye(z, dtype=np.uint8)
    for i in range(rows):
        for j in range(cols):
            s = base[i, j]
            if s < 0:
                continue
            # Right circular shift of identity by s (row k has a 1 at (k+s)%z).
            block = np.roll(eye, s % z, axis=1)
            H[i * z : (i + 1) * z, j * z : (j + 1) * z] = block
    return H


@dataclass
class LDPCCode:
    """A systematic QC-LDPC code.

    Attributes
    ----------
    H: parity-check matrix (M, N) over GF(2).
    G: systematic generator (K, N).
    info_cols / parity_cols: codeword column partition.
    z: lifting size (for reference).
    """

    H: np.ndarray
    G: np.ndarray
    info_cols: np.ndarray
    parity_cols: np.ndarray
    z: int

    @classmethod
    def from_802_11n(cls, rate: str = "1/2") -> "LDPCCode":
        base, z = get_base_matrix(rate)
        H = expand_base_matrix(base, z)
        G, info_cols, parity_cols = systematic_generator(H)
        return cls(H=H, G=G, info_cols=info_cols, parity_cols=parity_cols, z=z)

    # ------------------------------------------------------------------ #
    @property
    def n(self) -> int:
        """Codeword length in bits."""
        return self.H.shape[1]

    @property
    def m(self) -> int:
        """Number of parity checks (rows of H)."""
        return self.H.shape[0]

    @property
    def k(self) -> int:
        """Message length in bits = N − rank(H)."""
        return self.G.shape[0]

    @property
    def rate(self) -> float:
        return self.k / self.n

    def encode(self, message: np.ndarray) -> np.ndarray:
        """Encode a length-K message (0/1) into a length-N codeword."""
        message = (np.asarray(message) & 1).astype(np.uint8)
        if message.shape[-1] != self.k:
            raise ValueError(f"message length {message.shape[-1]} != k={self.k}")
        return (message @ self.G) & 1

    def message_bits(self, codeword: np.ndarray) -> np.ndarray:
        """Extract the systematic message bits from a full codeword."""
        return np.asarray(codeword)[..., self.info_cols]

    def is_codeword(self, c: np.ndarray) -> bool:
        c = (np.asarray(c) & 1).astype(np.uint8)
        return not np.any((self.H @ c) & 1)

    def syndrome_weight(self, c: np.ndarray) -> int:
        c = (np.asarray(c) & 1).astype(np.uint8)
        return int(np.count_nonzero((self.H @ c) & 1))
