"""O5 (`prd_host_interface_2026-10-13.md`): the TNC's two TCP ports, driven by test clients against the simulated
engine.

Step 1's falsifier: a message delivered bit-exact, with ``BUFFER`` reaching 0 only after the peer acknowledged
it; the host can never key.

Step 2's falsifier in `sim` (owner 2026-10-23, stream sessions): two TNCs on a linked simulated engine carry a
B2F-shaped exchange through their ports, the caller's handshake, the listener's reply, a 3 kB message and FQ,
bit-exact each way, and both report ``DISCONNECTED``. The bench leg (Pat's VARA driver) is the radio half.
"""
from __future__ import annotations

import importlib.util
import socket
import threading
import time
from pathlib import Path

import pytest

TNC_PATH = Path(__file__).resolve().parents[1] / "stations" / "fractor_tnc.py"


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("fractor_tnc", TNC_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Client:
    def __init__(self, tnc):
        self.cmd = socket.create_connection(("127.0.0.1", tnc.cmd_port), timeout=60)
        self.data = socket.create_connection(("127.0.0.1", tnc.data_port), timeout=60)
        self.buf = b""
        self.rx = b""
        self._lock = threading.Lock()
        time.sleep(0.1)                           # let the accept threads take both sockets
        threading.Thread(target=self._read_data, daemon=True).start()

    def _read_data(self):
        while True:
            try:
                chunk = self.data.recv(65536)
            except OSError:
                return
            if not chunk:
                return
            with self._lock:
                self.rx += chunk

    def received(self) -> bytes:
        with self._lock:
            return self.rx

    def wait_rx(self, want: bytes, timeout: float = 60.0) -> bytes:
        t_end = time.monotonic() + timeout
        while want not in self.received():
            if time.monotonic() > t_end:
                raise AssertionError(f"never received {want[:40]!r}; have {self.received()[:80]!r}")
            time.sleep(0.01)
        return self.received()

    def send(self, line: str) -> None:
        self.cmd.sendall((line + "\r").encode())

    def line(self) -> str:
        while b"\r" not in self.buf:
            chunk = self.cmd.recv(4096)
            if not chunk:
                raise ConnectionError("TNC closed the command port")
            self.buf += chunk
        out, self.buf = self.buf.split(b"\r", 1)
        return out.decode()

    def until(self, pred, limit: int = 500) -> list[str]:
        seen = []
        for _ in range(limit):
            seen.append(self.line())
            if pred(seen[-1]):
                return seen
        raise AssertionError(f"never saw the expected line; saw {seen}")


@pytest.fixture
def tnc(mod):
    t = mod.TNC(mod.SimEngine(), cmd_port=0).start()
    yield t
    t.close()


def test_a_message_is_delivered_and_buffer_drains_only_then(mod, tnc):
    c = Client(tnc)
    c.send("VERSION")
    assert c.line().startswith("VERSION FRACTOR-TNC")       # VARA's prefix, Pat waits for it
    c.send("MYCALL JA1ABC")
    assert c.line() == "OK"
    c.send("CONNECT JA1ABC JA1XYZ")
    assert c.until(lambda s: s.startswith("CONNECTED"))[-1] == "CONNECTED JA1ABC JA1XYZ 2750"
    msg = b"Fractor over a TNC interface. " * 10
    c.data.sendall(msg)
    lines = c.until(lambda s: s == "BUFFER 0")
    assert any(s.startswith("BUFFER ") and s != "BUFFER 0" for s in lines), lines
    assert b"".join(tnc.engine.delivered) == msg          # verified whole at the far end
    c.send("DISCONNECT")
    assert c.until(lambda s: s.startswith("DISCONNECTED"))


def test_the_host_cannot_key_or_call_before_naming_itself(mod, tnc):
    c = Client(tnc)
    c.send("PTT ON")
    assert c.line().startswith("WRONG the modem keys the radio")
    c.send("CONNECT JA1ABC JA1XYZ")
    assert c.line() == "WRONG set MYCALL first"
    c.send("MYCALL not-a-call!")
    assert c.line() == "WRONG callsign"
    c.send("BW2300")
    assert c.line() == "OK"                               # a VARA settings verb, accepted


def test_bytes_outside_a_session_are_dropped_and_abort_clears(mod, tnc):
    c = Client(tnc)
    c.data.sendall(b"stray bytes before any session")
    time.sleep(0.2)
    assert tnc._unacked == 0
    c.send("MYCALL JA1ABC")
    c.line()
    c.send("ABORT")
    assert c.line() == "DISCONNECTED"
    assert not tnc.connected


def _b2f_through_two_tncs(mod, lose=frozenset()):
    ea, eb = mod.SimEngine.pair(lose=lose)
    ta, tb = mod.TNC(ea, cmd_port=0).start(), mod.TNC(eb, cmd_port=0).start()
    try:
        caller, listener = Client(ta), Client(tb)
        listener.send("MYCALL JA2CALL")
        assert listener.line() == "OK"
        listener.send("LISTEN ON")
        assert listener.line() == "OK"
        caller.send("MYCALL JA1CALL")
        assert caller.line() == "OK"
        caller.send("CONNECT JA1CALL JA2CALL")
        assert caller.until(lambda s: s.startswith("CONNECTED"))[-1] == "CONNECTED JA1CALL JA2CALL 2750"
        assert listener.until(lambda s: s.startswith("CONNECTED"))[-1] == "CONNECTED JA1CALL JA2CALL 2750"
        msg = bytes(range(256)) * 12
        caller.data.sendall(b"[PAT-0.15-B2FHM$]\r;FW: JA1CALL\r")
        listener.wait_rx(b";FW: JA1CALL\r")
        listener.data.sendall(b"[WL2K-5.0-B2FHM$]\r;PQ: 1234\rFF\r")
        caller.wait_rx(b"FF\r")
        caller.data.sendall(b"FC EM 12345 3072 3072 0\rF> 00\r" + msg)
        got = listener.wait_rx(msg)
        listener.data.sendall(b"FQ\r")
        caller.wait_rx(b"FQ\r")
        caller.send("DISCONNECT")
        assert caller.until(lambda s: s == "DISCONNECTED")
        assert listener.until(lambda s: s == "DISCONNECTED")
        assert got == b"[PAT-0.15-B2FHM$]\r;FW: JA1CALL\rFC EM 12345 3072 3072 0\rF> 00\r" + msg
        assert caller.received() == b"[WL2K-5.0-B2FHM$]\r;PQ: 1234\rFF\rFQ\r"
    finally:
        ta.close()
        tb.close()


def test_a_b2f_shaped_exchange_crosses_two_tncs_bit_exact(mod):
    _b2f_through_two_tncs(mod)


def test_the_exchange_survives_lost_bursts(mod):
    _b2f_through_two_tncs(mod, lose=frozenset({2, 5, 9, 14, 30}))


def test_a_call_to_a_tnc_that_is_not_listening_is_refused(mod):
    ea, eb = mod.SimEngine.pair()
    ta, tb = mod.TNC(ea, cmd_port=0).start(), mod.TNC(eb, cmd_port=0).start()
    try:
        caller = Client(ta)
        caller.send("MYCALL JA1CALL")
        caller.line()
        caller.send("CONNECT JA1CALL JA2CALL")
        assert caller.line() == "OK"
        assert caller.until(lambda s: s == "DISCONNECTED")   # Pat's dial waits for exactly this
        assert not ta.connected
    finally:
        ta.close()
        tb.close()


def test_the_session_loop_hands_a_radio_host_its_session(mod):
    """Bench 2026-10-23: the radio engine's host never learned its session, so BUFFER counted every byte
    ever written as unacknowledged and Pat's throttle stalled its next write. `stream_exchange` hands it
    over, and BUFFER falls once the peer acknowledges."""
    import importlib.util as u
    from arq.turn import TurnRole, TurnSession

    spec = u.spec_from_file_location("station_for_tnc_test", TNC_PATH.parent / "station_v0_03.py")
    st = u.module_from_spec(spec)
    spec.loader.exec_module(st)

    class _Tnc:
        def report_buffer(self, force=False):
            pass

        def deliver(self, data):
            pass

        def engine_event(self, kind, peer):
            pass

    host = mod._StreamHost(_Tnc())
    host.write(b"x" * 87)
    sess = TurnSession(TurnRole.INITIATOR, session_id=9, stream=True)
    assert host.sess is None
    st.stream_exchange(sess, host)
    assert host.sess is sess and host.unacked() == 87
    sess._tx_queue = []                       # the peer acknowledged everything
    assert host.unacked() == 0


def test_buffer_is_repeated_while_bytes_are_outstanding(mod):
    """Pat gives up a throttled write after 60 s without a BUFFER line; a deep turn can outlast that, so
    the TNC repeats the count while bytes are outstanding, even unchanged."""
    said = []

    class _Eng:
        host = None

        def attach(self, tnc):
            pass

    t = mod.TNC(_Eng(), cmd_port=0)
    t._say = said.append
    t.connected = True

    class _Host:
        def unacked(self):
            return 42
    t.engine.host = _Host()
    th = threading.Thread(target=t._buffer_refresh, kwargs={"period_s": 0.05}, daemon=True)
    th.start()
    time.sleep(0.3)
    t._stop.set()
    assert said.count("BUFFER 42") >= 3
    t.close()


def test_disconnect_answers_at_once_when_everything_is_acknowledged(mod):
    """Bench 2026-10-23 (deep): the message was delivered and flushed, but the over-the-air teardown took
    longer than Pat's 60 s DISCONNECT wait, and Pat reported a failed exchange. With nothing outstanding the
    TNC says DISCONNECTED at once and lets the link close on its own."""
    class _Host:
        closed = False

        def unacked(self):
            return 0

        def request_close(self):
            self.closed = True

    class _Eng:
        host = _Host()

        def attach(self, tnc):
            pass

    t = mod.TNC(_Eng(), cmd_port=0)
    t.connected = True
    assert t.handle("DISCONNECT") == "DISCONNECTED"
    assert t.engine.host.closed and not t.connected
    t.close()


def test_disconnect_with_bytes_outstanding_answers_when_the_buffer_empties(mod):
    """Bench 2026-10-24 (deep): Pat wrote `FQ` and sent DISCONNECT 2 s later; the 3 bytes were acknowledged
    after Pat's 60 s close wait, so Pat aborted. VARA's contract is "disconnect once the TX buffer is
    empty": the TNC answers OK, then DISCONNECTED the moment the count reaches zero, without waiting
    for the over-the-air teardown."""
    class _Host:
        closed = False
        n = 3

        def unacked(self):
            return self.n

        def request_close(self):
            self.closed = True

    class _Eng:
        host = _Host()

        def attach(self, tnc):
            pass

    t = mod.TNC(_Eng(), cmd_port=0)
    said = []
    t._say = said.append
    t.connected = True
    assert t.handle("DISCONNECT") == "OK"
    assert t.engine.host.closed and t.connected
    t.report_buffer()
    assert "DISCONNECTED" not in said
    t.engine.host.n = 0
    t.report_buffer()
    assert said[-1] == "DISCONNECTED" and not t.connected
    t.engine_event("closed", "")                      # the link's own teardown later: no second line
    assert said.count("DISCONNECTED") == 1
    t.close()


def test_disconnect_releases_the_host_once_its_bytes_are_taken_and_holds_a_connect_while_draining(mod):
    """Re-fly 4 (`RF-bench` 2026-10-25): FQ's acknowledgement took longer than Pat's 60 s close wait, and
    at depth it takes 300 s (`sim`, `scripts/run_pat_close.py`). Owner 2026-10-25: TCP's `close()` with
    SO_LINGER off. DISCONNECTED as soon as every host byte is in the session, which keeps delivering and
    tears the link down itself. A CONNECT meanwhile is answered OK and dialled when that session ends
    (BACKLOG O-redial, bench 2026-11-29 r3: the old refusal, a WRONG, hung Pat's dial, which waits only for
    CONNECTED or DISCONNECTED)."""
    class _Host:
        closed = False
        n = 3
        pending = 3

        def unacked(self):
            return self.n

        def pending_bytes(self):
            return self.pending

        def request_close(self):
            self.closed = True

    class _Eng:
        host = _Host()
        calls = []

        def attach(self, tnc):
            pass

        def connect(self, mycall, target):
            self.calls.append((mycall, target))

    t = mod.TNC(_Eng(), cmd_port=0)
    said = []
    t._say = said.append
    t.connected, t.mycall = True, "JA1CALL"
    assert t.handle("DISCONNECT") == "OK"              # bytes not yet taken by the session
    assert t.engine.host.closed and t.connected
    t.engine.host.pending = 0                           # the session pulled them
    t.report_buffer()
    assert said[-1] == "DISCONNECTED" and not t.connected
    assert t.handle("CONNECT JA1CALL N1CALL") == "" and said[-1] == "OK"   # held, not refused
    assert not t.engine.calls                           # nothing keys into the teardown
    t.engine_event("closed", "")                        # the drain ends: the held call is dialled
    assert t.engine.calls == [("JA1CALL", "N1CALL")]
    assert said.count("DISCONNECTED") == 1              # the drained session's end is not the call's
    t.engine_event("connected", "N1CALL")
    assert said[-1] == f"CONNECTED JA1CALL N1CALL {mod.BANDWIDTH}"
    t.close()


def test_a_connect_held_for_a_drain_is_cancelled_by_the_hosts_disconnect(mod):
    """Pat cancels a dial with DISCONNECT and waits for DISCONNECTED (Pat-Vara `DialURLContext`): a held
    call never keyed, so the cancel is answered at once and the drain's end dials nothing."""
    class _Eng:
        host = None
        calls = []

        def attach(self, tnc):
            pass

        def connect(self, mycall, target):
            self.calls.append((mycall, target))

    t = mod.TNC(_Eng(), cmd_port=0)
    said = []
    t._say = said.append
    t.mycall, t._draining = "JA1CALL", True
    assert t.handle("CONNECT JA1CALL N1CALL") == "" and said == ["OK"]
    assert t.handle("DISCONNECT") == "DISCONNECTED"
    t.engine_event("closed", "")
    assert not t.engine.calls and said == ["OK"] and not t._connecting
    assert t.handle("CONNECT JA1CALL N1CALL") == "" and t.engine.calls == [("JA1CALL", "N1CALL")]
    t.close()


def test_disconnect_with_every_byte_already_taken_answers_at_once(mod):
    class _Host:
        def unacked(self):
            return 3

        def pending_bytes(self):
            return 0

        def request_close(self):
            pass

    class _Eng:
        host = _Host()

        def attach(self, tnc):
            pass

    t = mod.TNC(_Eng(), cmd_port=0)
    said = []
    t._say = said.append
    t.connected = True
    assert t.handle("DISCONNECT") == ""
    assert said == ["DISCONNECTED"] and t._draining
    t.close()


def _radio_engine(mod, monkeypatch, outcomes):
    """A RadioEngine on the real station module with `run_held` stubbed: each call takes its outcome from
    ``outcomes`` ("ok" or an exit code to raise) and records the bring-up it was handed."""
    import types
    eng = mod.RadioEngine([])
    seen, drops = [], []

    def run_held(st, args, cleanups, n=0):
        seen.append(st)
        out = outcomes.pop(0)
        if out != "ok":
            raise SystemExit(out)
        return (st if st is not None else object()), 0
    monkeypatch.setattr(eng.station, "run_held", run_held)
    monkeypatch.setattr(eng.station, "_drop", lambda c: drops.append(len(seen)))
    monkeypatch.setattr(eng, "_args", lambda role, mycall, target="": types.SimpleNamespace())
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(eng, "_bring_up_at_start", lambda cleanups: None)   # D1b's own tests below
    eng.tnc = types.SimpleNamespace(mycall="JA1ZZZ")
    return eng, seen, drops


def test_the_radio_engine_keeps_one_bring_up_across_sessions(mod, monkeypatch):
    """Station PRD §8 step 3b: the second CONNECT runs on the bring-up the first made, and the station is released only
    when the engine ends."""
    eng, seen, drops = _radio_engine(mod, monkeypatch, ["ok", "ok"])
    for job in (("initiator", "JA1ZZZ", "JA2YYY"), ("initiator", "JA1ZZZ", "JA2YYY"), ("stop", "", "")):
        eng._jobs.put(job)
    eng.run_forever()
    assert seen[0] is None and seen[1] is not None
    assert drops == [2], "released between sessions, or not at the end"


def test_a_fault_drops_the_engines_bring_up(mod, monkeypatch):
    """A blocked preflight (exit 2) releases the station; the next session brings it up again."""
    eng, seen, drops = _radio_engine(mod, monkeypatch, [2, "ok"])
    for job in (("initiator", "JA1ZZZ", "JA2YYY"), ("initiator", "JA1ZZZ", "JA2YYY"), ("stop", "", "")):
        eng._jobs.put(job)
    eng.run_forever()
    assert seen == [None, None] and drops[0] == 1


def test_the_engine_brings_the_station_up_when_it_starts(mod, monkeypatch):
    """BACKLOG 4d D1b (owner 2026-12-06): with a callsign configured the engine brings the station up before any job, so
    the first CONNECT runs on that bring-up (`RF-bench` 2026-12-06: the first dial carried 39-73 s of it)."""
    import types
    eng, seen, drops = _radio_engine(mod, monkeypatch, ["ok"])
    monkeypatch.setattr(eng, "_bring_up_at_start", mod.RadioEngine._bring_up_at_start.__get__(eng))
    monkeypatch.setattr(eng, "_parse", lambda argv: types.SimpleNamespace(callsign="ja1zzz"))
    made = object()
    calls = []
    monkeypatch.setattr(eng.station, "bring_up_idle", lambda args, cleanups: calls.append(args) or made)
    for job in (("initiator", "JA1ZZZ", "JA2YYY"), ("stop", "", "")):
        eng._jobs.put(job)
    eng.run_forever()
    assert len(calls) == 1 and seen == [made]


def test_the_engine_waits_for_a_callsign_before_bringing_up(mod, monkeypatch):
    """With no callsign configured (the station's ``N0CALL`` default) nothing is brought up at start: the first session
    brings the station up for the host's MYCALL, as before."""
    import types
    eng, seen, drops = _radio_engine(mod, monkeypatch, ["ok"])
    monkeypatch.setattr(eng, "_bring_up_at_start", mod.RadioEngine._bring_up_at_start.__get__(eng))
    monkeypatch.setattr(eng, "_parse", lambda argv: types.SimpleNamespace(callsign="N0CALL"))
    monkeypatch.setattr(eng.station, "bring_up_idle", lambda args, cleanups: pytest.fail("brought up with N0CALL"))
    for job in (("initiator", "JA1ZZZ", "JA2YYY"), ("stop", "", "")):
        eng._jobs.put(job)
    eng.run_forever()
    assert seen == [None]


def test_a_queued_connect_is_a_pending_dial(mod):
    """BACKLOG 4d D1c: the engine reports a host's CONNECT waiting in its queue, which a listening responder reads to
    end its idle listen; a re-armed listen alone is not a dial."""
    eng = mod.RadioEngine.__new__(mod.RadioEngine)
    import queue
    eng._jobs = queue.Queue()
    eng._jobs.put(("responder", "JA1ZZZ", ""))
    assert eng.dial_pending() is False
    eng._jobs.put(("initiator", "JA1ZZZ", "JA2YYY"))
    assert eng.dial_pending() is True


def test_an_idle_listen_ended_for_a_dial_is_not_the_dials_outcome(mod):
    """BACKLOG 4d D1c: the TNC reports a closed session to a connecting host as DISCONNECTED, so the listen that ended
    for the host's own dial must not report closed (Pat's call would read failed); a session that connected still does,
    and so does an idle listen with no dial waiting."""
    import types
    events = []
    pending = {"v": True}
    tnc = types.SimpleNamespace(engine=types.SimpleNamespace(dial_pending=lambda: pending["v"]),
                                engine_event=lambda kind, peer: events.append(kind))
    h = mod._StreamHost.__new__(mod._StreamHost)
    h.tnc = tnc
    h.closed_reported = False
    h.on_event("idle", "")
    h.on_event("closed", "")
    assert events == ["idle"] and h.closed_reported
    h2 = mod._StreamHost.__new__(mod._StreamHost)
    h2.tnc, h2.closed_reported = tnc, False
    h2.on_event("connected", "JA2YYY")
    h2.on_event("closed", "JA2YYY")
    assert events[-2:] == ["connected", "closed"]
    pending["v"] = False
    h3 = mod._StreamHost.__new__(mod._StreamHost)
    h3.tnc, h3.closed_reported = tnc, False
    h3.on_event("closed", "")
    assert events[-1] == "closed"


def test_the_tnc_says_ptt_on_and_off(mod):
    """VARA's PTT lines (station PRD §2 item 2): the engine's ptt events become ``PTT ON`` / ``PTT OFF``."""
    said = []
    t = mod.TNC.__new__(mod.TNC)
    t._say = said.append
    t.engine_event("ptt_on", "")
    t.engine_event("ptt_off", "")
    assert said == ["PTT ON", "PTT OFF"]


def test_the_station_reports_ptt_around_every_key_down_even_a_failed_one():
    import importlib.util
    spec = importlib.util.spec_from_file_location("st_ptt", TNC_PATH.parent / "station_v0_03.py")
    st = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(st)
    events = []

    class Host:
        def on_event(self, kind, peer):
            events.append(kind)

    def keyed(*a, **k):
        events.append("keyed")

    def fails(*a, **k):
        events.append("keyed")
        raise RuntimeError("the rig refused")
    st._ptt_reporting(keyed, Host())(None)
    with pytest.raises(RuntimeError):
        st._ptt_reporting(fails, Host())(None)
    assert events == ["ptt_on", "keyed", "ptt_off"] * 2
    assert st._ptt_reporting(keyed, None) is keyed


def test_the_tnc_says_busy_on_and_off(mod):
    said = []
    t = mod.TNC.__new__(mod.TNC)
    t._say = said.append
    t.engine_event("busy_on", "")
    t.engine_event("busy_off", "")
    assert said == ["BUSY ON", "BUSY OFF"]


def test_the_station_tells_its_host_each_change_of_the_busy_verdict():
    """BUSY ON when the listen-before-talk detector turns busy, BUSY OFF when it clears, once per change."""
    import importlib.util
    import types
    spec = importlib.util.spec_from_file_location("st_busy", TNC_PATH.parent / "station_v0_03.py")
    st = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(st)
    events = []
    rx = st.RxTurn.__new__(st.RxTurn)
    rx.host = types.SimpleNamespace(on_event=lambda k, p: events.append(k))
    rx._busy_said = False
    rx.busy = types.SimpleNamespace(busy=False)
    for verdict in (False, True, True, False):
        rx.busy.busy = verdict
        rx._report_busy()
    assert events == ["busy_on", "busy_off"]
    rx.host = None
    rx.busy.busy = True
    rx._report_busy()                     # no host: nothing to say, nothing raised
    assert events == ["busy_on", "busy_off"]


def test_a_held_connect_survives_the_radio_engines_second_closed(mod, monkeypatch):
    """Bench 2026-12-01 r4 (`RF-bench`, O-redial re-fly): Pat's second dial, held while the first session drained, got
    OK and then DISCONNECTED 11 s later. The station reports ``closed`` at its session's end
    (`station_v0_03.live`), which dials the held call; the engine's own ``closed`` after `run_held` returned then
    found the call ``_connecting`` and reported it failed. A session's end is reported once."""
    import types
    eng = mod.RadioEngine([])
    t = mod.TNC(eng, cmd_port=0)
    said = []
    t._say = said.append

    def args(role, mycall, target=""):
        eng.host = mod._StreamHost(eng.tnc)
        return types.SimpleNamespace(stream_host=eng.host)

    def run_held(st, a, cleanups, n=0):
        a.stream_host.on_event("closed", "N1CALL")      # the station's own report of its session's end
        return object(), 0
    monkeypatch.setattr(eng, "_args", args)
    monkeypatch.setattr(eng.station, "run_held", run_held)
    monkeypatch.setattr(eng.station, "_drop", lambda c: None)
    t.mycall, t._draining = "JA1CALL", True                  # the first session released Pat and still drains
    assert t.handle("CONNECT JA1CALL N1CALL") == "" and said == ["OK"]
    eng._jobs.put(("initiator", "JA1CALL", "N1CALL"))        # the draining session, as the engine runs it
    eng._jobs.put(("stop", "", ""))
    eng.run_forever()
    assert "DISCONNECTED" not in said, f"the held call was reported failed: {said}"
    assert t._connecting and t.target == "N1CALL"
    assert eng._jobs.get_nowait() == ("initiator", "JA1CALL", "N1CALL")   # the held call was dialled
    t.close()


def test_the_radio_engine_reports_a_session_end_the_station_did_not(mod, monkeypatch):
    """A session that dies before the station's report (a fault, a refused preflight) still ends the call."""
    import types
    eng = mod.RadioEngine([])
    t = mod.TNC(eng, cmd_port=0)
    said = []
    t._say = said.append

    def args(role, mycall, target=""):
        eng.host = mod._StreamHost(eng.tnc)
        return types.SimpleNamespace(stream_host=eng.host)
    monkeypatch.setattr(eng, "_args", args)
    monkeypatch.setattr(eng.station, "run_held", lambda st, a, c, n=0: (_ for _ in ()).throw(SystemExit(2)))
    monkeypatch.setattr(eng.station, "_drop", lambda c: None)
    monkeypatch.setattr("time.sleep", lambda s: None)
    t.mycall = "JA1CALL"
    assert t.handle("CONNECT JA1CALL N1CALL") == "" and said == ["OK"]
    eng._jobs.get_nowait()
    eng._jobs.put(("initiator", "JA1CALL", "N1CALL"))
    eng._jobs.put(("stop", "", ""))
    eng.run_forever()
    assert said == ["OK", "DISCONNECTED"]
    t.close()


def test_the_radio_engine_serves_its_station_log_on_the_api(mod, tmp_path):
    """§2.10a: `--radio`'s engine starts the station API and registers its sink on the engine's own station module, so a
    session's records reach a watching client; the hello carries the engine's state. UI review A1: the API replays the
    station's ``--log``, each event carries its offset there, and the engine's own two-argument sink (`_note`, which
    the inbox filing reads) still sees every record beside it (the console e2e caught it blind: a third argument)."""
    import json
    import socket
    import types
    log = tmp_path / "s.jsonl"
    eng = mod.RadioEngine(["--log", str(log)])
    eng.tnc = types.SimpleNamespace(mycall="JA1ZZZ", connected=False, target=None)
    api = eng.start_api(0)
    try:
        s = socket.create_connection(("127.0.0.1", api.port), timeout=5)
        f = s.makefile("rb")
        hello = json.loads(f.readline())
        assert hello["type"] == "hello" and hello["state"]["callsign"] == "JA1ZZZ" and hello["state"]["listening"] is False
        s.sendall(b'{"cmd":"watch","id":1}\n')
        assert json.loads(f.readline())["ok"] is True
        assert api.log_path == str(log)
        slog = eng.station.SessionLog(str(log), {"callsign": "JA1ZZZ"})
        slog("start", role="initiator")
        ev = json.loads(f.readline())
        assert ev["type"] == "event" and ev["rec"]["event"] == "start" and ev["rec"]["role"] == "initiator"
        assert ev["off"] == log.stat().st_size
        slog("peer", peer_callsign="JA2CALL")
        assert json.loads(f.readline())["rec"]["event"] == "peer"
        assert eng._seen["peer"]["peer_callsign"] == "JA2CALL", "the engine's own sink no longer sees records"
    finally:
        eng.station.LOG_SINKS.clear()
        eng.station.LOG_OFFSET_SINKS.clear()
        api.close()


def test_the_api_call_queues_a_dial_and_hands_its_message_to_the_session(mod):
    """§2.10a step 2a: `call` queues the dial; when the initiator session's host is built, it holds the message and a
    close request (sent once everything is acknowledged); `stop` cancels a dial not yet started."""
    import types
    eng = mod.RadioEngine([])
    eng.tnc = types.SimpleNamespace(mycall=None, connected=False, target=None, _connecting=False)
    ok, r = eng.api_command({"cmd": "call", "target": "ja2yyy", "text": "hello", "mycall": "JA1ZZZ"})
    assert ok and r["target"] == "JA2YYY" and r["bytes"] == 5
    assert eng.dial_pending()
    args = eng._args("initiator", "JA1ZZZ", "JA2YYY")
    assert args.stream_host.pull() == b"hello" and args.stream_host.close_requested()
    ok, r = eng.api_command({"cmd": "call", "target": "JA2YYY", "text": "x", "mycall": "JA1ZZZ"})
    assert not ok and "in progress" in r["error"]      # the first dial is still queued (no engine loop here)
    ok, _ = eng.api_command({"cmd": "stop"})
    assert ok and not eng.dial_pending()


def test_the_api_refuses_a_call_without_a_target_or_payload_and_reports_status(mod):
    import types
    eng = mod.RadioEngine([])
    eng.tnc = types.SimpleNamespace(mycall="JA1ZZZ", connected=False, target=None, _connecting=False)
    assert eng.api_command({"cmd": "call", "text": "x"})[0] is False
    assert eng.api_command({"cmd": "call", "target": "JA2YYY"})[0] is False
    ok, r = eng.api_command({"cmd": "status"})
    assert ok and r["state"]["callsign"] == "JA1ZZZ"


def test_listen_off_ends_an_idle_listen_like_a_dial(mod):
    """VARA's LISTEN OFF (and the API's `stop`) end an idle responder session, through the same idle abort as D1c."""
    import types
    eng = mod.RadioEngine([])
    eng.tnc = types.SimpleNamespace(mycall="JA1ZZZ", connected=False, engine=eng)
    eng.listening = True
    h = mod._StreamHost(eng.tnc)
    assert h.listen_should_end() is False
    eng.listening = False
    assert h.listen_should_end() is True


def test_check_and_ptt_test_run_between_sessions_and_answer_as_events(mod, monkeypatch):
    """§2.10a step 2b: `check` and `ptt_test` queue as jobs for the main thread (the rig's, between sessions) and their
    results arrive as `check_result` / `ptt_test_result` events carrying the command's id; no bring-up, no keying."""
    import types
    eng, seen, drops = _radio_engine(mod, monkeypatch, [])
    published = []
    eng.api = types.SimpleNamespace(publish=published.append)
    calls = []
    st = types.SimpleNamespace(check=lambda: calls.append("check") or {"ok": True, "dial_hz": 28580000},
                               ptt_test=lambda s: calls.append(("ptt", s)) or {"ok": True, "verdict": "confirmed"})
    monkeypatch.setattr(eng, "_bring_up_at_start", lambda cleanups: st)
    ok, r = eng.api_command({"cmd": "check", "id": 11})
    assert ok and r["queued"]
    eng.api_command({"cmd": "ptt_test", "id": 12, "seconds": 0.5})
    eng._jobs.put(("stop", "", ""))
    eng.run_forever()
    assert calls == ["check", ("ptt", 0.5)] and seen == []
    assert [(p["event"], p["cid"], p["ok"]) for p in published] == [("check_result", 11, True),
                                                                      ("ptt_test_result", 12, True)]


def test_calibrate_runs_between_sessions_and_a_refusal_drops_the_bring_up(mod, monkeypatch):
    """The API's `calibrate` (owner 2026-12-06, the incumbents' Tune) queues like `check`; its result arrives as a
    `calibrate_result` event, and a refused ramp (`dropped`) releases the bring-up so the next session makes a new one."""
    import types
    eng, seen, drops = _radio_engine(mod, monkeypatch, ["ok"])
    published = []
    eng.api = types.SimpleNamespace(publish=published.append)
    st = types.SimpleNamespace(calibrate=lambda: {"ok": False, "error": "no safe drive", "dropped": True})
    monkeypatch.setattr(eng, "_bring_up_at_start", lambda cleanups: st)
    assert eng.api_command({"cmd": "calibrate", "id": 7}) == (True, {"queued": True})
    eng._jobs.put(("initiator", "JA1ZZZ", "JA2YYY"))
    eng._jobs.put(("stop", "", ""))
    eng.run_forever()
    assert [(p["event"], p["cid"], p["ok"]) for p in published] == [("calibrate_result", 7, False)]
    assert seen == [None], "the session after a refused calibration ran on the released bring-up"
    assert drops and drops[0] == 0


def test_a_session_received_without_a_host_is_filed_in_the_inbox(mod, monkeypatch, tmp_path):
    """--inbox (the operator UI's mail): with no VARA host on the data port the daemon files what a session received,
    verified when its stream check passed; with Pat connected it files nothing (Pat holds the mail)."""
    import json
    import types
    eng = mod.RadioEngine([])
    eng.inbox_dir = str(tmp_path)
    published = []
    eng.api = types.SimpleNamespace(publish=published.append)
    eng.tnc = types.SimpleNamespace(mycall="N1CALL", _data_conn=None, deliver=lambda d: None, engine=eng)
    eng.host = mod._StreamHost(eng.tnc)
    eng.host.push(b"Fraaaact")
    eng.host.push(b"aaaar!!!")
    eng._note({"event": "peer", "peer_callsign": "JA1CALL"}, 0.0)
    eng._note({"event": "session", "stream_crc": True, "integrity_failed": False}, 0.0)
    side = eng._file_received("responder")
    assert side is not None and side["delivered"] is True
    files = sorted(p.name for p in tmp_path.iterdir())
    assert len(files) == 2 and files[0].endswith(".bin")
    assert (tmp_path / files[0]).read_bytes() == b"Fraaaactaaaar!!!"
    meta = json.loads((tmp_path / files[1]).read_text())
    assert meta["peer_callsign"] == "JA1CALL"
    assert published[-1]["event"] == "inbox" and published[-1]["bytes"] == 16
    # Pat on the data port: nothing filed
    eng.tnc._data_conn = object()
    eng.host = mod._StreamHost(eng.tnc)
    eng.host.push(b"mail for pat")
    eng._note({"event": "session", "stream_crc": True}, 0.0)
    assert eng._file_received("responder") is None and len(list(tmp_path.iterdir())) == 2


def test_tune_queues_between_sessions_is_refused_in_a_contact_and_answers_as_an_event(mod, monkeypatch):
    """The API's `tune` (owner 2026-12-06): one CAT "set to", queued for the main thread like `check` and answered as a
    `tune_result` event; refused (nothing queued) while a session is in progress, never a CAT command in a contact."""
    import types
    eng, seen, drops = _radio_engine(mod, monkeypatch, [])
    published = []
    eng.api = types.SimpleNamespace(publish=published.append)
    calls = []
    st = types.SimpleNamespace(tune=lambda hz: calls.append(hz) or {"ok": True, "dial_hz": hz})
    monkeypatch.setattr(eng, "_bring_up_at_start", lambda cleanups: st)
    eng.tnc = types.SimpleNamespace(mycall="JA1ZZZ", connected=True, target="JA2YYY", _connecting=False)
    assert eng.api_command({"cmd": "tune", "id": 3, "hz": 28580000})[0] is False
    eng.tnc.connected = False
    assert eng.api_command({"cmd": "tune", "id": 4})[0] is False
    assert eng.api_command({"cmd": "tune", "id": 5, "hz": 28580000}) == (True, {"queued": True})
    eng._jobs.put(("stop", "", ""))
    eng.run_forever()
    assert calls == [28580000.0] and seen == []
    assert [(p["event"], p["cid"], p["ok"]) for p in published] == [("tune_result", 5, True)]


def test_a_queued_rig_job_ends_an_idle_listen(mod):
    """Bench 2026-12-06: on an always-on station a `check`, `ptt_test`, `calibrate` or `tune` queued during the idle
    listen waited for a call to end it (the UI timed out); a queued rig job ends the idle listen as a dial does."""
    import types
    eng = mod.RadioEngine([])
    eng.tnc = types.SimpleNamespace(mycall="JA1ZZZ", connected=False, engine=eng)
    eng.listening = True
    h = mod._StreamHost(eng.tnc)
    assert h.listen_should_end() is False
    for job in mod.RadioEngine.RIG_JOBS:
        eng._jobs.put((job, 1, 0.5))
        assert h.listen_should_end() is True, job
        eng._jobs.get()
    assert h.listen_should_end() is False


def test_the_daemon_refuses_an_inbox_it_cannot_write_before_anything_opens(mod, tmp_path, capsys):
    """2026-12-11 (found by the console's end-to-end test, UI review A8): the daemon took --inbox as given; a message
    received into a folder that did not exist yet raised at filing, was swallowed, and was lost in silence. It now
    prepares the inbox as the plain station does (`radio.inbox.prepare_inbox`): made if missing, refused if it
    cannot be written, before any radio opens."""
    blocker = tmp_path / "a_file"
    blocker.write_text("not a folder")
    rc = mod.main(["--radio", "--port", "0", "--inbox", str(blocker / "inbox"), "--", "--callsign", "JA1CALL"])
    assert rc == 2
    assert "*** REFUSED: --inbox" in capsys.readouterr().err


def test_the_daemon_refuses_a_bad_config_file_by_name_before_anything_opens(mod, tmp_path, capsys, monkeypatch):
    """Owner 2026-12-11: a config file the station refuses refuses the daemon at start, by name, on the ``*** REFUSED``
    / exit 2 convention. Before, the start-up bring-up swallowed the station's ConfigError and the daemon listened on
    with the console's Station line green until its first session refused."""
    monkeypatch.setenv("FRACTOR_CONFIG", str(tmp_path / "nothere.toml"))

    def started(*a, **k):
        raise AssertionError("the daemon went on to start its radio engine")
    monkeypatch.setattr(mod, "RadioEngine", started)
    rc = mod.main(["--radio", "--port", "0", "--", "--callsign", "JA1CALL"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "*** REFUSED: the config file " in err and "nothere.toml: cannot be read" in err, err


def test_a_console_started_station_answers_only_while_a_console_is_attached(mod, capsys):
    """Option C (owner 2026-12-11, `prd_station_detach_2026-12-11.md`): with ``--console``, answering asked for is held
    until a console attaches; the last one leaving ends the idle listen (`listen_should_end`) and drops the rig jobs it
    queued, a dial already queued (the contact) stays; a console attaching again resumes answering as asked."""
    import types
    eng = mod.RadioEngine([])
    eng.tnc = types.SimpleNamespace(mycall="JA1ZZZ", connected=False, engine=eng)
    eng.console_mode = True
    eng.listen(True)
    assert eng.listening is False and eng._jobs.empty()       # asked for, no console yet
    eng.on_consoles(1)
    assert eng.listening is True and eng._jobs.get_nowait() == ("responder", "JA1ZZZ", "")
    eng._jobs.put(("initiator", "JA1ZZZ", "JA1CALL"))
    eng._jobs.put(("ptt_test", 3, 0.5))
    eng.on_consoles(0)
    assert eng.listening is False
    assert list(eng._jobs.queue) == [("initiator", "JA1ZZZ", "JA1CALL")]
    h = mod._StreamHost(eng.tnc)
    assert h.listen_should_end() is True
    eng.listen(True)                                          # a host's LISTEN ON while detached: still not answering
    assert eng.listening is False
    eng.on_consoles(1)
    assert eng.listening is True
    assert "answering paused" in capsys.readouterr().out
    plain = mod.RadioEngine([])                               # without --console nothing changes
    plain.tnc = types.SimpleNamespace(mycall="JA1ZZZ", connected=False, engine=plain)
    plain.listen(True)
    plain.on_consoles(0)
    assert plain.listening is True


def test_a_host_that_leaves_no_longer_holds_the_mail(mod, tnc):
    """2026-12-11: the data socket of a host that disconnected was kept, so the daemon went on treating the mail as the
    host's: received bytes were sent to the dead socket and never filed in the inbox. A host that leaves is
    forgotten; one that comes back is the host again."""
    c = Client(tnc)
    assert tnc._data_conn is not None
    c.data.close()
    c.cmd.close()
    t_end = time.monotonic() + 5.0
    while tnc._data_conn is not None and time.monotonic() < t_end:
        time.sleep(0.02)
    assert tnc._data_conn is None, "a departed host still holds the mail"
    c2 = Client(tnc)
    assert tnc._data_conn is not None
    c2.data.close()
    c2.cmd.close()
