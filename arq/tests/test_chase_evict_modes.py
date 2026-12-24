"""`AdaptiveLink.chase_evict` — the acknowledgement-state clear, and its measured verdict.

`docs/bench_results/chase_ack_clear_2026-09-23.md` measured the three modes and closed the
PRD negative: narrowing the clear produces MORE combines and NO more delivered bytes. These
tests pin the parts that must not drift — the shipped default, the re-tagging that the
narrowing needs to work at all, and the fact that the option is inert unless asked for.
"""
from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from fec.harq import ChaseCombiner


class _FakeDec:
    def decode(self, llr):                       # pragma: no cover - never inspected here
        raise AssertionError("not exercised")


def test_default_is_the_shipped_full_clear():
    """The measured verdict is that the full clear WINS. It must stay the default."""
    assert AdaptiveLink(adaptive=False).chase_evict == "all"


@pytest.mark.parametrize("mode", ["all", "covered", "none"])
def test_modes_construct(mode):
    assert AdaptiveLink(adaptive=False, chase_evict=mode).chase_evict == mode


def test_rejects_an_unknown_mode():
    with pytest.raises(ValueError, match="all|covered|none"):
        AdaptiveLink(adaptive=False, chase_evict="narrow")


def test_retag_moves_the_evidence_not_just_the_key():
    """The slot is carried in TWO places and both have to move.

    `AdaptiveLink._combiners` is keyed `(rung, slot)` and `ChaseCombiner._acc` is keyed by the
    same slot as its tag. Re-keying only the outer one orphans the evidence: the next `add`
    under the new tag starts from zero. Measured cost of exactly that bug: the whole effect
    (520 -> 720 delivered bytes at 6 seeds once fixed), while looking like a null result.
    """
    c = ChaseCombiner(_FakeDec(), n=8)
    c._acc[3] = np.arange(8, dtype=float)
    assert c.retag(3, 1) is True
    assert 3 not in c._acc
    assert np.array_equal(c._acc[1], np.arange(8, dtype=float))


def test_retag_refuses_to_collide():
    """A collision keeps what is there rather than summing two codewords.

    Summing observations of DIFFERENT codewords is the one failure this class exists to
    prevent, so a re-index must never create it.
    """
    c = ChaseCombiner(_FakeDec(), n=4)
    c._acc[0] = np.ones(4)
    c._acc[2] = np.full(4, 9.0)
    assert c.retag(2, 0) is False
    assert np.array_equal(c._acc[0], np.ones(4))     # untouched
    assert np.array_equal(c._acc[2], np.full(4, 9.0))


def _ack(link, frontier: int) -> None:
    link._evict_on_ack((frontier, 0))
    link._last_ack_sig = (frontier, 0)


def _stub(link, slots) -> None:
    link._combiners = {(link.anchor, s): ChaseCombiner(_FakeDec(), n=4) for s in slots}
    for (_r, s), c in link._combiners.items():
        c._acc[s] = np.full(4, float(s))
    link._last_ack_sig = (0, 0)


def test_all_clears_everything_on_any_move():
    link = AdaptiveLink(adaptive=False, chase_evict="all")
    _stub(link, [0, 1, 2, 3])
    _ack(link, 2)
    assert link._combiners == {}
    assert link.chase_evictions == 4


def test_none_keeps_everything():
    link = AdaptiveLink(adaptive=False, chase_evict="none")
    _stub(link, [0, 1, 2, 3])
    _ack(link, 2)
    assert sorted(s for _r, s in link._combiners) == [0, 1, 2, 3]
    assert link.chase_evictions == 0


def test_covered_drops_what_the_advance_covers_and_reindexes_the_rest():
    """An advance of 2 delivers slots 0-1; slots 2,3 come back at 0,1 carrying their evidence."""
    link = AdaptiveLink(adaptive=False, chase_evict="covered")
    _stub(link, [0, 1, 2, 3])
    _ack(link, 2)
    assert sorted(s for _r, s in link._combiners) == [0, 1]
    assert link.chase_evictions == 2
    # and the EVIDENCE moved with the key, which is the part the bug got wrong
    assert np.array_equal(link._combiners[(link.anchor, 0)]._acc[0], np.full(4, 2.0))
    assert np.array_equal(link._combiners[(link.anchor, 1)]._acc[1], np.full(4, 3.0))


def test_covered_falls_back_to_a_full_clear_when_only_the_bitmap_moves():
    """A SACK change can reorder the burst without moving the frontier, so it is not narrowable."""
    link = AdaptiveLink(adaptive=False, chase_evict="covered")
    _stub(link, [0, 1, 2])
    link._evict_on_ack((0, 5))               # same cumulative pointer, different bitmap
    assert link._combiners == {}
