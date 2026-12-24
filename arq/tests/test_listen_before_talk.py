"""A8: session-opening traffic yields to an occupied channel; in-session data never does.

Owner gate 2026-09-25, ARDOP-style. The station keys 25–45 s bursts on shared HF and had no busy
detector gating any transmit path. ARDOP gates CALL, its retries and CQ — and deliberately NOT
in-session data, because breaking a live ARQ exchange to yield is worse for both stations than the
collision it avoids. `docs/reference/prd_a8_listen_before_talk.md`.

The FSM takes a callable, not a detector, so it stays modem-agnostic; the station wires it to the
receiver's own carrier-presence sensor, which means the busy decision and the demodulator's
carrier decision come from one definition rather than two that can disagree.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

from arq.frame import FrameType                                    # noqa: E402
from arq.turn import TurnConfig, TurnRole, TurnSession              # noqa: E402


def _initiator(busy=None, **kw):
    cfg = TurnConfig(channel_busy=busy) if busy is not None else TurnConfig()
    return TurnSession(TurnRole.INITIATOR, data=b"hello there", session_id=7, config=cfg, **kw)


def test_no_callback_is_byte_identical_to_before_the_gate_existed():
    a = _initiator().start()
    assert [f.type for f in a.frames] == [FrameType.CONNECT]


def test_a_busy_channel_defers_the_opening_connect():
    s = _initiator(busy=lambda: True)
    a = s.start()
    assert a.frames == [], "the opening CONNECT must yield to an occupied channel"
    assert a.listen_s > 0, "yielding means LISTENING, not going idle"
    assert s.lbt_deferrals == 1


def test_it_sends_as_soon_as_the_channel_clears():
    busy = [True]
    s = _initiator(busy=lambda: busy[0])
    assert s.start().frames == []
    busy[0] = False
    a = s._on_timeout()
    assert [f.type for f in a.frames] == [FrameType.CONNECT]
    assert s.lbt_deferrals == 1, "the deferral count must not keep climbing once clear"


def test_a_deferred_call_asks_again_within_seconds():
    """BACKLOG 4d (`RF-bench` 2026-12-06: a 5.6 s CW ID held a call 87.7 s): both deferrals of the opening, the first
    call and its retry, listen at most LBT_RECHECK_S before asking again, never a whole recovery window."""
    from arq.turn import LBT_RECHECK_S
    s = _initiator(busy=lambda: True)
    s._recovery_listen = lambda: 87.658        # the bench's opening window (a robust CONNECT's recovery ceiling)
    a = s.start()
    assert a.frames == [] and 0 < a.listen_s <= LBT_RECHECK_S
    b = s._on_timeout()
    assert b.frames == [] and 0 < b.listen_s <= LBT_RECHECK_S


def test_the_retry_yields_too_since_it_is_the_path_ardop_names_first():
    s = _initiator(busy=lambda: True)
    s.start()
    before = s.lbt_deferrals
    assert s._on_timeout().frames == []
    assert s.lbt_deferrals == before + 1


def test_it_fails_OPEN_because_a_station_that_cannot_transmit_is_the_worse_failure():
    """A broken sensor must not mute the station. Anything but a clean True is treated as clear."""
    def raises():
        raise RuntimeError("detector exploded")

    for cb in (raises, lambda: None, lambda: "not a bool and not truthy" == ""):
        s = _initiator(busy=cb)
        assert [f.type for f in s.start().frames] == [FrameType.CONNECT], cb


def test_in_session_data_is_never_gated():
    """The load-bearing scope limit. A live session must not stall because a neighbour keyed."""
    s = _initiator(busy=lambda: True)
    s.start()                       # deferred, state is CONNECTING
    # Drive it into an established session and queue real payload.
    s.state = type(s.state).ESTABLISHED if hasattr(type(s.state), "ESTABLISHED") else s.state
    s._established = True
    burst = s._build_burst()
    assert burst, "a busy channel must not empty an in-session burst"
    assert any(f.type is FrameType.DATA or f.type is FrameType.KEEPALIVE for f in burst)
