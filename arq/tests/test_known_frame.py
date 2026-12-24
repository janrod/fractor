"""The link layer's a-priori expectation, asserted against the emitter that packs it.

``arq.known_frame.FIELD_BITS`` is a second description of ``Frame._header_bytes``'s
layout, and two descriptions of the same thing drift (CLAUDE.md: "the model and the
implementation must assert against each other" — ``CostModel.burst_s`` charged one
preamble per burst while the station transmitted one per frame, and nothing caught it).
So the map is not trusted: every field is varied and the bits that move are required to
lie exactly inside its declared span. And the two claims the deployable makes —
``structural`` and ``session`` — are checked to be TRUE of every frame the session can
build in the block, not of a hand-picked example.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from arq.frame import HEADER_BITS, Frame, FrameType
from arq.known_frame import (FIELD_BITS, FIELD_SETS, certain_known_bits, known_header_bits,
                             structural_known_bits)

K = 972  # the mid-ladder block

_BASE = Frame(FrameType.DATA, seq=5, ack_seq=9, rate_idx=3, snr_q=40, cmd_rung=12, cmd_count=2, cmd_tier=0,
              session_id=77, burst_len=2, payload=b"hello")

#: field -> a change to _BASE that alters only that field.
_VARY = {
    "type": {"type": FrameType.ACK},
    "seq": {"seq": 6},
    "ack_seq": {"ack_seq": 10},
    "rate_idx": {"rate_idx": 9},
    "snr_q": {"snr_q": 41},
    "cmd_rung": {"cmd_rung": 13},
    "cmd_count": {"cmd_count": 3},
    "cmd_tier": {"cmd_tier": 1},
    "session_id": {"session_id": 78},
    "flags": {"end_of_turn": True},
    "burst_len": {"burst_len": 3},
    "length": {"payload": b"hello!"},
}


def test_the_field_map_covers_the_header_exactly_once():
    spans = sorted(FIELD_BITS.values())
    assert spans[0][0] == 0
    cursor = 0
    for off, width in spans:
        assert off == cursor, f"gap or overlap at bit {off}"
        cursor = off + width
    assert cursor == HEADER_BITS


@pytest.mark.parametrize("field", sorted(_VARY))
def test_every_field_moves_only_the_bits_it_declares(field):
    base = _BASE
    if field == "type":
        # A type change between DATA and the rest changes the header's length (v7), so vary two control types.
        base = dataclasses.replace(_BASE, type=FrameType.ACK, seq=0x5)
        _vary = {"type": FrameType.NAK}
    else:
        _vary = _VARY[field]
    base_bits = base.to_bits(K)
    varied = dataclasses.replace(base, **_vary).to_bits(K)
    moved = set(np.nonzero(varied[:HEADER_BITS] != base_bits[:HEADER_BITS])[0].tolist())
    off, width = FIELD_BITS[field]
    assert moved, f"{field} did not change any header bit — the variation is a no-op"
    assert moved <= set(range(off, off + width)), (field, sorted(moved), (off, width))


def test_fields_pack_msb_first_so_the_top_bits_sit_at_the_low_block_indices():
    """The structural claim rests on this: the ZERO top bits of `length` are the field's
    first block positions. Vary length by its MSB and by its LSB and see where each lands."""
    off, width = FIELD_BITS["length"]
    lsb = dataclasses.replace(_BASE, payload=b"").to_bits(K)
    one = dataclasses.replace(_BASE, payload=b"x").to_bits(K)
    moved = np.nonzero(lsb[:HEADER_BITS] != one[:HEADER_BITS])[0]
    assert moved.tolist() == [off + width - 1]
    big = dataclasses.replace(_BASE, payload=b"x" * 512).to_bits(K + 4200)
    moved = np.nonzero(lsb[:HEADER_BITS] != big[:HEADER_BITS])[0]
    assert moved.tolist() == [off]           # 512 = the field's MSB, at its FIRST block index


# --------------------------------------------------------------------------- #
# The deployable's claims are true of EVERY frame in the block.
# --------------------------------------------------------------------------- #
def _every_frame_in(k: int, rng: np.random.Generator, n: int = 400):
    """Frames of every type, every flag pattern, every payload length the block admits. DATA in the 96-bit
    crawl block is the compact frame, which has its own claim (`compact_known_bits`), so it is left out there."""
    from arq.frame import MIN_HEADER_BITS
    types = [t for t in FrameType if not (k == 96 and t is FrameType.DATA)]
    for i in range(n):
        t = types[int(rng.integers(0, len(types)))]
        data = t is FrameType.DATA
        max_len = max(0, (k - (HEADER_BITS if data else MIN_HEADER_BITS) - 16) // 8)
        yield Frame(
            type=t,
            seq=int(rng.integers(0, 1 << 16 if data else 256)), ack_seq=int(rng.integers(0, 1 << 16)),
            rate_idx=int(rng.integers(0, 16)), snr_q=int(rng.integers(-63, 64)) & 0xFF,
            cmd_rung=int(rng.integers(0, 16)), cmd_count=int(rng.integers(0, 8)),
            cmd_tier=int(rng.integers(0, 4)), session_id=int(rng.integers(0, 256)),
            more_fragments=bool(rng.integers(0, 2)), compressed=bool(rng.integers(0, 2)),
            end_of_turn=bool(rng.integers(0, 2)), more_queued=bool(rng.integers(0, 2)),
            stream_complete=bool(rng.integers(0, 2)),
            burst_len=int(rng.integers(0, 2)),               # a robust rung: 0 or 1
            payload=rng.integers(0, 256, int(rng.integers(0, max_len + 1))).astype(
                np.uint8).tobytes())


@pytest.mark.parametrize("k", [96, 232, 972])
def test_the_structural_claim_is_true_of_every_frame_that_fits(k):
    kb = structural_known_bits(k)
    rng = np.random.default_rng(k)
    for f in _every_frame_in(k, rng):
        assert kb.agrees_with(f.to_bits(k)), f"structural claim false of {f}"


@pytest.mark.parametrize("k, n_claimed", [(96, 4 + 10 + 5), (232, 4 + 5 + 5), (972, 4 + 3 + 5)])
def test_the_structural_claim_counts_what_the_docstring_says(k, n_claimed):
    """Under the control header (the shortest): 96 bits: length = 0 (10 zero bits); 232: ≤ 17 (5);
    972: ≤ 109 (3); burst_len ≤ 1 (5 of v9's 6 bits)."""
    assert structural_known_bits(k).count == n_claimed
    assert structural_known_bits(k, max_burst_len=None).count == n_claimed - 5


def test_the_structural_claim_is_falsified_by_an_over_long_burst_announcement():
    """`burst_len ≤ 1` is the one structural bit that rests on a SENDER rule, not arithmetic.
    A coherent-family burst of 2 violates it — which is why the claim is robust-only."""
    kb = structural_known_bits(96)
    two = dataclasses.replace(_BASE, type=FrameType.ACK, seq=0, burst_len=2, payload=b"")
    assert not kb.agrees_with(two.to_bits(96))
    assert kb.agrees_with(dataclasses.replace(two, burst_len=1).to_bits(96))
    assert kb.agrees_with(dataclasses.replace(two, burst_len=0).to_bits(96))


def test_the_session_claim_adds_exactly_the_session_id_and_holds_for_every_frame_of_it():
    rng = np.random.default_rng(7)
    sid = 0xA5
    kb = certain_known_bits(96, session_id=sid)
    assert kb.count == structural_known_bits(96).count + 8 == 27
    assert certain_known_bits(96, rate_idx=4, session_id=sid).count == 31   # rate_idx is 4 bits since v9
    for f in _every_frame_in(96, rng, n=200):
        own = dataclasses.replace(f, session_id=sid)
        assert kb.agrees_with(own.to_bits(96))
        if f.session_id != sid:
            assert not kb.agrees_with(f.to_bits(96)), "a foreign id must violate the claim"


def test_no_session_means_no_session_claim():
    assert certain_known_bits(96, session_id=None) == structural_known_bits(96)
    assert certain_known_bits(96).count == 19


def test_the_rate_idx_claim_is_the_named_rung_and_nothing_else():
    rng = np.random.default_rng(3)
    kb = certain_known_bits(96, rate_idx=5)
    assert kb.count == 23      # 19 structural + 4 of rate_idx (v9: 18 + 5 before)
    for f in _every_frame_in(96, rng, n=200):
        on17 = dataclasses.replace(f, rate_idx=5)
        assert kb.agrees_with(on17.to_bits(96))
        if f.rate_idx != 5:
            assert not kb.agrees_with(f.to_bits(96))
    with pytest.raises(ValueError, match="4-bit"):
        certain_known_bits(96, rate_idx=16)


def test_the_claim_is_hard_by_default_and_soft_on_request():
    assert certain_known_bits(96, session_id=1).is_hard
    soft = certain_known_bits(96, session_id=1, confidence=4.0)
    assert not soft.is_hard and np.all(soft.llr[soft.mask] == 4.0)


def test_a_block_too_small_for_a_frame_is_refused():
    with pytest.raises(ValueError, match="cannot hold"):
        structural_known_bits(80)


# --------------------------------------------------------------------------- #
# The genie sets the harness measures (not what the deployable claims).
# --------------------------------------------------------------------------- #
def test_field_sets_grow_and_every_claim_is_true_of_the_expected_frame():
    bits = _BASE.to_bits(K)
    counts = {}
    for name in ("none", "static", "session", "header"):
        kb = known_header_bits(_BASE, K, name)
        assert kb.agrees_with(bits), f"{name} claims something the emitter did not pack"
        counts[name] = kb.count
    # `session` takes the 16-bit ack (v7; 8 bits in v5) and the 7-bit report (frame v9's one decider; 8 before).
    assert counts == {"none": 0, "static": 16, "session": 43, "header": HEADER_BITS}


def test_a_wrong_expectation_is_a_wrong_claim_not_an_error():
    """The builder cannot know it is wrong — that is exactly why the risk arm exists."""
    actual = dataclasses.replace(_BASE, rate_idx=9).to_bits(K)
    kb = known_header_bits(_BASE, K, "static")  # expects rate_idx 8
    assert not kb.agrees_with(actual)


def test_padding_needs_length_claimed():
    with pytest.raises(ValueError, match="include_padding"):
        known_header_bits(_BASE, K, "session", include_padding=True)
    kb = known_header_bits(_BASE, K, "header", include_padding=True)
    assert kb.count == HEADER_BITS + (K - _BASE.frame_bits)
    assert kb.agrees_with(_BASE.to_bits(K))


def test_unknown_field_set_raises():
    with pytest.raises(ValueError, match="unknown field set"):
        known_header_bits(_BASE, K, "everything")


def test_the_claim_is_receiver_side_only():
    """Building an expectation must not touch the frame that goes on the wire."""
    before = _BASE.to_bytes()
    known_header_bits(_BASE, K, "header", include_padding=True)
    certain_known_bits(K, session_id=_BASE.session_id)
    assert _BASE.to_bytes() == before
    assert set(FIELD_SETS["header"]) == set(FIELD_BITS)
