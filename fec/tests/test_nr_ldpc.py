"""Numerical tests for 5G NR base graphs 1 and 2 (`fec.nr_ldpc`), shortened and rate-matched.

Checked against the standard (TS 38.212 Table 5.3.2-1/-3) and against a closed-form limit: the
normal approximation to the finite-length bound for BPSK on AWGN (Polyanskiy-Poor-Verdú 2010),
which no code of this (n, k) can beat and a good one sits within ~1-1.5 dB of.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy.optimize import brentq
from scipy.stats import norm

from fec.bp_decoder import BPDecoder
from fec.gf2 import gf2_rank
from fec.nr_ldpc import BG1, BG2, base_graph_for, lifting_size, make_nr_bg2_code, make_nr_code
from fec.puncturer import Puncturer


def test_table_is_ts38212_base_graph_2():
    assert len(BG2) == 197                                     # nonzero entries of BG2
    assert {r for r, _c, _v in BG2} == set(range(42))
    assert max(c for _r, c, _v in BG2) == 51
    row0 = {c: v[0] for r, c, v in BG2 if r == 0}              # i_LS = 0, Table 5.3.2-3
    assert row0 == {0: 9, 1: 117, 2: 204, 3: 26, 6: 189, 9: 205, 10: 0, 11: 0}
    assert all(len(v) == 8 for _r, _c, v in BG2)


def test_table_is_ts38212_base_graph_1():
    """Table 5.3.2-2: 316 nonzero entries, 46 x 68, transcribed from py3gpp and checked against
    Sionna's copy entry for entry when it was added (2026-10-11)."""
    assert len(BG1) == 316
    assert {r for r, _c, _v in BG1} == set(range(46))
    assert max(c for _r, c, _v in BG1) == 67
    row0 = {c: v[0] for r, c, v in BG1 if r == 0}               # i_LS = 0
    assert row0 == {0: 250, 1: 69, 2: 226, 3: 159, 5: 100, 6: 10, 9: 59, 10: 229, 11: 110,
                    12: 191, 13: 9, 15: 195, 16: 23, 18: 190, 19: 35, 20: 239, 21: 31, 22: 1,
                    23: 0}
    assert all(len(v) == 8 for _r, _c, v in BG1)
    # The core parity block's double-diagonal structure: rows 0-3 own columns 22-25 only.
    assert {c for r, c, _v in BG1 if r < 4 and c >= 22} == {22, 23, 24, 25}


def test_the_graph_is_ts38212_s_own_rule():
    assert base_graph_for(972, 0.25) == 2       # rung 10
    assert base_graph_for(972, 0.5) == 2        # small, r <= 0.67
    assert base_graph_for(1458, 0.75) == 1      # rung 0's rate: above 0.67
    assert base_graph_for(3888, 0.5) == 1       # the 4x codewords: above 3824 bits
    assert base_graph_for(200, 0.9) == 2        # k <= 292 is always base graph 2


def test_rung_22s_code_is_unchanged_by_the_family_builder():
    """`get_code("nr-1/4")` now goes through the rule; on rung 10 it must still be BG2 exactly."""
    from modem.turbo_qam import get_code
    a, b = get_code("nr-1/4"), make_nr_bg2_code(972, 3888)
    assert a.base_graph == 2
    assert np.array_equal(a.H, b.H) and np.array_equal(a.tx_idx, b.tx_idx)


def test_lifting_size_is_the_smallest_in_the_eight_sets():
    assert lifting_size(972) == (104, 6)      # 104 = 13·2³, set a = 13; 96 < 97.2
    assert lifting_size(2916) == (320, 2)     # 320 = 5·2⁶; 288 < 291.6
    assert lifting_size(960) == (96, 1)       # exact fit, 96 = 3·2⁵


@pytest.mark.parametrize("k,n_tx", [(972, 2916), (972, 3888), (972, 1944), (1458, 1944),
                                    pytest.param(2916, 8748, marks=pytest.mark.slow),
                                    pytest.param(3888, 7776, marks=pytest.mark.slow)])
def test_shortened_rate_matched_code_is_a_valid_code(k, n_tx):
    c = make_nr_code(k, n_tx)
    assert c.k == k and c.tx_idx.size == n_tx
    assert gf2_rank(c.H) == c.n - k                    # full rank: k is the code's real dimension
    rng = np.random.default_rng(5)
    msgs = rng.integers(0, 2, (16, k))
    cws = c.encode(msgs)
    assert not np.any((cws.astype(int) @ c.H.T.astype(int)) % 2)   # every word satisfies H
    assert np.array_equal(c.message_bits(cws), msgs)                # systematic, first k columns
    assert c.tx_idx.min() == 2 * c.z                   # the 2Z systematic columns never go out
    p = Puncturer.from_kept(c, c.tx_idx)
    llr = p.depuncture(np.ones(n_tx))
    assert llr.size == c.n and np.count_nonzero(llr) == n_tx


def _na_threshold_esn0_db(n: int, k: int, eps: float = 0.1) -> float:
    """Es/N0 at which the normal approximation gives FER eps for BPSK on AWGN."""
    x, w = np.polynomial.hermite_e.hermegauss(200)
    w = w / w.sum()

    def cap_disp(db):
        sig = np.sqrt(1 / (2 * 10 ** (db / 10)))
        i = 1 - np.log2(1 + np.exp(-2 * (1 + sig * x) / sig ** 2))
        c = (w * i).sum()
        return c, (w * (i - c) ** 2).sum()

    f = lambda db: n * cap_disp(db)[0] - np.sqrt(n * cap_disp(db)[1]) * norm.isf(eps) \
        + 0.5 * np.log2(n) - k
    return brentq(f, -15, 10)


@pytest.mark.slow
def test_rate_third_code_sits_within_two_db_of_the_finite_length_bound():
    """FER ≤ 0.1 at 2 dB above the bound, and no decode 0.5 dB BELOW it (no code can)."""
    c = make_nr_bg2_code(972, 2916)
    bound = _na_threshold_esn0_db(2916, 972)
    assert bound == pytest.approx(-4.99, abs=0.05)
    dec = BPDecoder(c.H, max_iter=25, alpha=0.8)
    rng = np.random.default_rng(20261008)

    def fer(esn0_db, blocks):
        sig = np.sqrt(1 / (2 * 10 ** (esn0_db / 10)))
        bad = 0
        for _ in range(blocks):
            m = rng.integers(0, 2, c.k)
            x = 1 - 2 * c.encode(m)[c.tx_idx].astype(float)
            llr = np.zeros(c.n)
            llr[c.tx_idx] = 2 * (x + sig * rng.standard_normal(x.size)) / sig ** 2
            bad += int(np.any(c.message_bits(dec.decode(llr).bits) != m))
        return bad / blocks

    assert fer(bound + 2.0, 100) <= 0.10
    assert fer(bound - 0.5, 20) == 1.0
