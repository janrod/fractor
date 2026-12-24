"""The station daemon's native API (`scripts/stations/station_api.py`, `prd_ui_design_system_2026-12-06.md` §2.10a):
a hello on connect, `watch`, every station log record pushed as written, the same order to two clients, and a slow
client never delaying the station (falsifiers API1 and API4, in process)."""
from __future__ import annotations

import importlib.util
import json
import socket
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "stations"


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def api_mod():
    return _load("station_api_t", "station_api.py")


class _Client:
    def __init__(self, port: int) -> None:
        self.s = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.buf = b""

    def send(self, obj: dict) -> None:
        self.s.sendall((json.dumps(obj) + "\n").encode())

    def recv(self) -> dict:
        while b"\n" not in self.buf:
            chunk = self.s.recv(65536)
            assert chunk, "the daemon closed the connection"
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def until(self, pred, n: int = 50) -> dict:
        for _ in range(n):
            m = self.recv()
            if pred(m):
                return m
        raise AssertionError("no matching message")


def _watching(port: int) -> _Client:
    c = _Client(port)
    hello = c.recv()
    assert hello["type"] == "hello" and hello["api"] == 1
    c.send({"cmd": "watch", "id": 1})
    assert c.until(lambda m: m.get("type") == "reply")["ok"] is True
    return c


def test_hello_carries_the_state_snapshot(api_mod):
    api = api_mod.StationApi(port=0, version="t", hello=lambda: {"callsign": "JA1ZZZ", "listening": True}).start()
    try:
        c = _Client(api.port)
        h = c.recv()
        assert h["type"] == "hello" and h["version"] == "t" and h["state"]["callsign"] == "JA1ZZZ"
    finally:
        api.close()


def test_a_log_record_reaches_a_watching_client_within_50_ms(api_mod):
    """API1 in process: from the station's log call to the client's receipt, p95 under 50 ms over 40 records."""
    st = _load("station_v0_03_api", "station_v0_03.py")
    api = api_mod.StationApi(port=0).start()
    st.LOG_OFFSET_SINKS.append(api.log_sink)
    try:
        c = _watching(api.port)
        log = st.SessionLog(None, {"callsign": "JA1ZZZ"})
        lags = []
        for i in range(40):
            t0 = time.time()
            log("tx", n=i, frames=["DATA"])
            m = c.until(lambda m: m.get("type") == "event")
            lags.append(time.time() - t0)
            assert m["rec"]["event"] == "tx" and m["rec"]["n"] == i and m["rec"]["callsign"] == "JA1ZZZ"
        lags.sort()
        assert lags[int(0.95 * len(lags)) - 1] < 0.05, lags
    finally:
        st.LOG_OFFSET_SINKS.clear()
        api.close()


def test_two_clients_see_the_same_events_in_the_same_order(api_mod):
    """API4."""
    api = api_mod.StationApi(port=0).start()
    try:
        a, b = _watching(api.port), _watching(api.port)
        for i in range(20):
            api.publish({"event": "rx", "n": i})
        got = [[c.until(lambda m: m.get("type") == "event")["rec"]["n"] for _ in range(20)] for c in (a, b)]
        assert got[0] == got[1] == list(range(20))
    finally:
        api.close()


def test_a_client_that_never_reads_does_not_delay_publishing(api_mod):
    """The station's log calls publish(); a stalled client is dropped by the dispatcher, never waited on."""
    api = api_mod.StationApi(port=0).start()
    try:
        stalled = _Client(api.port)
        stalled.recv()
        stalled.send({"cmd": "watch", "id": 1})
        t0 = time.time()
        for i in range(2000):
            api.publish({"event": "rx", "n": i, "pad": "x" * 2000})
        assert time.time() - t0 < 0.5
        live = _watching(api.port)
        api.publish({"event": "session", "n": 99})
        # Match the event itself: the live client may join while the dispatcher still drains the 2000 `rx`
        # events, one of which also carries n == 99 (the race that failed 1 run in 3-5 on the mini, 2026-12-07).
        got = live.until(lambda m: m.get("type") == "event" and m["rec"].get("event") == "session", n=3000)
        assert got["rec"]["n"] == 99
    finally:
        api.close()


def test_unknown_commands_and_bad_json_are_answered_not_fatal(api_mod):
    api = api_mod.StationApi(port=0).start()
    try:
        c = _Client(api.port)
        c.recv()
        c.s.sendall(b"not json\n")
        assert c.recv()["ok"] is False
        c.send({"cmd": "frobnicate", "id": 7})
        r = c.recv()
        assert r["reply"] == 7 and r["ok"] is False and "unknown" in r["error"]
        c.send({"cmd": "ping", "id": 8})
        assert c.recv()["ok"] is True
    finally:
        api.close()


class _FakeCap:
    """A capture's history ring as the audio tap sees it."""

    def __init__(self, rate: int = 48000) -> None:
        import numpy as np
        self.rate, self.closed = rate, False
        self.x = np.zeros(0, dtype=np.float32)

    def history_since(self, cursor: int, max_n: int):
        new = min(self.x.size - cursor, max_n)
        return self.x[self.x.size - new:].copy(), self.x.size


def test_the_audio_tap_streams_the_capture_exactly_to_a_watching_client(api_mod):
    """§2.10a step 4: the band display follows the station's own capture. 16-bit PCM round-trips within one LSB, and
    the events concatenate to the audio written after the tap first saw the capture, no gap, no overlap."""
    import base64

    import numpy as np
    cap = _FakeCap()
    api = api_mod.StationApi(port=0).start()
    tap = api_mod.AudioTap(api, capture=lambda: cap)
    try:
        assert tap.tick() is False                       # nobody watching: nothing read, nothing sent
        c = _watching(api.port)
        rng = np.random.default_rng(1)
        cap.x = (0.3 * rng.standard_normal(4800)).astype(np.float32)
        assert tap.tick() is False                       # the first read of a capture starts from now
        sent = []
        for _ in range(5):
            chunk = (0.3 * rng.standard_normal(9600)).astype(np.float32)
            cap.x = np.concatenate([cap.x, chunk])
            sent.append(chunk)
            assert tap.tick() is True
        got = []
        for _ in range(5):
            m = c.until(lambda m: m.get("type") == "event" and m["rec"].get("event") == "audio")
            rec = m["rec"]
            assert rec["fs"] == 48000
            got.append(np.frombuffer(base64.b64decode(rec["pcm16"]), dtype="<i2").astype(np.float32) / 32768.0)
        want = np.clip(np.concatenate(sent), -1.0, 1.0 - 1 / 32768)
        y = np.concatenate(got)
        assert y.size == want.size
        assert np.max(np.abs(y - want)) <= 0.5 / 32768 + 1e-9
    finally:
        tap.close()
        api.close()


def test_the_station_serves_its_api_when_asked(api_mod):
    """--api-port: a UI-launched station serves the session-log sink and the audio tap on loopback."""
    st = _load("station_v0_03_apiport", "station_v0_03.py")
    n0 = len(st.LOG_OFFSET_SINKS)
    api = st._start_station_api(0)
    try:
        assert api is not None and api.port > 0 and len(st.LOG_OFFSET_SINKS) == n0 + 1
        c = _Client(api.port)
        assert c.recv()["version"].startswith("station ")
    finally:
        if api is not None:
            st.LOG_OFFSET_SINKS.remove(api.log_sink)
            api.close()


def test_a_console_that_attaches_and_leaves_is_counted_both_ways(api_mod):
    """Option C (owner 2026-12-11, `prd_station_detach_2026-12-11.md`): a client that sends ``attach`` is an operator
    console for as long as its socket is open, and its closing (a console that dies: the OS closes the socket) is
    reported to the daemon, which stops answering calls while none is attached."""
    seen = []
    api = api_mod.StationApi(port=0, version="t", on_consoles=seen.append).start()
    try:
        a, b = _Client(api.port), _Client(api.port)
        a.recv(), b.recv()
        a.send({"cmd": "attach", "id": 1})
        assert a.until(lambda m: m.get("type") == "reply")["consoles"] == 1
        b.send({"cmd": "watch", "id": 1})                 # a watcher is not a console
        b.until(lambda m: m.get("type") == "reply")
        assert api.consoles() == 1 and seen == [1]
        a.s.close()
        for _ in range(100):
            if seen[-1:] == [0]:
                break
            time.sleep(0.02)
        assert seen == [1, 0] and api.consoles() == 0
        b.s.close()
        time.sleep(0.2)
        assert seen == [1, 0]                             # a watcher leaving changes nothing
    finally:
        api.close()


# ---- UI review A1 (owner 2026-12-12, "API with replay"): offsets on events, ``watch since`` ------------------------

def _events(c: _Client, n: int) -> list[dict]:
    return [c.until(lambda m: m.get("type") == "event", n=5000) for _ in range(n)]


def test_a_logged_record_carries_its_end_offset_in_the_session_log(api_mod, tmp_path):
    st = _load("station_v0_03_off", "station_v0_03.py")
    api = api_mod.StationApi(port=0, log_path=str(tmp_path / "s.jsonl")).start()
    st.LOG_OFFSET_SINKS.append(api.log_sink)
    try:
        c = _watching(api.port)
        log = st.SessionLog(str(tmp_path / "s.jsonl"), {"callsign": "JA1ZZZ"})
        for i in range(5):
            log("tx", n=i)
            m = c.until(lambda m: m.get("type") == "event")
            assert m["rec"]["n"] == i and m["off"] == (tmp_path / "s.jsonl").stat().st_size
    finally:
        st.LOG_OFFSET_SINKS.clear()
        api.close()


def test_watch_since_replays_then_streams_with_nothing_lost_or_twice(api_mod, tmp_path):
    """A client joining while the station writes as fast as it can gets every record once, in order: the replay up to
    the file's end at its read, then the live events past it."""
    import threading
    st = _load("station_v0_03_since", "station_v0_03.py")
    path = tmp_path / "s.jsonl"
    api = api_mod.StationApi(port=0, log_path=str(path)).start()
    st.LOG_OFFSET_SINKS.append(api.log_sink)
    try:
        log = st.SessionLog(str(path), {"callsign": "JA1ZZZ"})
        for i in range(200):
            log("rx", n=i, pad="x" * 200)
        n_total = 1200
        writer = threading.Thread(target=lambda: [log("rx", n=i, pad="x" * 200) for i in range(200, n_total)])
        writer.start()
        c = _Client(api.port)
        c.recv()
        c.send({"cmd": "watch", "id": 7, "since": 0})
        assert c.until(lambda m: m.get("type") == "reply")["ok"] is True
        got = _events(c, n_total)
        writer.join()
        assert [m["rec"]["n"] for m in got] == list(range(n_total))
        offs = [m["off"] for m in got]
        assert offs == sorted(offs) and len(set(offs)) == n_total and offs[-1] == path.stat().st_size
        assert got[0].get("replay") is True and got[-1].get("replay") is None
    finally:
        st.LOG_OFFSET_SINKS.clear()
        api.close()


def test_watch_since_an_offset_resumes_after_the_last_record_seen(api_mod, tmp_path):
    path = tmp_path / "s.jsonl"
    lines = [json.dumps({"event": "rx", "n": i}) + "\n" for i in range(10)]
    path.write_text("".join(lines))
    since = sum(len(x) for x in lines[:6])
    api = api_mod.StationApi(port=0, log_path=str(path)).start()
    try:
        c = _Client(api.port)
        c.recv()
        c.send({"cmd": "watch", "id": 1, "since": since})
        c.until(lambda m: m.get("type") == "reply")
        assert [m["rec"]["n"] for m in _events(c, 4)] == [6, 7, 8, 9]
        with open(path, "a") as fh:                       # a live event past the replay
            fh.write(json.dumps({"event": "rx", "n": 10}) + "\n")
            api.publish({"event": "rx", "n": 10}, off=fh.tell())
        m = c.until(lambda m: m.get("type") == "event")
        assert m["rec"]["n"] == 10 and m["off"] == path.stat().st_size and "replay" not in m
    finally:
        api.close()


def test_watch_since_is_refused_without_a_log_or_past_its_end(api_mod, tmp_path):
    path = tmp_path / "s.jsonl"
    path.write_text(json.dumps({"event": "rx"}) + "\n")
    for log_path, since in ((None, 0), (str(tmp_path / "absent.jsonl"), 0), (str(path), 10_000), (str(path), -1)):
        api = api_mod.StationApi(port=0, log_path=log_path).start()
        try:
            c = _Client(api.port)
            c.recv()
            c.send({"cmd": "watch", "id": 1, "since": since})
            r = c.until(lambda m: m.get("type") == "reply")
            assert r["ok"] is False and r["error"], (log_path, since, r)
        finally:
            api.close()
