"""A-priori (known-bit) decoding — the type, the trellis constraint, and its two guarantees.

The lever is docs/reference/prior_art_phy.md §4 (WSJT-X AP decoding). What is tested here
is the **mechanism**, numerically and against controls, not the dB — the dB is
``scripts/run_known_bits_rung16.py`` and ``docs/bench_results/known_bits_rung16_2026-09-27.md``.

Four properties, and why each has a test:

1. **Nothing changes when nothing is claimed.** These decoders fly on the shipped crawl
   rungs; ``known=None`` and an empty mask must be bit-identical to the decode measured.
2. **A claim consistent with the truth never hurts.** The true path stays in the search set
   and gains at least as much metric as any rival, so a correct decode cannot become a
   wrong one — asserted as ZERO discordant pairs the wrong way, hard and soft, not as a
   mean.
3. **A violated hard claim is obeyed, and that is the hazard.** The decoder steers wrong —
   what a hard constraint does — and the test says so, because containment is the CRC's
   job one layer up and forcing CRC-covered bits weakens it.
4. **A claim on noise creates no CRC-valid frames beyond the analytic rate.** With
   version, the length bound and the session id forced, a random decode is stopped by
   CRC-16 alone (2^-16 per decode); the test bounds the count against that rate, so a
   decoder that somehow *manufactured* valid frames would be caught.
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame
from arq.known_frame import certain_known_bits, crc_margin_bits
from fec.convolutional import ConvCode
from fec.known_bits import KnownBits


# --------------------------------------------------------------------------- #
# The value type
# --------------------------------------------------------------------------- #
def test_known_bits_validates_and_normalises():
    kb = KnownBits.from_positions(10, [1, 4, 7], [1, 0, 1])
    assert kb.k == 10 and kb.count == 3
    assert kb.fraction == pytest.approx(0.3)
    assert kb.is_hard
    # Values and confidences outside the mask are forced to 0, so equal claims compare equal.
    assert np.array_equal(kb.values[~kb.mask], np.zeros(7, dtype=np.int8))
    assert np.all(kb.llr[~kb.mask] == 0.0)
    assert np.all(np.isinf(kb.llr[kb.mask]))
    assert not kb.is_empty()
    assert KnownBits.empty(10).is_empty()
    assert KnownBits.empty(10).fraction == 0.0

    soft = KnownBits.from_positions(10, [1, 4], [1, 0], confidence=3.0)
    assert not soft.is_hard
    assert np.array_equal(soft.signed_llr()[[1, 4]], [-3.0, 3.0])   # LLR > 0 ⇒ bit 0

    with pytest.raises(ValueError):
        KnownBits.from_positions(10, [1, 1], [0, 1])          # duplicate position
    with pytest.raises(ValueError):
        KnownBits.from_positions(10, [10], [0])               # out of range
    with pytest.raises(ValueError):
        KnownBits(np.ones(4, dtype=bool), np.array([0, 1, 2, 0]))  # not 0/1
    with pytest.raises(ValueError):
        KnownBits.from_prefix(4, [0, 1, 0, 1, 1])             # prefix longer than block
    with pytest.raises(ValueError):
        KnownBits.from_positions(10, [1], [1], confidence=-1.0)  # a magnitude, not signed


def test_agrees_with_is_the_violation_detector():
    msg = np.array([1, 0, 1, 1, 0, 0])
    assert KnownBits.from_prefix(6, msg[:3]).agrees_with(msg)
    assert not KnownBits.from_prefix(6, [1, 1, 1]).agrees_with(msg)
    assert KnownBits.empty(6).agrees_with(msg)
    with pytest.raises(ValueError):
        KnownBits.from_prefix(6, msg[:3]).agrees_with(msg[:5])


def test_merge_unions_and_refuses_a_contradiction():
    a = KnownBits.from_positions(8, [0, 1], [1, 0], confidence=2.0)
    b = KnownBits.from_positions(8, [1, 5], [0, 1])
    m = a.merged_with(b)
    assert m.count == 3 and np.array_equal(m.values[[0, 1, 5]], [1, 0, 1])
    assert np.isinf(m.llr[1]) and m.llr[0] == 2.0     # the larger confidence wins
    with pytest.raises(ValueError, match="contradict"):
        a.merged_with(KnownBits.from_positions(8, [1], [1]))


# --------------------------------------------------------------------------- #
# Viterbi: the trellis constraint
# --------------------------------------------------------------------------- #
def _conv_llrs(code: ConvCode, k: int, sigma: float, seed: int):
    """One message and its AWGN channel LLRs at the project sign convention."""
    rng = np.random.default_rng(seed)
    msg = rng.integers(0, 2, k)
    tx = 1.0 - 2.0 * code.encode(msg)
    rx = tx + sigma * rng.standard_normal(tx.size)
    return msg, 2.0 * rx / sigma**2


def test_no_claim_decodes_exactly_as_shipped():
    code = ConvCode.named("k9_r13")
    msg, llr = _conv_llrs(code, 120, 1.4, seed=11)
    base = code.decode_soft(llr)
    assert np.array_equal(code.decode_soft(llr, known=None), base)
    assert np.array_equal(code.decode_soft(llr, known=KnownBits.empty(120)), base)


def test_a_claim_for_the_wrong_block_length_raises():
    code = ConvCode.named("k9_r13")
    _msg, llr = _conv_llrs(code, 120, 1.4, seed=11)
    with pytest.raises(ValueError, match="120"):
        code.decode_soft(llr, known=KnownBits.from_prefix(96, [1, 0]))


@pytest.mark.parametrize("confidence", [np.inf, 8.0])
def test_a_consistent_claim_never_turns_a_correct_decode_wrong(confidence):
    """Guarantee 2, paired per seed: zero discordant pairs the wrong way, hard and soft.

    A hard correct claim leaves the true path in the search set and removes only rivals,
    so a global maximum that was the truth stays the maximum. A soft correct claim adds
    ``count × confidence`` to the true path's metric and no more than that to any rival, so
    the truth's rank can only improve. Either way frame success is monotone — asserted as
    an exact count of zero, not a mean over seeds.
    """
    code = ConvCode.named("k9_r13")
    k = 96
    pos = certain_known_bits(k, rate_idx=4, session_id=0x5A).mask.nonzero()[0]
    ctrl_ok = claim_ok = wrong_way = 0
    for seed in range(96):
        msg, llr = _conv_llrs(code, k, 1.35, seed=300 + seed)
        kb = KnownBits.from_positions(k, pos, msg[pos], confidence=confidence)
        d_ctrl = code.decode_soft(llr)
        d_claim = code.decode_soft(llr, known=kb)
        if kb.is_hard:
            assert kb.agrees_with(d_claim), "a hard survivor must satisfy the constraint"
        c, w = np.array_equal(d_ctrl, msg), np.array_equal(d_claim, msg)
        ctrl_ok += c
        claim_ok += w
        wrong_way += int(c and not w)
    assert wrong_way == 0, f"{wrong_way} frames decoded without the claim and failed with it"
    assert 0 < ctrl_ok < 96, "the operating point must sit on the waterfall to test anything"
    assert claim_ok >= ctrl_ok


def test_a_claim_is_obeyed_and_beats_its_paired_control():
    """Same LLRs, same seeds; only the claim differs (CLAUDE.md: sweep with a control)."""
    code = ConvCode.named("k9_r13")
    ctrl_err = known_err = 0
    for seed in range(24):
        msg, llr = _conv_llrs(code, 120, 1.5, seed=100 + seed)
        kb = KnownBits.from_prefix(120, msg[:60])
        d_ctrl = code.decode_soft(llr)
        d_known = code.decode_soft(llr, known=kb)
        assert kb.agrees_with(d_known), "the survivor must satisfy the constraint"
        ctrl_err += int(np.sum(d_ctrl != msg))
        known_err += int(np.sum(d_known != msg))
    assert known_err < ctrl_err, (known_err, ctrl_err)


def test_a_soft_claim_can_be_outvoted_and_a_hard_one_cannot():
    """The difference between the tiers, on one decode: a WRONG soft claim at a confidence
    the channel dominates is corrected; the same claim hard is obeyed."""
    code = ConvCode.named("k9_r13")
    msg, llr = _conv_llrs(code, 120, 0.6, seed=9)   # clean channel: strong LLRs
    assert np.array_equal(code.decode_soft(llr), msg)
    wrong = 1 - msg[7]
    soft = KnownBits.from_positions(120, [7], [wrong], confidence=0.5)
    hard = KnownBits.from_positions(120, [7], [wrong])
    assert np.array_equal(code.decode_soft(llr, known=soft), msg)
    out = code.decode_soft(llr, known=hard)
    assert out[7] == wrong and not np.array_equal(out, msg)


def test_a_violated_hard_claim_is_obeyed_and_that_is_the_hazard():
    """A hard constraint cannot be outvoted: a wrong claim comes back in the output.

    This is the documented risk (docs/reference/prior_art_phy.md §4 "Cost"). Containment
    is the CRC's job, one layer up — and what forcing CRC-covered bits does to it is
    ``test_a_claim_on_noise_creates_no_crc_valid_frames_beyond_the_analytic_rate``.
    """
    code = ConvCode.named("k9_r13")
    msg, llr = _conv_llrs(code, 120, 0.7, seed=5)
    assert np.array_equal(code.decode_soft(llr), msg), "the control must be clean here"
    wrong = msg[:40].copy()
    wrong[7] ^= 1
    kb = KnownBits.from_prefix(120, wrong)
    out = code.decode_soft(llr, known=kb)
    assert kb.agrees_with(out)
    assert out[7] != msg[7]
    assert not np.array_equal(out, msg)


def test_a_full_claim_returns_the_message_exactly():
    """Claim every bit and the trellis has one path left — a closed-form limit."""
    code = ConvCode.named("k7_r12")
    msg, llr = _conv_llrs(code, 40, 4.0, seed=3)  # hopeless SNR
    assert not np.array_equal(code.decode_soft(llr), msg)
    kb = KnownBits.from_prefix(40, msg)
    assert np.array_equal(code.decode_soft(llr, known=kb), msg)


def test_an_infinite_soft_confidence_is_the_hard_path():
    """``from_positions(confidence=inf)`` and the default must decode identically."""
    code = ConvCode.named("k9_r13")
    msg, llr = _conv_llrs(code, 96, 1.5, seed=42)
    pos = np.arange(0, 96, 3)
    a = code.decode_soft(llr, known=KnownBits.from_positions(96, pos, msg[pos]))
    b = code.decode_soft(llr, known=KnownBits.from_positions(96, pos, msg[pos],
                                                             confidence=np.inf))
    assert np.array_equal(a, b)


# --------------------------------------------------------------------------- #
# Guarantee 4: a claim on noise, against the analytic CRC margin
# --------------------------------------------------------------------------- #
def test_the_crc_margin_arithmetic_on_the_crawl_block():
    m = crc_margin_bits(96, session_id_claimed=True)
    # Parser: version 4 + length (1 of 1024 fits a 96-bit control frame → 10 bits) + CRC 16 = 30; session id 8 → 38.
    assert m["off"]["parser"] == pytest.approx(30.0)
    assert m["off"]["total"] == pytest.approx(38.0)
    # The session tier pre-satisfies all three: CRC-16 is what is left.
    assert m["on"]["parser"] == pytest.approx(16.0)
    assert m["on"]["total"] == pytest.approx(16.0)
    assert m["on"]["p_crc_valid"] == pytest.approx(2.0 ** -16)
    assert m["claimed_bits"] == 31
    s = crc_margin_bits(96, session_id_claimed=False)
    assert s["on"]["total"] == pytest.approx(24.0) and s["claimed_bits"] == 23
    # A 972-bit block fits 109 control payload bytes (110 lengths): fewer length bits to claim.
    w = crc_margin_bits(972, session_id_claimed=True)
    assert w["off"]["parser"] == pytest.approx(16 + 4 + (10 - np.log2(110)))


def test_a_claim_on_noise_creates_no_crc_valid_frames_beyond_the_analytic_rate():
    """Random LLRs decoded under the session-tier claim: every output carries version 4,
    ``length ≤ 1`` and our id by construction, so only CRC-16 stands between it and session
    state. ``N`` decodes at 2^-16 each expect ``N/65536``; the test bounds the count at the
    99.99% Poisson tail of that expectation (two length cases → two CRC positions, so the
    rate is taken as 2 × 2^-16). A decoder that manufactured valid frames — e.g. by leaking
    a claim into the CRC positions — would blow through it.
    """
    code = ConvCode.named("k9_r13")
    k = 96
    sid = 0x5A
    kb = certain_known_bits(k, rate_idx=4, session_id=sid)
    n = 3000
    rng = np.random.default_rng(2026)
    n_llr = code.encoded_len(k)
    valid_on = valid_off = hits_on = 0
    for _ in range(n):
        llr = 3.0 * rng.standard_normal(n_llr)
        on = code.decode_soft(llr, known=kb)
        assert kb.agrees_with(on)
        f = Frame.from_bits(on)
        if isinstance(f, Frame):
            valid_on += 1
            hits_on += int(f.session_id == sid)
        if isinstance(Frame.from_bits(code.decode_soft(llr)), Frame):
            valid_off += 1
    expect = n * 2.0 * 2.0 ** -16          # ≈ 0.09
    # Poisson(0.09): P(≥ 3) ≈ 1.2e-4. Bound at 3 so a real leak (rate ≫ 2^-16) fails.
    assert valid_on <= 3, f"{valid_on} CRC-valid decodes from noise against ~{expect:.2f} expected"
    assert valid_off <= 1
    assert hits_on == valid_on, "every valid decode under the claim carries our id, by construction"
