"""The time-bounded hold (``TurnConfig.fade_hold_s``) -- SHIPPED at T = 900 s.

`docs/reference/prd_time_bounded_hold.md`. Mercury's two-level budget: the window count (level 1)
keeps driving what is keyed, and while a fade fallback is armed a no-progress budget in SECONDS
(level 2) alone decides the give-up. These tests pin the arithmetic, not the value: the value is
the PRD's swept curve, and T = 900 s is the owner gate taken 2026-09-27 (`docs/devlog.md`
"Owner gates taken 2026-09-27" item 3), which also put hold key-downs behind A8's
listen-before-talk gate.

`fade_hold_s = 0.0` still turns it off, and the tree is then byte-identical to before the field
existed; with it on, every session in which S2 never arms is byte-identical too.
"""
from __future__ import annotations

from dataclasses import replace

import hashlib
import math
import random

import pytest

from arq.frame import FrameType
from arq.turn import DEFAULT_FADE_HOLD_S, TurnConfig, TurnRole, TurnSession, TurnState

SNR = 10.0
K = 972


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def _pair(fade_hold_s: float, clock, channel_busy=None) -> tuple[TurnSession, TurnSession]:
    """An initiator with ~4 kB of INCOMPRESSIBLE data queued (the session compresses, and a
    compressible message fits one burst, after which the session is tearing down and it is
    `disconnect_retries`, not the give-up, that ends it) and a responder, on one fake clock."""
    cfg = TurnConfig(fade_hold_s=fade_hold_s, max_burst_frames=4, adaptive_burst_cap=4,
                     channel_busy=channel_busy)
    a = TurnSession(TurnRole.INITIATOR, data=random.Random(7).randbytes(4000), session_id=7,
                    k=K, config=cfg)
    b = TurnSession(TurnRole.RESPONDER, session_id=7, k=K, config=cfg)
    a.clock = clock
    b.clock = clock
    return a, b


def _open(a: TurnSession, b: TurnSession, clock, step_s: float = 5.0):
    """CONNECT -> CONNECT_ACK -> DATA -> ACK, so both ends are in session with progress stamped.

    Returns the initiator's next action (its second DATA burst), i.e. the state from which a
    run of silence starts. The clock advances ``step_s`` per hop so the stamps are distinct.
    """
    act = a.start()                                            # CONNECT
    assert [f.type.name for f in act.frames] == ["CONNECT"]
    clock.t += step_s
    b.ingest(act.frames, SNR)
    act_b = b.advance()                                        # CONNECT_ACK
    assert [f.type.name for f in act_b.frames] == ["CONNECT_ACK"]
    clock.t += step_s
    a.ingest(act_b.frames, SNR)
    act_a = a.advance()                                        # first DATA burst
    assert all(f.type.name == "DATA" for f in act_a.frames) and act_a.frames
    assert a.in_session
    clock.t += step_s
    b.ingest(act_a.frames, SNR)
    act_b = b.advance()                                        # ACK
    assert b.in_session
    clock.t += step_s
    a.ingest(act_b.frames, SNR)
    act_a = a.advance()                                        # progress: queue advanced
    assert a.retries == 0 and a._t_last_progress == clock.t
    return act_a


def _silent_until_done(s: TurnSession, clock, window_s: float, armed: bool,
                       limit: int = 200) -> int:
    """Silent windows of ``window_s`` until the session is DONE; returns how many it took.

    ``armed`` models `absorb_window` having set `fade_fallback_airtime_s` (S2 armed) before
    each `advance`, which is the session's own view of "a fallback is armed".
    """
    n = 0
    while not s.done and n < limit:
        clock.t += window_s
        s.ingest([], SNR)
        s.fade_fallback_airtime_s = 45.804 if armed else None
        s.advance()
        n += 1
    assert s.done, f"not DONE after {limit} windows"
    return n


# --------------------------------------------------------------------------- #
# The shipped default, off-when-zero, and the guards that keep it inert
# --------------------------------------------------------------------------- #
def test_default_is_the_gated_900_s():
    """Owner gate 2026-09-27: T = 900 s, the point on the PRD's completion curve."""
    assert DEFAULT_FADE_HOLD_S == 900.0
    assert TurnConfig().fade_hold_s == DEFAULT_FADE_HOLD_S


def test_zero_is_off_and_the_window_budget_stands():
    clock = FakeClock()
    a, b = _pair(0.0, clock)
    _open(a, b, clock)
    n = _silent_until_done(a, clock, window_s=50.0, armed=True)
    # max_burst_retries = 6: the seventh silent window gives up, hold or no hold.
    assert n == TurnConfig().max_burst_retries + 1 == 7
    assert a.gave_up and not a.gave_up_by_hold and a.hold_windows == 0


def test_no_clock_means_inert_whatever_the_config_says():
    clock = FakeClock()
    a, b = _pair(300.0, clock)
    _open(a, b, clock)
    a.clock = None                                 # the environment never wired one
    assert not a.hold_active and a.hold_elapsed_s is None
    n = _silent_until_done(a, clock, window_s=50.0, armed=True)
    assert n == 7 and a.gave_up and not a.gave_up_by_hold


def test_not_armed_means_the_window_budget_even_with_a_tiny_hold():
    clock = FakeClock()
    a, b = _pair(10.0, clock)                       # 10 s: would fire on the first window if armed
    _open(a, b, clock)
    n = _silent_until_done(a, clock, window_s=50.0, armed=False)
    assert n == 7 and a.gave_up and not a.gave_up_by_hold and a.hold_windows == 0


def test_connecting_keeps_its_window_counted_budget():
    """CONNECT retries are outside the hold (`hold_active` excludes CONNECTING): they end on the call's own budget, 300 s
    of calling with a clock wired (4b, `TurnConfig.call_cap_s`), so 50 s windows end it at the 6th, at 300 s."""
    clock = FakeClock()
    a, _b = _pair(10.0, clock)
    a.start()
    assert a.state is TurnState.CONNECTING
    n = 0
    while not a.done:
        clock.t += 50.0
        a.ingest([], SNR)
        a.fade_fallback_airtime_s = 45.804          # even if something armed it
        a.advance()
        n += 1
    assert n == 6 and a.gave_up and not a.gave_up_by_hold


# --------------------------------------------------------------------------- #
# The arithmetic: exactly the first silent-window end at or after T since progress
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("hold_s, window_s", [(300.0, 50.0), (301.0, 50.0), (600.0, 82.782),
                                             (600.0, 47.3), (120.0, 93.7), (1800.0, 83.0)])
def test_a_permanently_silent_peer_ends_at_exactly_the_bound(hold_s, window_s):
    clock = FakeClock()
    a, b = _pair(hold_s, clock)
    _open(a, b, clock)
    t0 = a._t_last_progress
    n = _silent_until_done(a, clock, window_s=window_s, armed=True)
    # The check runs at a window END, so the give-up lands on window ceil(T / W): never before
    # T has elapsed, never more than one window after it.
    assert n == math.ceil(hold_s / window_s)
    assert a.gave_up and a.gave_up_by_hold
    # `retries` still counts (level 1), the hold judged every armed window (level 2), and the
    # window budget was NOT what ended it: on the long-window cases n < 7.
    assert a.hold_windows == n and a.retries == n
    elapsed = clock.t - t0
    assert hold_s <= elapsed <= hold_s + window_s
    assert n * window_s == pytest.approx(elapsed)


def test_forward_progress_restarts_the_hold():
    clock = FakeClock()
    a, b = _pair(300.0, clock)
    act_a = _open(a, b, clock)
    # Three silent windows, then the responder acknowledges the burst that was in flight.
    for _ in range(3):
        clock.t += 50.0
        a.ingest([], SNR)
        a.fade_fallback_airtime_s = 45.804
        act_a = a.advance()                         # resend
    assert a.hold_windows == 3 and not a.done
    clock.t += 5.0
    b.ingest(act_a.frames, SNR)
    act_b = b.advance()
    clock.t += 5.0
    a.ingest(act_b.frames, SNR)
    a.fade_fallback_airtime_s = 45.804              # still armed (the mirror can hold it)
    a.advance()
    assert a.retries == 0 and a._t_last_progress == clock.t
    t0 = clock.t
    n = _silent_until_done(a, clock, window_s=50.0, armed=True)
    assert n == 6 and clock.t - t0 == pytest.approx(300.0)
    assert a.gave_up_by_hold


def test_the_hold_stays_in_charge_after_a_decode_that_is_not_progress():
    """The latch. Once the hold has judged a window, a decode with NO forward progress -- the
    peer's KEEPALIVE heard as a fade lifts -- neither hands the give-up back to the window
    budget nor restarts the hold. Measured without it: level 1 had run `retries` to 21 under
    the hold, the KEEPALIVE disarmed the listen plan, and the next silent window killed a
    session that had just survived a 600 s fade (13/16 seeds, first sweep)."""
    clock = FakeClock()
    a, b = _pair(600.0, clock)
    _open(a, b, clock)
    t0 = a._t_last_progress
    for _ in range(9):                              # level 1 exhausted (> 6) under the hold
        clock.t += 50.0
        a.ingest([], SNR)
        a.fade_fallback_airtime_s = 45.804
        a.advance()
    assert a.retries == 9 and a.hold_latched and not a.done
    # A KEEPALIVE from the peer: heard, but no data arrived and our queue did not move.
    ka = b._frame(FrameType.KEEPALIVE, end_of_turn=True)
    clock.t += 5.0
    a.ingest([ka], SNR)
    a.fade_fallback_airtime_s = None                # the listen plan disarmed on the decode
    a.advance()
    assert a.retries == 9 and a._t_last_progress == t0        # not progress, not a restart
    assert a.hold_active and a.hold_latched                    # still the hold's call
    # The next silent window would have fired the window budget (9 > 6). It does not.
    clock.t += 50.0
    a.ingest([], SNR)
    a.fade_fallback_airtime_s = None
    a.advance()
    assert not a.done and a.hold_windows == 10
    _silent_until_done(a, clock, window_s=50.0, armed=False)
    assert a.gave_up_by_hold
    # 9 x 50 + 5 + 50 = 505 s had elapsed; the hold fires on the first window end >= 600 s.
    assert 600.0 <= clock.t - t0 <= 650.0


# --------------------------------------------------------------------------- #
# Through the wall-clock sim: the bound with its window NAMED, and clean arms byte-identical
# --------------------------------------------------------------------------- #
def _run_with_timeline(scenario, seed, fade_hold_s):
    from arq import protosim as ps
    from arq import wallclock_sim as wcs
    box = {}
    orig = wcs.WallClockSim.run

    def run(self, *a_, **k_):
        box["sim"] = self
        return orig(self, *a_, **k_)
    wcs.WallClockSim.run = run
    try:
        rec = ps.run_one(scenario, seed, fade_hold_s=fade_hold_s)
    finally:
        wcs.WallClockSim.run = orig
    return rec, box["sim"]


def _own_window_s(sim, name: str) -> float:
    """That station's longest own recovery cycle, decode to decode -- the `W_own` in the PRD's
    bound. Measured rather than summed, because the cycle is key-up + key-down + listen ceiling
    + decode latency, and a summed ceiling-plus-airtime missed the 3.7 s decode (first run)."""
    ts = [float(ev.t) for ev in sim.timeline if ev.kind == "decode" and ev.station == name]
    return max((b - a for a, b in zip(ts, ts[1:])), default=0.0)


def _tx_hash(sim) -> str:
    rows = [(round(ev.t, 3), ev.station, ev.detail.get("rung"), ev.detail.get("frames"),
             ev.detail.get("airtime_s")) for ev in sim.timeline if ev.kind == "tx"]
    return hashlib.sha1(repr(rows).encode()).hexdigest()


@pytest.mark.slow
def test_a_vanished_peer_ends_both_stations_within_hold_plus_their_own_window():
    """`vanish@10s` (F-b2): each station's session-done <= its last progress + T + W_own, with
    no invariant broken -- and the shipped session (T = 0) still runs its 25 windows."""
    from arq import protosim as ps
    sc = next(s for s in ps.peer_vanishes_scenarios() if s.name == "vanish@10s")
    # 6000 B, not the scenario's 3000: since rung 13 (2026-10-12) a 3 kB transfer at +6 dB flies
    # the 4x twin and completes at 11.9 s, before the peer vanishes, so it no longer exercises
    # what this test is about. 6 kB is still in flight when the peer goes.
    sc = replace(sc, payload_bytes=6000)
    hold = 300.0
    rec, sim = _run_with_timeline(sc, 0, hold)
    assert all(v["ok"] for v in rec["invariants"].values()), rec["invariants"]
    done = {ev.station: ev.t for ev in sim.timeline if ev.kind == "session-done"}
    for st in (sim.a, sim.b):
        assert st.sess.gave_up and st.sess.gave_up_by_hold, st.name
        t_last = st.sess._t_last_progress
        assert t_last is not None
        w_own = _own_window_s(sim, st.name)
        assert done[st.name] - t_last >= hold
        # Under the silent turn (Yr v10, `prd_silent_turn_2026-12-02.md`) the end that only answers outlives the keying
        # end's hold by one recovery window, so it cannot quit while its peer may still repeat; it checks at its own
        # window ends. The keying end keeps the hold-plus-one-window bound.
        extra = st.sess._recovery_listen() if (st.sess._y_on() and not st.sess._owns_silence()) else 0.0
        assert done[st.name] - t_last <= hold + extra + w_own, (st.name, done[st.name], t_last, w_own, extra)
    answering = [st for st in (sim.a, sim.b) if st.sess._y_on() and not st.sess._owns_silence()]
    keying = [st for st in (sim.a, sim.b) if st not in answering]
    for st in answering:
        assert all(done[st.name] >= done[k.name] for k in keying), "the answering end outlives the keying end"
    # Shipped: the same seed gives up by the window count, later, and the hold judged nothing.
    rec0, sim0 = _run_with_timeline(sc, 0, 0.0)
    assert all(v["ok"] for v in rec0["invariants"].values())
    assert rec0["gave_up"] and not sim0.a.sess.gave_up_by_hold
    assert sim0.a.sess.hold_windows == 0 and sim0.b.sess.hold_windows == 0
    # This once also asserted the window-count path ends LATER than the 300 s hold. That ordering
    # is a coincidence of window lengths, not a property: with rung 13's 2.95 s frames (2026-10-12)
    # the 25 windows take ~362 s against the hold's ~390 s. What the docstring claims -- the shipped
    # path gives up by its window count and the hold judged nothing -- is asserted just above.


@pytest.mark.slow
def test_a_clean_session_is_byte_identical_with_the_hold_configured():
    """F-b3 spot check: on an arm where S2 never arms, the tx timeline is identical at any T."""
    from arq import protosim as ps
    sc = next(s for s in ps.default_scenarios() if s.name == "static+4")
    _rec0, sim0 = _run_with_timeline(sc, 0, 0.0)
    _rec1, sim1 = _run_with_timeline(sc, 0, 300.0)
    assert _tx_hash(sim0) == _tx_hash(sim1)
    assert sim1.a.sess.hold_windows == 0 and sim1.b.sess.hold_windows == 0


def test_build_stations_threads_the_knob_and_the_sim_wires_the_clock():
    from arq.wallclock_sim import build_stations
    a, b = build_stations(b"hello" * 20, fade_hold_s=123.0)
    assert a.sess.cfg.fade_hold_s == 123.0 and b.sess.cfg.fade_hold_s == 123.0
    assert a.sess.clock is None and b.sess.clock is None      # the SIM wires it, at run
    a0, b0 = build_stations(b"hello" * 20)
    assert a0.sess.cfg.fade_hold_s == DEFAULT_FADE_HOLD_S == b0.sess.cfg.fade_hold_s
    a1, b1 = build_stations(b"hello" * 20, fade_hold_s=0.0)   # explicit off still means off
    assert a1.sess.cfg.fade_hold_s == 0.0 and b1.sess.cfg.fade_hold_s == 0.0


# --------------------------------------------------------------------------- #
# A8: hold key-downs pass through listen-before-talk (owner gate 2026-09-27, item 3)
# --------------------------------------------------------------------------- #
class _Busy:
    def __init__(self) -> None:
        self.busy = False
        self.calls = 0

    def __call__(self) -> bool:
        self.calls += 1
        return self.busy


def test_a_hold_keydown_defers_to_a_busy_channel_and_keys_once_it_clears():
    """DEFERRED, not dropped: while busy the station keys nothing and consumes nothing (the
    unacked burst stays in `_sent`); the first clear window keys the resend it would have."""
    clock = FakeClock()
    busy = _Busy()
    a, b = _pair(900.0, clock, channel_busy=busy)
    _open(a, b, clock)
    # One armed silent window, clear channel: the hold governs and the station keys.
    clock.t += 50.0
    a.ingest([], SNR)
    a.fade_fallback_airtime_s = 45.804
    act = a.advance()
    assert a.hold_active and act.frames and a.hold_lbt_deferrals == 0
    sent_before = list(a._sent)
    rtx_before = a.retransmits
    # Busy: three silent windows key nothing and keep the unacked state intact.
    busy.busy = True
    for i in range(3):
        clock.t += 50.0
        a.ingest([], SNR)
        a.fade_fallback_airtime_s = 45.804
        act = a.advance()
        assert not act.frames and act.listen_s > 0 and not a.done
        assert a._sent == sent_before and a.retransmits == rtx_before
        assert a.hold_lbt_deferrals == i + 1 == a.lbt_deferrals
    # Clear again: the deferred key-down goes out.
    busy.busy = False
    clock.t += 50.0
    a.ingest([], SNR)
    a.fade_fallback_airtime_s = 45.804
    act = a.advance()
    assert act.frames and a.retransmits > rtx_before


def test_a_busy_channel_cannot_extend_the_hold_past_its_bound():
    """The hold's clock keeps running while deferred, so a channel that never clears still ends
    the session at the first window end >= T -- courtesy cannot turn into an unbounded session."""
    clock = FakeClock()
    busy = _Busy()
    a, b = _pair(300.0, clock, channel_busy=busy)
    _open(a, b, clock)
    busy.busy = True                                # taken after the session opened
    t0 = a._t_last_progress
    n = _silent_until_done(a, clock, window_s=50.0, armed=True)
    assert n == 6 and clock.t - t0 == pytest.approx(300.0)
    assert a.gave_up_by_hold and a.hold_lbt_deferrals == 5


def test_a_busy_verdict_outside_the_hold_does_not_gate_live_data():
    """ARDOP's scope stands: a timeout the WINDOW budget governs (no fallback armed) is live
    in-session recovery and is never gated, busy or not."""
    clock = FakeClock()
    busy = _Busy()
    a, b = _pair(900.0, clock, channel_busy=busy)
    _open(a, b, clock)
    busy.busy = True                                # taken after the session opened
    clock.t += 50.0
    a.ingest([], SNR)
    a.fade_fallback_airtime_s = None
    act = a.advance()
    assert not a.hold_active and act.frames and a.hold_lbt_deferrals == 0


def test_a_broken_sensor_fails_open_in_the_hold():
    def boom() -> bool:
        raise RuntimeError("sensor fault")
    clock = FakeClock()
    a, b = _pair(900.0, clock, channel_busy=boom)
    _open(a, b, clock)
    clock.t += 50.0
    a.ingest([], SNR)
    a.fade_fallback_airtime_s = 45.804
    act = a.advance()
    assert a.hold_active and act.frames and a.hold_lbt_deferrals == 0
