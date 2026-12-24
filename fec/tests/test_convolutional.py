"""Convolutional codec (fec.convolutional): encoder/Viterbi correctness + coding gain."""

from __future__ import annotations

import math

import numpy as np
import pytest

from fec.convolutional import STANDARD_POLYS, ConvCode


def _llr_from_bits(coded: np.ndarray, mag: float = 20.0) -> np.ndarray:
    """Confident LLRs from known coded bits (LLR > 0 => bit 0)."""
    return (1.0 - 2.0 * coded) * mag


@pytest.mark.parametrize("name", list(STANDARD_POLYS))
def test_encoded_length(name):
    code = ConvCode.named(name)
    k = 50
    assert code.encoded_len(k) == (k + code.m) * code.n
    msg = np.random.default_rng(0).integers(0, 2, k)
    assert code.encode(msg).size == code.encoded_len(k)


@pytest.mark.parametrize(
    "name,expected_dfree",
    [("k7_r12", 10), ("k9_r12", 12), ("k7_r13", 15), ("k9_r13", 18), ("k7_r14", 20),
     ("k11_r12", 14), ("k13_r12", 16), ("k15_r12", 18)],
)
def test_free_distance_matches_table(name, expected_dfree):
    """The computed d_free matches the textbook value (catches a bad generator)."""
    assert ConvCode.named(name).free_distance() == expected_dfree


def test_no_standard_code_is_catastrophic():
    """Every code shipped in STANDARD_POLYS must be non-catastrophic."""
    for name in STANDARD_POLYS:
        assert not ConvCode.named(name).is_catastrophic(), name


def test_catastrophic_code_is_detected():
    """A shared-factor generator pair is catastrophic and must be flagged.

    g0 = D+1 (0o6) and g1 = D^2+1 = (D+1)^2 (0o5) share the factor (D+1), the
    textbook catastrophic condition (a finite channel-error burst -> unbounded
    decoded errors). This guards the generator search in find_gens.
    """
    assert ConvCode(3, (0o6, 0o5)).is_catastrophic()


@pytest.mark.parametrize("name", ["k7_r12", "k9_r12", "k7_r13", "k9_r13", "k7_r14", "k15_r12"])
def test_noiseless_roundtrip(name):
    code = ConvCode.named(name)
    rng = np.random.default_rng(1)
    for _ in range(5):
        msg = rng.integers(0, 2, 80)
        coded = code.encode(msg)
        dec = code.decode_soft(_llr_from_bits(coded))
        assert np.array_equal(dec, msg)


def test_encoder_terminates_in_zero_state():
    """The flush tail must drive the register back to the all-zero state."""
    code = ConvCode.named("k7_r12")
    msg = np.random.default_rng(2).integers(0, 2, 40)
    bits = np.concatenate([msg, np.zeros(code.m, dtype=int)])
    state = 0
    for u in bits:
        state = int(code._t.next_state[state, u])
    assert state == 0


def test_corrects_bit_errors_within_capacity():
    """A few well-separated flipped coded bits still decode (isolated errors are
    each far below the free distance, so Viterbi recovers)."""
    code = ConvCode.named("k9_r12")  # dfree = 12
    rng = np.random.default_rng(3)
    msg = rng.integers(0, 2, 100)
    coded = code.encode(msg)  # 216 coded bits
    llr = _llr_from_bits(coded, mag=8.0)
    for pos in (10, 90, 180):  # isolated single-bit errors, well within range
        llr[pos] = -llr[pos]
    assert np.array_equal(code.decode_soft(llr), msg)


def test_awgn_coding_gain():
    """Soft Viterbi gives a large coding gain over uncoded BPSK at a modest Eb/N0.

    Rate-1/2 code: coded bit energy is halved at fixed Eb, so the channel is run at
    Es/N0 = Eb/N0 + 10log10(rate). The coded BER must still be far below uncoded.
    """
    code = ConvCode.named("k7_r12")
    rng = np.random.default_rng(4)
    ebn0_db = 3.0
    ebn0 = 10 ** (ebn0_db / 10)
    sigma = 1.0 / np.sqrt(2 * ebn0 * code.rate)  # per coded-bit noise (Es = rate·Eb)
    nbits = 4000
    errs = 0
    for _ in range(4):
        msg = rng.integers(0, 2, nbits)
        coded = code.encode(msg)
        tx = 1.0 - 2.0 * coded  # bit0 -> +1
        y = tx + sigma * rng.standard_normal(tx.size)
        llr = 2.0 * y / sigma**2
        errs += int(np.count_nonzero(code.decode_soft(llr) != msg))
    coded_ber = errs / (4 * nbits)
    uncoded_ber = 0.5 * math.erfc(math.sqrt(ebn0))  # uncoded BPSK at same Eb/N0
    assert coded_ber < uncoded_ber / 10
    assert coded_ber < 1e-3


def test_longer_constraint_is_stronger():
    """Coding gain comes from constraint length, not rate: at a fixed Eb/N0, K=9
    r=1/2 (dfree 12) beats K=7 r=1/2 (dfree 10). (Lower rate at the same K only
    trades bps for bandwidth at ~equal Eb/N0 -- the reason repetition saturates.)"""
    rng = np.random.default_rng(5)
    ebn0 = 10 ** (3.0 / 10)
    nbits = 4000

    def ber(code):
        sigma = 1.0 / np.sqrt(2 * ebn0 * code.rate)
        errs = 0
        for _ in range(3):
            msg = rng.integers(0, 2, nbits)
            coded = code.encode(msg)
            y = (1.0 - 2.0 * coded) + sigma * rng.standard_normal(code.encoded_len(nbits))
            errs += int(np.count_nonzero(code.decode_soft(2 * y / sigma**2) != msg))
        return errs / (3 * nbits)

    assert ber(ConvCode.named("k9_r12")) < ber(ConvCode.named("k7_r12"))
