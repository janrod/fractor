"""Tests for rate-compatible parity puncturing (fec.puncturer)."""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.ldpc import LDPCCode
from fec.puncturer import Puncturer


@pytest.fixture(scope="module")
def code():
    return LDPCCode.from_802_11n("1/2")


def test_rate_and_lengths(code):
    p = Puncturer(code, 1296, seed=1)
    assert p.n_kept == 1296
    assert abs(p.rate - code.k / 1296) < 1e-12
    assert abs(p.rate - 0.75) < 1e-9
    assert p.kept_idx.size == 1296
    assert p.punctured_mask.sum() == code.n - 1296


def test_systematic_bits_never_punctured(code):
    # The whole point of rate-compatible puncturing here: payload always transmitted.
    for n_kept in (1296, 1458, 1620, 1000):
        p = Puncturer(code, n_kept, seed=n_kept)
        assert not p.punctured_mask[code.info_cols].any()


def test_puncture_depuncture_roundtrip(code):
    p = Puncturer(code, 1296, seed=2)
    cw = code.encode(np.random.default_rng(0).integers(0, 2, code.k))
    kept = p.puncture(cw)
    assert kept.size == 1296
    full = p.depuncture(kept.astype(float))
    assert full.size == code.n
    assert np.array_equal(full[p.kept_idx], kept)  # kept positions preserved
    assert np.all(full[p.punctured_mask] == 0.0)  # punctured -> erasure (0 LLR)


def test_deterministic_from_seed(code):
    a = Puncturer(code, 1296, seed=7)
    b = Puncturer(code, 1296, seed=7)
    assert np.array_equal(a.kept_idx, b.kept_idx)  # receiver reproduces the mask
    c = Puncturer(code, 1296, seed=8)
    assert not np.array_equal(a.kept_idx, c.kept_idx)


def test_rejects_out_of_range(code):
    with pytest.raises(ValueError):
        Puncturer(code, code.n + 1)  # can't keep more than n
    with pytest.raises(ValueError):
        Puncturer(code, code.k - 1)  # would puncture systematic bits


def test_punctured_code_still_decodes_at_high_snr(code):
    """A rate-3/4 punctured codeword decodes bit-exact on a clean AWGN-ish channel:
    the depuncture-to-erasure path feeds valid channel LLRs to belief propagation."""
    p = Puncturer(code, 1296, seed=3)
    dec = BPDecoder(code.H, max_iter=50, alpha=0.8)
    rng = np.random.default_rng(4)
    m = rng.integers(0, 2, code.k)
    cw = code.encode(m)
    kept = p.puncture(cw)
    # strong LLRs (high SNR): +/-8 with the correct sign (LLR>0 => bit 0)
    kept_llr = np.where(kept == 0, 8.0, -8.0) + 0.5 * rng.standard_normal(kept.size)
    out = dec.decode(p.depuncture(kept_llr))
    assert out.success
    assert np.array_equal(code.message_bits(out.bits), m)
