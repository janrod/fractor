"""Rate-compatible puncturing — trade coding for throughput on top of the mother code.

The project's LDPC (`fec/ldpc.py`) is a single systematic rate-1/2 802.11n code. On a
*good, high-SNR* channel (where the higher-order coherent turbo mode lives, the "speed
ceiling" of docs/archive/floor_mode_rethink.md) rate 1/2 leaves throughput on the table: the
channel can carry a weaker code. Puncturing gets a family of higher rates from the one
mother code — transmit only a subset of the coded bits; the decoder fills the dropped
positions with zero-LLR erasures and the same belief propagation recovers them while the
SNR allows.

Only **parity** bits are punctured, never the systematic (message) bits — so the payload
is always transmitted and the puncturing only weakens the parity budget. The kept-bit
set is deterministic (a fixed PN order over the parity columns) so the receiver
reconstructs the exact mask from the code and the target rate alone; no side
information per frame.

Effective rate = ``k / n_kept`` where ``n_kept = k + (n − k) − n_punctured``. E.g. on the
N=1944, k=972 code, keeping 1296 coded bits (dropping 648 of the 972 parity bits) gives
rate 3/4.
"""

from __future__ import annotations

import numpy as np

__all__ = ["Puncturer"]


class Puncturer:
    """Deterministic parity-puncturing to a target kept-length on a systematic code.

    Parameters
    ----------
    code:
        A systematic LDPC code (needs ``n``, ``k``, ``info_cols``, ``parity_cols``).
    n_kept:
        Number of coded bits to transmit (``k <= n_kept <= n``). Effective rate is
        ``k / n_kept``. Must leave all systematic bits (only parity is punctured).
    seed:
        PN seed for the parity-drop order (deterministic; receiver reproduces it).
    """

    def __init__(self, code, n_kept: int, seed: int = 0x5EED):
        self.n = int(code.n)
        self.k = int(code.k)
        if not (self.k <= n_kept <= self.n):
            raise ValueError(f"n_kept={n_kept} must be in [k={self.k}, n={self.n}]")
        self.n_kept = int(n_kept)
        n_punct = self.n - self.n_kept
        parity = np.asarray(code.parity_cols, dtype=int)
        if n_punct > parity.size:
            raise ValueError(
                f"cannot puncture {n_punct} bits; only {parity.size} parity bits exist "
                f"(min n_kept = {self.k + 0}; systematic bits are never punctured)")
        # Deterministic PN order over the parity columns; drop the first n_punct.
        order = np.random.default_rng(seed).permutation(parity)
        punctured = order[:n_punct]
        self.punctured_mask = np.zeros(self.n, dtype=bool)
        self.punctured_mask[punctured] = True
        self.kept_idx = np.where(~self.punctured_mask)[0]  # transmitted positions
        assert self.kept_idx.size == self.n_kept

    @property
    def rate(self) -> float:
        """Effective code rate ``k / n_kept``."""
        return self.k / self.n_kept

    def puncture(self, codeword: np.ndarray) -> np.ndarray:
        """Full length-``n`` codeword -> length-``n_kept`` transmitted bits."""
        codeword = np.asarray(codeword)
        return codeword[..., self.kept_idx]

    def depuncture(self, kept_llr: np.ndarray) -> np.ndarray:
        """Length-``n_kept`` LLRs -> full length-``n`` LLRs (0 at punctured positions).

        Zero LLR is the correct erasure prior for belief propagation: the decoder gets
        no channel evidence on a punctured bit and recovers it purely from parity.
        """
        kept_llr = np.asarray(kept_llr, dtype=float)
        full = np.zeros(self.n, dtype=float)
        full[self.kept_idx] = kept_llr
        return full

    @classmethod
    def from_kept(cls, code, kept_idx) -> "Puncturer":
        """A puncturer that transmits exactly ``kept_idx`` (in that order), for a code whose
        rate matching is part of its definition (`fec.nr_ldpc`: NR punctures 2Z *systematic*
        columns, which the PN parity order above never does). ``depuncture`` is unchanged:
        zero LLR at every column not sent."""
        self = cls.__new__(cls)
        self.n, self.k = int(code.n), int(code.k)
        self.kept_idx = np.asarray(kept_idx, dtype=int)
        self.n_kept = int(self.kept_idx.size)
        self.punctured_mask = np.ones(self.n, dtype=bool)
        self.punctured_mask[self.kept_idx] = False
        return self
