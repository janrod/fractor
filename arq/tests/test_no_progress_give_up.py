"""An established session gives up on seconds without progress, not a window count (audit A2).

Owner gate 2026-10-06 (`docs/reference/link_layer_divergence_audit_2026-10-06.md`, A2): Mercury
ends a connected session after 180 s with no advancing ACK and ARDOP after 120 s; a Fractor
window lasts 2–46 s by rung, so the old 7-window budget was 15 s to 5 min. These pin our copy:
both conditions are needed, so a give-up can only move later; CONNECT keeps its count.
"""

from __future__ import annotations

from arq.turn import TurnConfig, TurnRole, TurnSession

MSG = b"NO PROGRESS GIVE UP " * 30


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _established(cfg: TurnConfig, clock: Clock):
    A = TurnSession(TurnRole.INITIATOR, data=MSG, session_id=5, config=cfg, compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=5, config=cfg)
    A.clock = B.clock = clock
    act = A.start()
    ack = B.on_burst(list(act.frames), 0.0, 0.2)
    A.on_burst(list(ack.frames), 0.0, 0.2)       # A has keyed its first DATA burst
    assert A.in_session
    return A


def _silent_windows(sess, clock, n, dt):
    for _ in range(n):
        clock.t += dt
        sess.on_burst([], float("nan"), None)
        if sess.done:
            break


def test_short_windows_no_longer_give_up_before_the_seconds_budget():
    clock = Clock()
    A = _established(TurnConfig(), clock)
    _silent_windows(A, clock, 12, dt=10.0)       # 12 silent windows, only 120 s
    assert not A.done, "12 short windows (120 s) must not end a session under the 180 s rule"


def test_gives_up_once_both_the_seconds_and_the_windows_are_spent():
    clock = Clock()
    A = _established(TurnConfig(), clock)
    _silent_windows(A, clock, 40, dt=10.0)
    assert A.done and A.gave_up
    assert clock.t >= 180.0


def test_long_windows_keep_the_window_floor():
    """On 60 s robust windows the seconds pass first; the window floor still holds."""
    clock = Clock()
    A = _established(TurnConfig(), clock)
    _silent_windows(A, clock, 6, dt=60.0)        # 360 s but only 6 windows
    assert not A.done


def test_zero_restores_the_window_only_rule():
    clock = Clock()
    A = _established(TurnConfig(no_progress_s=0.0), clock)
    _silent_windows(A, clock, 12, dt=10.0)
    assert A.done and A.gave_up


def test_inert_without_a_clock():
    A = TurnSession(TurnRole.INITIATOR, data=MSG, session_id=5, config=TurnConfig(),
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=5, config=TurnConfig())
    act = A.start()
    A.on_burst(list(B.on_burst(list(act.frames), 0.0, 0.2).frames), 0.0, 0.2)
    for _ in range(12):
        A.on_burst([], float("nan"), None)
        if A.done:
            break
    assert A.done, "with no clock wired the pure-FSM behaviour is unchanged"


def test_connect_keeps_its_counted_retries():
    clock = Clock()
    A = TurnSession(TurnRole.INITIATOR, data=MSG, session_id=5, config=TurnConfig(),
                    compress=False)
    A.clock = clock
    A.start()
    # 4b: with a clock wired the call ends on its own seconds (`TurnConfig.call_cap_s`, Mercury's 300 s), not on the
    # session's window count or A2's no-progress seconds: 12 one-second windows keep calling, the 300th second ends it.
    _silent_windows(A, clock, 12, dt=1.0)
    assert not A.done, "a CONNECT gave up on its window count inside the call's 300 s"
    _silent_windows(A, clock, 1, dt=300.0)
    assert A.done and A.gave_up, "a CONNECT nobody answers gives up at the call cap"
