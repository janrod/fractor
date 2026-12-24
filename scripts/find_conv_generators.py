#!/usr/bin/env python3
"""Search for good rate-1/2 convolutional generators of a given constraint length.

The weak-signal deep-floor code (docs/archive/floor_mode_rethink.md) climbs the
constraint-length ladder — bigger K, bigger d_free, deeper error-free floor. Rather
than trust a printed generator table, this finds and **self-validates** generators:
a random search over pairs, each candidate screened by
:meth:`fec.convolutional.ConvCode.is_catastrophic` (rejecting infinite-error-
propagation codes) and ranked by the computed :meth:`~ConvCode.free_distance`. The
K=15 code shipped in ``STANDARD_POLYS`` ((0o75063, 0o56711), d_free=18) was found
this way and matches the known optimum.

Usage:
    python scripts/find_conv_generators.py [--K 15] [--samples 400] [--seed 0]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fec.convolutional import ConvCode

# Literature candidates worth checking directly (octal), in addition to the search.
CANDIDATES: dict[int, list[tuple[int, ...]]] = {
    14: [(0o21645, 0o37133), (0o37634, 0o25667)],
    15: [(0o75063, 0o56711), (0o63057, 0o44735)],
    17: [(0o272333, 0o217231), (0o313027, 0o231721)],
}


def evaluate(K: int, g0: int, g1: int) -> int | None:
    """d_free of a non-catastrophic (K; g0, g1) code, or None if unusable."""
    try:
        c = ConvCode(K, (g0, g1))
        if c.is_catastrophic():
            return None
        return c.free_distance()
    except Exception:
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--K", type=int, default=15)
    ap.add_argument("--samples", type=int, default=400)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    K = a.K
    top = 1 << (K - 1)  # MSB (current-input tap) set -> a true length-K code
    rng = np.random.default_rng(a.seed)
    found: list[tuple[int, int, int]] = []
    for g0, g1 in CANDIDATES.get(K, []):
        d = evaluate(K, g0, g1)
        if d:
            found.append((d, g0, g1))
    for _ in range(a.samples):
        # MSB and LSB set in both generators; random interior taps.
        g0 = top | (int(rng.integers(0, 1 << (K - 2))) << 1) | 1
        g1 = top | (int(rng.integers(0, 1 << (K - 2))) << 1) | 1
        d = evaluate(K, g0, g1)
        if d:
            found.append((d, g0, g1))
    found.sort(reverse=True)
    seen: set[tuple[int, int]] = set()
    print(f"K={K}: best non-catastrophic rate-1/2 generators (d_free, g0, g1 octal):")
    shown = 0
    for d, g0, g1 in found:
        if (g0, g1) in seen or (g1, g0) in seen:
            continue
        seen.add((g0, g1))
        print(f"  d_free={d:2d}  (0o{g0:o}, 0o{g1:o})")
        shown += 1
        if shown >= 8:
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
