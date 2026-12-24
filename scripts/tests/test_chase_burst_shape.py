#!/usr/bin/env python3
"""The D4 prior's harness asserts against the code it is a claim about.

`scripts/run_chase_burst_shape.py` answers whether holding the announced `burst_len` between
looks moves delivered bytes (`docs/reference/prd_pedestal_2026-09-21.md` §D4). Two of its
parts can be wrong silently, and both are pinned here:

* the forced-change arm must actually force a change on every repeat — a shape sequence that
  happened to repeat a value would quietly turn arm ``change`` into arm ``held``;
* the prevalence classifier must model the eviction rules `arq.link.AdaptiveLink` really
  runs, not a paraphrase of them, and must classify a repeat that differs ONLY in `burst_len`
  as one D4 would rescue.

These are structural, fast and PHY-free; the delivered-byte arms are the sweep itself.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arq.frame import Frame, FrameType  # noqa: E402
from arq.link import AdaptiveLink  # noqa: E402

RUN = Path(__file__).resolve().parents[1] / "run_chase_burst_shape.py"


def _module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("run_chase_burst_shape", RUN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mod():
    return _module()


@pytest.mark.parametrize("n,looks", [(2, 2), (4, 4), (4, 6), (8, 5), (16, 4)])
def test_the_forced_change_arm_changes_the_shape_on_every_repeat(mod, n, looks):
    """Look 1 pairs exactly with the held arm; no two consecutive looks announce the same."""
    shapes = mod._shape_sequence(n, looks)
    assert len(shapes) == looks
    assert shapes[0] == n, "look 1 must be identical to the held arm, or the arms are not paired"
    assert all(a != b for a, b in zip(shapes, shapes[1:])), (
        f"consecutive looks announce the same burst_len ({shapes}) — the 'change' arm would "
        f"silently be a second 'held' arm for those repeats")
    assert all(1 <= s <= 0x1F for s in shapes), "burst_len is a 5-bit wire field (1..31)"


def test_the_held_arm_really_emits_one_codeword_and_the_change_arm_does_not(mod):
    """The arms differ in the bits on the air and in nothing else."""
    import numpy as np
    from dataclasses import replace

    rng = np.random.default_rng(0)
    frames = mod._burst(4, rng, announced=4)
    link = AdaptiveLink(adaptive=False, chase=True)
    a = link.transmit(frames)[0]
    b = link.transmit(frames)[0]
    c = link.transmit([replace(f, burst_len=3) for f in frames])[0]
    assert np.array_equal(a, b), "the held arm must re-key the identical codeword"
    assert a.shape == c.shape, "only the announced count moves — airtime must not"
    assert not np.array_equal(a, c), "a changed burst_len must change the transmitted bits"


def test_a_burst_len_only_repeat_is_the_one_d4_would_rescue(mod):
    """The classifier's positive case, so a zero count means 'none occurred', not 'none seen'."""
    f1 = Frame(FrameType.DATA, seq=3, payload=b"x" * 8, burst_len=4)
    f2 = Frame(FrameType.DATA, seq=3, payload=b"x" * 8, burst_len=2)
    assert f1.to_bytes() != f2.to_bytes(), "burst_len rides the header, so it is in the codeword"
    moved = tuple(n for n in mod.REPEAT_FIELDS if getattr(f1, n) != getattr(f2, n))
    assert moved == ("burst_len",), moved
    assert set(moved) <= {"burst_len"}, "this is the repeat D4 exists to make bit-identical"

    # And the negative: a repeat whose telemetry moved too is NOT one D4 rescues.
    f3 = Frame(FrameType.DATA, seq=3, payload=b"x" * 8, burst_len=2, snr_q=17)
    moved3 = tuple(n for n in mod.REPEAT_FIELDS if getattr(f1, n) != getattr(f3, n))
    assert set(moved3) > {"burst_len"}


def test_the_eviction_rules_the_classifier_models_are_the_ones_the_link_runs():
    """Both rules, read off `AdaptiveLink` itself rather than restated in the harness."""
    link = AdaptiveLink(adaptive=False, chase=True)
    rung = link.anchor
    from fec.harq import ChaseCombiner
    from fec.bp_decoder import BPDecoder
    import numpy as np

    # Rule 1: a decode of an n-frame burst evicts every accumulator at slot >= n.
    dec = BPDecoder(np.zeros((1, 2), dtype=np.int8), max_iter=1)
    for slot in range(4):
        link._combiners[(rung, slot)] = ChaseCombiner(dec, 2)
    link._drop_unoffered_slots(rung, 2)
    assert sorted(k[1] for k in link._combiners) == [0, 1]

    # Rule 2: an outgoing acknowledgement whose (ack_seq, seq) moves clears everything.
    link._combiners[(rung, 0)] = ChaseCombiner(dec, 2)
    ack = Frame(FrameType.ACK, seq=0, ack_seq=0, burst_len=1)
    link.transmit([ack])
    assert link._combiners, "an unchanged ack signature must NOT clear the accumulators"
    moved_ack = Frame(FrameType.ACK, seq=0, ack_seq=7, burst_len=1)
    link.transmit([moved_ack])
    assert not link._combiners, (
        "a changed ack signature must clear every accumulator — this is the rule the "
        "prevalence classifier models, and D4 cannot rescue a repeat it has already fired on")
