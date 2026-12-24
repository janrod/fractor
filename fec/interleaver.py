"""Interleaver for the turbo loop (docs/design.md §7 Phase 2.4).

The FreeDV 700D lesson (design.md §3): LDPC without adequate interleaving does
*not* beat simple diversity on a fast-fading channel — a codeword's bits must be
spread across many independent fades. So interleaver depth is a first-class,
*swept* parameter tied to the Doppler-derived coherence time, never a fixed
constant. This module provides the mechanism; the depth is chosen by the Phase 2
sweeps, not here.

A pseudo-random interleaver (seeded permutation) is used rather than a classic
block interleaver: for a given length it spreads adjacent coded bits across the
whole block without the periodic structure a block interleaver can align with a
periodic fade. The permutation is reproducible from the length + seed, so the
receiver needs no side information.
"""

from __future__ import annotations

import numpy as np

from fec.wire_rng import wire_rng  # W-v5 B1: wire constants from frozen tables

__all__ = ["Interleaver"]


class Interleaver:
    """A reproducible pseudo-random bit/LLR interleaver.

    Parameters
    ----------
    length:
        Number of elements to permute (the coded block length).
    seed:
        Seed for the permutation.
    """

    def __init__(self, length: int, seed: int = 0xBEEF) -> None:
        self.length = length
        self.seed = seed
        rng = wire_rng(seed)
        self._perm = rng.permutation(length)
        self._inv = np.argsort(self._perm)

    def interleave(self, x: np.ndarray) -> np.ndarray:
        """Permute ``x`` (length must match)."""
        x = np.asarray(x)
        if x.shape[-1] != self.length:
            raise ValueError(f"length {x.shape[-1]} != interleaver {self.length}")
        return x[..., self._perm]

    def deinterleave(self, y: np.ndarray) -> np.ndarray:
        """Invert :meth:`interleave`."""
        y = np.asarray(y)
        if y.shape[-1] != self.length:
            raise ValueError(f"length {y.shape[-1]} != interleaver {self.length}")
        return y[..., self._inv]
