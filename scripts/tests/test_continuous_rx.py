"""When the station opens a window in the past, and when it must not (the frame-driven receiver, 2026-11-22).

`docs/reference/prd_frame_driven_receiver_2026-11-22.md` §3.2, replacing continuous receive's idle-only lookback
(2026-10-06, F_C4): every window that follows no key-down of ours opens where the previous window's search stopped,
never before our own last key-up, within the capture's history ring -- so no audio between our key-downs goes
unsearched, and a lookback can never contain our own transmission. The capture and the decode are stubbed; the
decision is the station's real code, on a clock the test owns.
"""

from __future__ import annotations

import argparse
from types import SimpleNamespace

import numpy as np
import pytest

import scripts.stations.station_v0_03 as station
from arq.streaming_rx import GAPLESS_LOOKBACK_MAX_S, KEYUP_GUARD_S


class _Cap:
    fs = 48000.0

    def __init__(self):
        self.starts: list[float] = []
        self.lookback_s = 0.0

    def start(self, lookback_s: float = 0.0):
        self.starts.append(float(lookback_s))
        self.lookback_s = float(lookback_s)

    def stop(self):
        return np.zeros(10)


class _Streamer:
    fs = 48000.0
    last_gap_line = None

    def __init__(self):
        self.heard: list = []

    def capture_burst(self, cap, action, reply_at):
        return SimpleNamespace(heard=list(self.heard), meas=float("nan"), used=None,
                               carrier_drop_elapsed_s=None, burst_end_reason="ceiling",
                               elapsed_at_stop_s=1.0, searched_to_elapsed_s=1.0, onset=None, span=np.zeros(4))


    def _decode_slots(self, span):
        return 1


class _Clock:
    def __init__(self, t: float = 100.0):
        self.t = float(t)

    def __call__(self) -> float:
        return self.t


def _args() -> argparse.Namespace:
    """A responder's ``station.build`` arguments (the shape ``station.main`` parses)."""
    return argparse.Namespace(role="responder", message="", pinned=True, no_chase=False, t2=False, acq_gate=None,
                              acq_gate_audit=0, robust_establish=True, allow_cross_fs=True, session_id=42,
                              callsign="JA1CALL", max_burst=1, doppler=0.1)


def _turn(continuous=True):
    args = _args()
    link, sess = station.build(args)
    log = station.SessionLog(None, {})
    turn = station.RxTurn(link, sess, log, verbose=False, continuous_rx=continuous)
    turn.streamer = _Streamer()
    turn.after_decode = lambda *a, **k: k.get("window")
    return turn, link, sess


def _window(turn, cap, frames=(), clock=None, key_t0=None):
    act = SimpleNamespace(frames=list(frames), listen_s=150.0)
    kw = {"clock": clock} if clock is not None else {}
    return turn.receive_streaming(cap, act, n=1, key_t0=key_t0, **kw)


def test_a_window_opens_where_the_last_search_stopped():
    """s250's case (`RF-bench` 2026-11-22): the next window follows a decode that took 12 s; it hears those 12 s."""
    turn, _l, _s = _turn()
    cap, clk = _Cap(), _Clock(100.0)
    _window(turn, cap, clock=clk)              # first window: nothing searched before it
    clk.t = 113.2                              # it searched to 101.0 (open 100 + 1.0); 12.2 s since
    _window(turn, cap, clock=clk)
    assert cap.starts[0] == 0.0
    assert cap.starts[1] == pytest.approx(12.2)


def test_a_window_after_a_decoded_burst_opens_at_where_that_search_stopped_too():
    """Gapless whatever the last window heard: it stopped searching at its decoded burst's end, not before."""
    turn, _l, _s = _turn()
    cap, clk = _Cap(), _Clock(100.0)
    turn.streamer.heard = [object()]
    _window(turn, cap, clock=clk)
    turn.streamer.heard = []
    clk.t = 104.0
    _window(turn, cap, clock=clk)
    assert cap.starts == [0.0, pytest.approx(3.0)]


def test_no_lookback_after_our_own_key_down():
    """F_C4: a window that follows a transmission must not hear it."""
    turn, _l, _s = _turn()
    cap, clk = _Cap(), _Clock(100.0)
    _window(turn, cap, clock=clk)
    clk.t = 110.0
    _window(turn, cap, frames=[object()], clock=clk)    # we keyed before this one
    assert cap.starts[1] == 0.0


def test_never_before_our_last_key_up():
    """A key-down that was not this window's own (a CW ID, a ramp) still bounds the lookback."""
    turn, _l, _s = _turn()
    cap, clk = _Cap(), _Clock(100.0)
    _window(turn, cap, clock=clk)
    clk.t = 113.2
    _window(turn, cap, clock=clk, key_t0={"last_up": 108.0})
    assert cap.starts[1] == pytest.approx(113.2 - (108.0 + KEYUP_GUARD_S))


def test_the_lookback_stays_inside_the_history_ring():
    turn, _l, _s = _turn()
    cap, clk = _Cap(), _Clock(100.0)
    _window(turn, cap, clock=clk)
    clk.t = 700.0
    _window(turn, cap, clock=clk)
    assert cap.starts[1] == pytest.approx(GAPLESS_LOOKBACK_MAX_S)


def test_off_switch():
    turn, _l, _s = _turn(continuous=False)
    cap, clk = _Cap(), _Clock(100.0)
    for k in range(3):
        clk.t = 100.0 + 10.0 * k
        _window(turn, cap, clock=clk)
    assert cap.starts == [0.0, 0.0, 0.0]


def test_the_window_record_logs_the_lookback():
    turn, _l, _s = _turn()
    cap, clk = _Cap(), _Clock(100.0)
    w1 = _window(turn, cap, clock=clk)
    clk.t = 113.2
    w2 = _window(turn, cap, clock=clk)
    assert w1[0]["lookback_s"] == 0.0 and w2[0]["lookback_s"] == pytest.approx(12.2)


def test_a_dead_capture_is_reported_and_stops_the_station():
    """`RF-bench` 2026-10-07: a capture of exact zeros ran a whole session deaf, silently."""
    turn, _l, _s = _turn()
    cap = _Cap()
    events = []
    turn.log = lambda ev, **k: events.append(ev)
    dead = np.zeros(int(3 * turn.streamer.fs))
    turn.streamer.capture_burst = lambda *a, **k: SimpleNamespace(
        heard=[], meas=float("nan"), used=None, carrier_drop_elapsed_s=None,
        burst_end_reason="ceiling", elapsed_at_stop_s=1.0, onset=None, span=dead)
    _window(turn, cap)
    assert events.count("dead_input") == 1
    with pytest.raises(station.DeadInput):
        _window(turn, cap)


def test_band_noise_never_counts_as_dead():
    turn, _l, _s = _turn()
    cap = _Cap()
    noise = 1e-6 * np.random.default_rng(1).standard_normal(int(3 * turn.streamer.fs))
    turn.streamer.capture_burst = lambda *a, **k: SimpleNamespace(
        heard=[], meas=float("nan"), used=None, carrier_drop_elapsed_s=None,
        burst_end_reason="ceiling", elapsed_at_stop_s=1.0, onset=None, span=noise)
    for _ in range(4):
        _window(turn, cap)
    assert turn._dead_windows == 0
