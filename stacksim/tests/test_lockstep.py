"""Lockstep stack-sim (`docs/reference/prd_harnesses_2026-11-25.md` §8): the medium steps only while every station waits,
and a station's sleep on the medium's clock always waits for a later sample."""
from __future__ import annotations

import socket
import threading
import time

import pytest

from stacksim import vclock, wire
from stacksim.medium import Medium


def _station(port: int, name: str, waits: list[int], got: list[int]) -> socket.socket:
    s = socket.create_connection(("127.0.0.1", port))
    wire.send_json(s, wire.HELLO, {"name": name})
    wire.recv(s)

    def rd():
        while True:
            try:
                k, p = wire.recv(s)
            except Exception:  # noqa: BLE001 - the medium closed
                return
            if k == wire.RX:
                i, blk = wire.decode_rx(p)
                got.append(i + blk.size)
    threading.Thread(target=rd, daemon=True).start()
    for u in waits:
        wire.send_json(s, wire.WAIT, {"until": u})
        time.sleep(0.02)
    return s


def test_the_medium_steps_no_further_than_the_earliest_wait():
    """A waits once (to 2400) and then computes; B asks for far more. The medium stops at A's wait: a computing station
    holds it still."""
    m = Medium(lambda a, b, t: 20.0, lockstep_stations=2)
    port = m.serve("127.0.0.1", 0)
    ga, gb = [], []
    _station(port, "A", [2400], ga)
    _station(port, "B", [480 * k for k in range(1, 60)], gb)
    time.sleep(1.0)
    try:
        assert m.index == 2400, m.index
        assert ga[-1] == gb[-1] == 2400
    finally:
        m.stop()


def test_nothing_moves_until_every_station_has_waited():
    m = Medium(lambda a, b, t: 20.0, lockstep_stations=2)
    port = m.serve("127.0.0.1", 0)
    _station(port, "B", [480 * k for k in range(1, 20)], [])
    time.sleep(0.5)
    try:
        assert m.index == 0, "the medium stepped before both stations were up"
    finally:
        m.stop()


class _FakeClient:
    """The stand-in's client as the clock sees it: a sample count, a condition, a WAIT sink."""

    def __init__(self):
        self.fs, self.vindex, self.closed = 48000.0, 14400, False
        self.cv = threading.Condition()
        self.sent: list[int] = []

        self.clock: tuple[int, float] | None = None

    def send_clock(self, base_index: int, base_wall: float) -> None:
        self.clock = (base_index, base_wall)

    def send_wait(self, until: int) -> None:
        self.sent.append(until)
        with self.cv:                         # the medium answers at once: one block on
            self.vindex = max(self.vindex, until)
            self.cv.notify_all()


@pytest.mark.parametrize("dt", [0.0, 1e-9, 2e-5, 0.003])
def test_a_sleep_on_the_medium_clock_waits_for_a_later_sample(dt):
    """2026-11-26: a capture pacing on its own sample clock asked for a few microseconds; through a float round trip it
    asked for the sample it already had, the medium did not count that as a wait, and the station livelocked."""
    c = _FakeClient()
    vc = vclock.VirtualClock(lambda: c)
    vc.go_live()
    before = c.vindex
    vc.sleep(dt)
    assert c.sent and c.sent[-1] > before, (dt, c.sent, before)


def test_going_live_tells_the_medium_where_the_stations_clock_starts():
    """The scorer maps a lockstep station's stamps through this pair; without it two identical runs' adaptation times
    differed by up to 3.3 s (2026-11-26), interpolated through the medium's real wall stamps."""
    c = _FakeClient()
    vc = vclock.VirtualClock(lambda: c)
    vc.go_live()
    assert c.clock == (14400, vc.base_wall)
    c.vindex += 96000
    assert vc.time() - c.clock[1] == pytest.approx(2.0)


def test_the_scorer_maps_a_lockstep_stations_stamps_through_its_clock(tmp_path):
    import json
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "stacksim"))
    import run  # noqa: E402

    # The medium's wall stamps run on a different clock (here 1000 s off); the station's clock went live at sample
    # 48000 (1.0 s) at its wall 500.0, and B's window opened 2.5 s later on that clock.
    ev = [{"event": "serve", "t": 0.0, "wall": 9000.0, "fs": 48000.0},
          {"event": "clock", "t": 0.0, "wall": 9001.0, "station": "B", "base_index": 48000, "base_wall": 500.0},
          {"event": "snr", "t": 0.0, "wall": 9000.0, "pairs": {"A>B": 10.0, "B>A": 10.0}},
          {"event": "snr", "t": 100.0, "wall": 9100.0, "pairs": {"A>B": 10.0, "B>A": 10.0}}]
    rx = {"event": "rx", "heard": 1, "snr4k_db": 9.0, "rung_used": 2, "frames": ["DATA"], "state": "active",
          "slots": 1, "window_open_wall": 502.5}
    (tmp_path / "B.jsonl").write_text(json.dumps({"event": "start"}) + "\n" + json.dumps(rx) + "\n")
    (tmp_path / "A.jsonl").write_text(json.dumps({"event": "start"}) + "\n")
    run.adaptation(tmp_path, ev)
    row = json.loads((tmp_path / "adaptation.jsonl").read_text().splitlines()[0])
    assert row["dir"] == "A>B" and row["t"] == 3.5


def _play_waits(monkeypatch, host_uptime_s: float, pin: bool) -> list[int]:
    """The WAITs a station sends playing a run of frames and waiting each out as `netsd.wait` does (the end minus now,
    capped at 0.05 s a sleep), on a host whose monotonic clock reads ``host_uptime_s``."""
    monkeypatch.setattr(vclock, "_monotonic", lambda: host_uptime_s)
    c = _FakeClient()
    vc = vclock.VirtualClock(lambda: c)
    if pin:
        vc.pin_origin()
    vc.go_live()
    for n in range(1, 3000, 7):
        end = vc.monotonic() + 0.01 + n / c.fs
        while (left := end - vc.monotonic()) > 0:
            vc.sleep(min(left, 0.05))
    return c.sent


def test_a_stations_waits_do_not_depend_on_the_hosts_uptime(monkeypatch):
    """2026-12-10: the clock's base was the host's monotonic time, and the float grid under base + elapsed doubles at each
    power of two, so the same play waited a sample later on a host past 2**19 s of uptime (the Mac mini between the
    afternoon and the night: WGN 15 dB@3k seed 1 read 3211.6 bps, then 2659.8). Unpinned the waits differ by binade;
    pinned at `MONO_ORIGIN_S` they are one sequence."""
    hosts = (132312.6, 400000.0, 534212.8)
    unpinned = [_play_waits(monkeypatch, h, pin=False) for h in hosts]
    assert any(w != unpinned[0] for w in unpinned[1:]), "the scenario no longer shows the binade effect"
    pinned = [_play_waits(monkeypatch, h, pin=True) for h in hosts]
    assert all(w == pinned[0] for w in pinned[1:])


def test_the_pinned_clock_is_continuous_at_the_switch(monkeypatch):
    """Pinning shifts the clock before the capture opens as well as after, so the bring-up's stamps and the medium's
    clock are one timeline (`go_live`'s contract), and the base sits in the binade `MONO_ORIGIN_S` names."""
    monkeypatch.setattr(vclock, "_monotonic", lambda: 534212.8)
    c = _FakeClient()
    vc = vclock.VirtualClock(lambda: c)
    vc.pin_origin()
    before = vc.monotonic()
    vc.go_live()
    assert vc.monotonic() == before == vclock.MONO_ORIGIN_S
    assert 2 ** 18 <= vc.base_mono < 2 ** 19
