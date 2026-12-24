"""``refit_burst`` must leave no trace of the build it abandoned (H6, 2026-09-25).

The re-cut is the easy half. The half that can rot silently is the bookkeeping the FIRST build
already committed, because ``_build_burst`` records what it intends to send before anything is
keyed:

* ``_sent`` -- this turn's in-flight set.
* ``_max_sent_end`` -- one past the highest stream byte ever put on air, and the bound behind
  the stale-ack guard (`arq/turn.py`). It is written through ``max()``,
  so a burst that was built and then never keyed cannot be discounted from it by inspection;
  ``_build_burst`` therefore saves the pre-commit value for ``refit_burst`` to restore.

An inflated high-water mark does not crash anything. It quietly widens the window in which the
guard accepts a peer's acknowledgement of bytes that never went out -- which is why it needs a
test of its own rather than being covered incidentally by "the session completes".

The flag assertions below cover the other half of why a trim would have been wrong: shortening a
burst moves ``burst_len``, ``end_of_turn`` and ``more_queued`` on the frames that remain.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

from arq.frame import FrameType                                    # noqa: E402
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession  # noqa: E402

CHUNK = 111


def _loaded_session(n_chunks: int = 8) -> TurnSession:
    """An initiator with several distinct chunks queued and a burst cap above that count."""
    cfg = TurnConfig()
    data = b"".join(bytes([65 + i]) * CHUNK for i in range(n_chunks))   # distinct, incompressible
    s = TurnSession(TurnRole.INITIATOR, data=data, session_id=11, config=cfg)
    s.rechunk(CHUNK, 8, 1.0)
    return s


def _build(s: TurnSession):
    burst = s._build_burst()
    return burst, TurnAction(frames=burst, listen_s=1.0,
                             built_k=s.k if burst and burst[0].type is FrameType.DATA else 0)


def test_refit_restores_the_high_water_mark_so_a_stale_ack_cannot_be_credited():
    s = _loaded_session()
    before = s._max_sent_end
    burst, action = _build(s)
    if len(burst) < 2 or burst[0].type is not FrameType.DATA:
        import pytest
        pytest.skip("this configuration did not produce a multi-frame DATA burst")
    grew_to = s._max_sent_end
    assert grew_to > before, "the first build should have advanced the high-water mark"

    refit = s.refit_burst(action, 1)
    assert len(refit.frames) == 1, "the re-cut must respect the rung's capacity"
    # The abandoned tail never flew, so the mark may only reflect what the re-cut actually sends.
    assert s._max_sent_end == s._inflight_end, "high-water mark is above what was re-cut to send"
    assert s._max_sent_end < grew_to, (
        "the mark still reflects bytes from the abandoned build; a stale ack for one of them "
        "would be inside the guard's bound and credited as progress")
    assert s._sent == [min(s._sent)], "in-flight set must describe the re-cut burst only"


def test_refit_moves_the_handoff_and_the_announced_count_onto_the_kept_frame():
    s = _loaded_session()
    burst, action = _build(s)
    if len(burst) < 2 or burst[0].type is not FrameType.DATA:
        import pytest
        pytest.skip("this configuration did not produce a multi-frame DATA burst")
    assert burst[-1].end_of_turn, "precondition: the built burst hands the turn off on its last frame"

    refit = s.refit_burst(action, 1)
    f = refit.frames[0]
    assert f.end_of_turn, "the turn handoff must ride the new last frame or the peer never replies"
    assert f.burst_len == 1, "burst_len is the announced count and must match what is keyed"
    assert f.more_queued, "chunks the re-cut dropped are still owed; the peer must be told"
    assert not f.stream_complete, "a re-cut that drops the final chunk must not claim completion"


def test_refit_is_a_no_op_when_the_burst_already_fits():
    s = _loaded_session()
    burst, action = _build(s)
    sent, mark = list(s._sent), s._max_sent_end
    same = s.refit_burst(action, max(len(burst), 1))
    assert same is action, "a burst that fits must not be rebuilt"
    assert s._sent == sent and s._max_sent_end == mark, "a no-op must not touch the bookkeeping"
