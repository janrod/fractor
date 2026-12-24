"""Tests for the turbo-loop interleaver."""

from __future__ import annotations

import numpy as np
import pytest

from fec.interleaver import Interleaver


def test_roundtrip_is_identity():
    il = Interleaver(1000, seed=3)
    x = np.arange(1000)
    assert np.array_equal(il.deinterleave(il.interleave(x)), x)


def test_is_a_permutation():
    il = Interleaver(500, seed=9)
    x = np.arange(500)
    assert sorted(il.interleave(x).tolist()) == list(range(500))


def test_actually_permutes_llrs():
    il = Interleaver(2000, seed=1)
    x = np.linspace(-5, 5, 2000)
    y = il.interleave(x)
    assert not np.array_equal(x, y)
    assert np.allclose(np.sort(x), np.sort(y))


def test_reproducible_from_seed():
    a = Interleaver(300, seed=7).interleave(np.arange(300))
    b = Interleaver(300, seed=7).interleave(np.arange(300))
    assert np.array_equal(a, b)


def test_length_mismatch_raises():
    il = Interleaver(100, seed=0)
    with pytest.raises(ValueError):
        il.interleave(np.arange(99))
