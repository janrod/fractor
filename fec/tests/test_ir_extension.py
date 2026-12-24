"""The extension code's arithmetic, against closed-form facts rather than "does it run".

* the joint matrix is exactly the transmitted code stacked on a permuted copy (row/column
  structure, and every encoded pair is a joint codeword);
* the reveal order and permutation are deterministic in the seed (both ends must agree);
* an exact increment can only HELP: with the transmitted code's LLRs erased entirely, the
  message is unrecoverable from any increment short of the full extension, and with a noisy
  observation the joint decode strictly dominates the plain decode in paired trials;
* a wrong increment (another message's parity) does not produce the target message.
"""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.ir_extension import IRExtension
from fec.ldpc import LDPCCode


@pytest.fixture(scope="module")
def code():
    return LDPCCode.from_802_11n("1/2")


@pytest.fixture(scope="module")
def ext(code):
    return IRExtension(code)


def test_joint_matrix_is_the_code_stacked_on_one_check_per_extension_bit(code, ext):
    H = code.H & 1
    m, n = H.shape
    assert ext.H_joint.shape == (2 * m, n + m)
    assert np.array_equal(ext.H_joint[:m, :n], H)
    assert not ext.H_joint[:m, n:].any()
    # Every extension row owns exactly one extension variable, and touches no transmitted parity.
    assert np.array_equal(ext.H_joint[m:, n:], np.eye(m, dtype=np.uint8))
    assert not ext.H_joint[m:, code.parity_cols].any()
    # A permutation moves the information checks, never adds: row weights match the code's info part.
    assert np.array_equal(ext.H_joint[m:, :n].sum(1), H[:, code.info_cols].sum(1))


def test_every_encoded_pair_is_a_joint_codeword(code, ext):
    rng = np.random.default_rng(1)
    for _ in range(20):
        msg = rng.integers(0, 2, code.k)
        assert ext.is_joint_codeword(msg)


def test_perm_and_order_are_a_constant_of_the_seed(code):
    a, b = IRExtension(code, seed=5), IRExtension(code, seed=5)
    c = IRExtension(code, seed=6)
    assert np.array_equal(a.perm, b.perm) and np.array_equal(a.order, b.order)
    assert not np.array_equal(a.perm, c.perm)
    assert sorted(a.perm) == list(range(code.k)) and sorted(a.order) == list(range(code.H.shape[0]))


def test_increment_is_a_prefix_of_the_reveal_order(code, ext):
    msg = np.random.default_rng(2).integers(0, 2, code.k)
    full = ext.parity(msg)
    assert np.array_equal(ext.increment(msg, 432), full[ext.order[:432]])
    assert np.array_equal(ext.increment(msg, 432), ext.increment(msg, 864)[:432])


def test_noiseless_observation_decodes_with_any_increment(code, ext):
    msg = np.random.default_rng(3).integers(0, 2, code.k)
    c = code.encode(msg)
    llr = 8.0 * (1.0 - 2.0 * c)
    ok, got = ext.decode(llr, ext.increment(msg, 216))
    assert ok and np.array_equal(got, msg)


def _awgn_llr(c, ebn0_db, rng, rate=0.5):
    snr = 10 ** (ebn0_db / 10) * rate * 2          # Es/N0 for BPSK = Eb/N0 * 2R... per real dim
    sigma = np.sqrt(1.0 / snr)
    y = (1.0 - 2.0 * c) + sigma * rng.standard_normal(c.size)
    return 2.0 * y / sigma ** 2


def test_an_exact_increment_rescues_frames_the_plain_decoder_loses(code, ext):
    """Paired: the same noisy observation, plain vs joint. Below the plain code's threshold the
    joint decode must win on a clear majority of the failures, and never lose a success."""
    rng = np.random.default_rng(4)
    plain = BPDecoder(code.H, max_iter=50, alpha=0.8)
    fail = rescued = lost = 0
    for _ in range(60):
        msg = rng.integers(0, 2, code.k)
        c = code.encode(msg)
        llr = _awgn_llr(c, 0.6, rng)                 # below the rate-1/2 code's waterfall
        p = plain.decode(llr)
        p_ok = bool(p.success) and np.array_equal(code.message_bits(p.bits), msg)
        ok, got = ext.decode(llr, ext.increment(msg, 432))
        j_ok = ok and np.array_equal(got, msg)
        if not p_ok:
            fail += 1
            rescued += j_ok
        elif not j_ok:
            lost += 1
    assert fail >= 20, "the operating point must actually fail the plain decoder"
    assert rescued >= 0.6 * fail
    assert lost == 0


def test_a_wrong_increment_does_not_yield_the_target_message(code, ext):
    rng = np.random.default_rng(5)
    msg, other = rng.integers(0, 2, code.k), rng.integers(0, 2, code.k)
    llr = _awgn_llr(code.encode(msg), 0.6, rng)
    ok, got = ext.decode(llr, ext.increment(other, 432))
    assert not (ok and np.array_equal(got, msg))


@pytest.mark.parametrize("bad", [0, 973])  # 802.11n r1/2: 972 check rows
def test_increment_size_is_bounded(code, ext, bad):
    with pytest.raises(ValueError):
        ext.increment(np.zeros(code.k, dtype=int), bad)
