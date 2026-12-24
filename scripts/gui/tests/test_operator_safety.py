"""The operator console's safety properties — PRD §4.7 and falsifiers F3, F6.

* the PTT test's verdicts ARE the station's (the probe runs the station's functions);
* the setup PTT test never keys outside the interlock;
* no module in the GUI keys a rig any other way (structural);
* one station at a time: an orphaned rigctld on the port, or a second UI, refuses Start;
* the always-on station's mail is filed (inbox / sent), and a message in flight when it exits too.

No rig, sound card or serial port is touched: every keying function is a fake.
"""
from __future__ import annotations

import ast
import json
import sys
import threading
import time
from pathlib import Path

import pytest

GUI = Path(__file__).resolve().parents[1]
REPO = GUI.parents[1]
sys.path.insert(0, str(GUI))
sys.path.insert(0, str(REPO))

import datadir  # noqa: E402
import readiness  # noqa: E402
import readiness_probe  # noqa: E402
import session_ctl  # noqa: E402
from config_store import StationConfig  # noqa: E402


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path / "data"))


def _cfg(**kw):
    base = dict(callsign="JA1XYZ", antenna="15m", rig_model="3073", rig_port="/dev/cu.x",
                ptt_method="rig", set_mode="PKTUSB")
    base.update(kw)
    return StationConfig(**base)


# --------------------------------------------------------------------------- the probe (F3)
def test_probe_verdicts_agree_with_the_station_functions():
    """The probe must reach the SAME refusals the station reaches at bring-up."""
    ok = readiness_probe.verdicts(21_090_000, "PKTUSB", "JA1XYZ", "15m")
    assert all(v["ok"] for v in ok.values()), ok
    # the 2026-09-27 incident: a 15 m whip keyed on 10 m
    wrong_band = readiness_probe.verdicts(28_130_000, "PKTUSB", "JA1XYZ", "15m")
    assert not wrong_band["antenna"]["ok"]
    # the 2026-09-21 incident: 14.300 (Maritime Mobile net) — band plan refuses
    mm = readiness_probe.verdicts(14_300_000, "PKTUSB", "JA1XYZ", "dummy")
    assert not mm["band_plan"]["ok"]
    assert not readiness_probe.verdicts(21_090_000, "USB", "JA1XYZ", "15m")["data_mode"]["ok"]
    assert readiness_probe.verdicts(21_090_000, "USB", "JA1XYZ", "15m",
                                    set_mode="PKTUSB")["data_mode"]["ok"]
    assert not readiness_probe.verdicts(21_090_000, "PKTUSB", "N0CALL", "15m")["callsign"]["ok"]
    assert not readiness_probe.verdicts(21_090_000, "PKTUSB", "JA1XYZ", "")["antenna"]["ok"]
    nodial = readiness_probe.verdicts(None, "PKTUSB", "JA1XYZ", "15m")
    assert not nodial["band_plan"]["ok"] and not nodial["antenna"]["ok"]


def test_probe_judges_the_band_plan_under_the_configured_jurisdiction():
    """F3: the panel and the station agree under every jurisdiction, and the sweep holds a dial on
    which the plans disagree (else the agreement would not show the jurisdiction reached the probe)."""
    station = readiness_probe._station_module()
    plans = [(None, None), ("JA", None), ("US", "general"), ("US", "extra"), ("CA", "basic"),
             ("AU", "standard"), ("DE", "a"), ("XX", None)]
    dials = [f * 1e3 for f in range(1_800, 30_000, 7)]
    disagree = False
    for d in dials[::25]:
        seen = set()
        for j, c in plans:
            want = station._band_plan_problem(d, j, c) is None
            got = readiness_probe.verdicts(d, "PKTUSB", "JA1XYZ", "dummy", jurisdiction=j,
                                           licence_class=c)["band_plan"]["ok"]
            assert got == want, (d, j, c)
            seen.add(want)
        disagree |= len(seen) > 1
    assert disagree, "no dial in the sweep separates the plans"
    assert not readiness_probe.verdicts(21_090_000, "PKTUSB", "JA1XYZ", "15m",
                                        jurisdiction="XX")["band_plan"]["ok"], "unknown code refuses"


def test_readiness_passes_the_jurisdiction_to_the_probe(monkeypatch):
    seen = {}

    class R:
        returncode, stdout, stderr = 0, "{}", ""

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return R()
    monkeypatch.setattr(readiness.subprocess, "run", fake_run)
    readiness.station_verdicts(_cfg(jurisdiction="US", licence_class="general"), 14_100_000, "PKTUSB")
    argv = seen["argv"]
    assert argv[argv.index("--jurisdiction") + 1] == "US"
    assert argv[argv.index("--licence-class") + 1] == "general"


def test_probe_uses_the_stations_band_plan_function_not_a_copy():
    src = (GUI / "readiness_probe.py").read_text()
    assert "station._band_plan_problem(" in src
    assert "check_transmit(" not in src, "the probe must not call check_transmit itself"


def test_station_verdicts_runs_the_probe_as_a_subprocess():
    v = readiness.station_verdicts(_cfg(), 21_090_000.0, "PKTUSB")
    assert v["band_plan"]["ok"] and v["antenna"]["ok"]


# --------------------------------------------------------------------------- PTT guard
class _Keyer:
    def __init__(self):
        self.keyed = []

    def cat(self, *a):
        self.keyed.append(("cat", a))

    def serial(self, *a):
        self.keyed.append(("serial", a))


def _guard(cfg, dial, verdicts, k):
    return readiness.guarded_ptt_test(
        cfg, read_dial_fn=lambda c: dial,
        verdicts_fn=lambda c, f, m: verdicts,
        pulse_cat=lambda *a: k.cat(*a), pulse_serial=lambda *a: k.serial(*a))


def test_ptt_guard_refuses_without_a_read_back_dial():
    k = _Keyer()
    ok, msg = _guard(_cfg(), {"ok": False, "detail": "timeout"}, {}, k)
    assert not ok and not k.keyed and "read the dial" in msg


def test_ptt_guard_refuses_when_the_interlock_refuses():
    k = _Keyer()
    v = {"antenna": {"ok": False, "text": "declared 15m"}, "band_plan": {"ok": True}}
    ok, msg = _guard(_cfg(), {"ok": True, "freq_hz": 28_130_000}, v, k)
    assert not ok and not k.keyed and "15m" in msg


def test_ptt_guard_keys_when_the_interlock_passes():
    k = _Keyer()
    v = {"antenna": {"ok": True}, "band_plan": {"ok": True}}
    ok, _ = _guard(_cfg(), {"ok": True, "freq_hz": 21_090_000, "mode": "PKTUSB"}, v, k)
    # pulse_cat returns None (success) from the fake
    assert ok and k.keyed and k.keyed[0][0] == "cat"


def test_raw_serial_ptt_test_only_into_a_declared_dummy():
    k = _Keyer()
    ok, msg = _guard(_cfg(ptt_method="serial-rts", antenna="15m"), {}, {}, k)
    assert not ok and not k.keyed and "dummy" in msg
    ok, _ = _guard(_cfg(ptt_method="serial-rts", antenna="dummy"), {}, {}, k)
    assert ok and k.keyed[0][0] == "serial"


def test_no_gui_module_keys_a_rig_outside_the_guard():
    """PRD §4.7.2, the test_antenna_interlock pattern for the GUI: the PTT pulse primitives
    may be *referenced* only by readiness.py (which guards them) and defined in discovery.py.
    rigctl 'T 1' and raw RTS/DTR assertions likewise live only in discovery.py."""
    allowed_ref = {"readiness.py", "discovery.py"}
    for py in GUI.glob("*.py"):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | \
                {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        for prim in ("ptt_pulse_cat", "ptt_pulse_serial"):
            if prim in names:
                assert py.name in allowed_ref, f"{py.name} references {prim} directly"
        if py.name != "discovery.py":
            src = py.read_text(encoding="utf-8")
            assert '"T", "1"' not in src and "'T', '1'" not in src, py.name
            assert ".rts = True" not in src and ".dtr = True" not in src, py.name


# --------------------------------------------------------------------------- controller
class FakeProc:
    """Stands in for StationProcess: records argv/env, lets the test drive the callbacks."""
    last = None

    def __init__(self, argv, cwd, log_path, on_line, on_event, on_exit, env=None):
        self.argv, self.env, self.log_path = argv, env, log_path
        self.on_line, self.on_event, self.on_exit = on_line, on_event, on_exit
        self._running = False
        FakeProc.last = self

    def start(self):
        self._running = True

    @property
    def running(self):
        return self._running

    def finish(self, rc=0):
        self._running = False
        self.on_exit(rc)

    def stop(self):
        self.finish(130)


def _ctl(ps=""):
    return session_ctl.SessionController(process_factory=FakeProc, ps_reader=lambda: ps)


def _daemon(ps="", cfg=None):
    """The always-on station under a fake process; its API calls answer ok and are recorded."""
    c = _ctl(ps)
    c.cmds = []
    c.command_fn = lambda cmd, **f: c.cmds.append((cmd, f)) or {"ok": True}
    c.start_daemon(cfg or _cfg())
    return c, FakeProc.last


def test_start_refuses_when_a_rigctld_holds_the_port():
    ps = "4242 /opt/homebrew/bin/rigctld -m 3073 -r /dev/cu.x -t 4532\n"
    with pytest.raises(session_ctl.StartRefused, match="rigctld"):
        _ctl(ps).start_daemon(_cfg())


def test_start_refuses_an_incomplete_config_before_building_anything():
    with pytest.raises(session_ctl.StartRefused, match="antenna"):
        _ctl().start_daemon(_cfg(antenna=""))


def test_second_controller_cannot_start_while_the_first_holds_the_lock():
    a, b = _ctl(), _ctl()
    a.start_daemon(_cfg())
    with pytest.raises(session_ctl.StartRefused, match="a station is already running on this machine"):
        b.start_daemon(_cfg())
    FakeProc.last.finish(0)


def test_child_env_carries_the_confirmed_config():
    _, p = _daemon(cfg=_cfg(antenna="dummy"))
    assert p.env["FRACTOR_ANTENNA_BAND"] == "dummy"
    p.finish(0)


def _station_writes(p, data: bytes | None, peer="AB1CD", reason="incomplete"):
    """What the station's `_record_inbox` does before it logs `session`: a sidecar in `--inbox`."""
    from radio.inbox import write_delivery
    inbox_dir = p.argv[p.argv.index("--inbox") + 1]
    log = p.argv[p.argv.index("--log") + 1]
    write_delivery(inbox_dir, data=data or b"", delivered=data is not None, reason=reason,
                   peer_callsign=peer, session_id=None, extra={"log": log})


def test_the_station_files_the_mail_it_received():
    c, p = _daemon()
    assert p.argv[p.argv.index("--inbox") + 1] == str(datadir.root() / "inbox")
    p.on_event({"event": "start", "role": "responder"})
    p.on_event({"event": "peer", "peer_callsign": "AB1CD"})
    _station_writes(p, b"hello")
    p.on_event({"event": "session", "done": True, "delivered_bytes": 5, "stream_crc": True})
    p.finish(0)
    assert len(c.filed) == 1 and c.filed[0].path.read_bytes() == b"hello"
    assert c.filed[0].meta["peer_callsign"] == "AB1CD"
    assert any(kind == "positive" and "Message from AB1CD, 5 B" in t for kind, t in c.notices)


def test_an_undelivered_session_is_filed_as_a_warning_not_a_message():
    c, p = _daemon()
    _station_writes(p, None, reason="integrity_failed")
    p.on_event({"event": "session", "done": True, "delivered_bytes": 0, "integrity_failed": True})
    p.finish(0)
    assert len(c.filed) == 1 and not c.filed[0].delivered
    assert any(kind == "warning" and "nothing delivered" in t for kind, t in c.notices)


def test_a_late_sidecar_is_filed_at_exit_and_never_twice():
    c, p = _daemon()
    _station_writes(p, b"one")
    p.on_event({"event": "session", "done": True, "delivered_bytes": 3, "stream_crc": True})
    _station_writes(p, b"two", peer="EF2GH")        # a second contact; its session record never came
    p.finish(0)
    assert sorted(m.path.read_bytes() for m in c.filed) == [b"one", b"two"]


def test_mail_already_in_the_inbox_at_start_is_not_filed_again():
    from radio.inbox import write_delivery
    (datadir.root() / "inbox").mkdir(parents=True, exist_ok=True)
    write_delivery(datadir.root() / "inbox", data=b"old", delivered=True, peer_callsign="ZZ9ZZ",
                   extra={"log": "/elsewhere.jsonl"})
    c, p = _daemon()
    p.on_event({"event": "session", "done": True, "delivered_bytes": 0})
    p.finish(0)
    assert c.filed == []


def test_a_sent_message_is_filed_with_its_outcome():
    c, p = _daemon()
    assert c.send("ab1cd", b"report")["ok"]
    p.on_event({"event": "start", "role": "initiator"})
    p.on_event({"event": "peer", "peer_callsign": "AB1CD"})
    p.on_event({"event": "session", "done": True, "delivery_complete": True,
                "stream_crc": True, "keydowns": 4})
    p.finish(0)
    sent = list((datadir.root() / "sent").glob("*.json"))
    assert len(sent) == 1
    meta = json.loads(sent[0].read_text())
    assert meta["outcome"] == "delivered" and meta["peer"] == "AB1CD"


def test_a_sent_message_is_finished_only_by_a_session_that_ended_after_it_was_sent():
    """UI review A1: with the API's offsets, a ``session`` record that ended before Send (a replay on reattach, or one
    still in flight when Send was pressed) does not file the new message with that earlier contact's outcome."""
    c, p = _daemon()
    c.log_path.parent.mkdir(parents=True, exist_ok=True)
    c.log_path.write_bytes(b"x" * 100 + b"\n")              # the log as it stood when Send was pressed: 101 B
    assert c.send("AB1CD", b"report")["ok"]
    p.on_event({"event": "start", "role": "initiator"}, 60)
    p.on_event({"event": "session", "done": True, "delivery_complete": False, "keydowns": 2}, 101)
    meta = json.loads(next((datadir.root() / "sent").glob("*.json")).read_text())
    assert meta["outcome"] == "in progress" and c._sent is not None
    p.on_event({"event": "start", "role": "initiator"}, 140)
    p.on_event({"event": "peer", "peer_callsign": "AB1CD"}, 180)
    p.on_event({"event": "session", "done": True, "delivery_complete": True, "stream_crc": True, "keydowns": 4}, 250)
    p.finish(0)
    meta = json.loads(next((datadir.root() / "sent").glob("*.json")).read_text())
    assert meta["outcome"] == "delivered" and meta["peer"] == "AB1CD"


def test_a_message_in_flight_when_the_station_exits_is_still_filed():
    """Defect found deleting the per-contact launch (2026-12-10): the daemon path filed a sent message only on its
    `session` record, so a station that exited mid-call left it pending for ever."""
    c, p = _daemon()
    assert c.send("AB1CD", b"report")["ok"]
    p.on_event({"event": "start", "role": "initiator"})
    p.finish(2)
    meta = json.loads(next((datadir.root() / "sent").glob("*.json")).read_text())
    assert meta["outcome"] == "not completed"


def test_a_record_left_open_by_a_console_that_died_is_closed_at_the_next_start():
    """UI review A6 (`stack-sim` 2026-12-11): a console killed mid-contact takes its station with it (PTT released,
    verified) and the message is not delivered, but nothing was left to close its Sent record: it read "in progress"
    for ever. The next console start files it "not completed"; a record already finished is left alone."""
    import inbox
    sent_dir = datadir.root() / "sent"
    open_rec = inbox.begin_sent(sent_dir, b"cut off", session_id=None, peer="AB1CD")
    done_rec = inbox.finish_sent(inbox.begin_sent(sent_dir, b"made it", session_id=None, peer="AB1CD"),
                                 outcome="delivered", session_rec=None)
    c, p = _daemon()
    assert json.loads(open_rec.sidecar.read_text())["outcome"] == "not completed"
    assert json.loads(done_rec.sidecar.read_text())["outcome"] == "delivered"
    assert any(m.sidecar == open_rec.sidecar for m in c.filed)
    p.finish(0)


def test_operator_stop_reads_stopped_not_failed():
    c, _ = _daemon()
    c.stop()
    assert c.view.phase == "stopped"


def test_the_sent_payload_is_the_bytes_the_station_is_handed():
    """The bytes filed as sent are the ones the call carries, binary included."""
    import base64
    c, p = _daemon()
    assert c.send("JA1ZZZ", b"\x00\xffbin")["ok"]
    call = [f for cmd, f in c.cmds if cmd == "call"]
    assert call[0]["target"] == "JA1ZZZ" and base64.b64decode(call[0]["b64"]) == b"\x00\xffbin"
    sent = list((datadir.root() / "sent").glob("*.bin"))
    assert len(sent) == 1 and sent[0].read_bytes() == b"\x00\xffbin"
    p.finish(1)


def test_a_refused_payload_leaves_no_half_record():
    import station_cmd
    c, p = _daemon()
    with pytest.raises(station_cmd.PayloadError):
        c.send("AB1CD", b"")
    assert list((datadir.root() / "sent").glob("*.json")) == []
    assert c.send("AB1CD", b"ok")["ok"], "a later message still goes"
    p.finish(0)


# --------------------------------------------------------------------------- frequency set (owner 2026-12-06)
def _set(cfg, hz, readback):
    sent = []
    r = readiness.set_dial(cfg, hz, read_dial_fn=lambda c: {"ok": True, "freq_hz": readback, "mode": "PKTUSB"},
                           set_fn=lambda *a: sent.append(a) or None)
    return r, sent


def test_set_dial_refuses_before_any_cat_where_the_band_plan_or_the_antenna_refuses():
    """Falsifier F1, the off-station path: nothing reaches the rig for a dial the station could not key on."""
    for cfg, hz in ((_cfg(antenna="15m"), 28_580_000),                     # the antenna is for 15 m
                    (_cfg(antenna="dummy", jurisdiction="US", licence_class="extra"), 14_250_000),  # US phone
                    (_cfg(antenna="20m"), 14_300_000)):                   # the Maritime Mobile net
        r, sent = _set(cfg, hz, hz)
        assert not r["ok"] and r["error"].startswith("not tuned") and sent == [], (cfg.antenna, hz, r)


def test_set_dial_sets_once_and_requires_the_read_back():
    cfg = _cfg(antenna="15m", jurisdiction="JA")
    r, sent = _set(cfg, 21_180_000, 21_180_000)
    assert r["ok"] and r["dial_hz"] == 21_180_000 and len(sent) == 1 and sent[0][2] == 21_180_000
    r, sent = _set(cfg, 21_180_000, 21_090_000)
    assert not r["ok"] and "reads back" in r["error"]


# --------------------------------------------------------------------------- sleep (UI review U12)
class _Clocks:
    def __init__(self):
        self.w, self.m = 1_000_000.0, 50.0

    def run(self, s):            # awake: both clocks advance
        self.w += s
        self.m += s

    def sleep(self, s):          # asleep: the monotonic clock stops (macOS, Linux)
        self.w += s


def test_a_sleep_is_the_gap_between_the_wall_and_the_monotonic_clock():
    c = _Clocks()
    w = session_ctl.SleepWatch(wall=lambda: c.w, mono=lambda: c.m)
    c.run(3600)
    assert w.check() is None, "an hour awake is no sleep"
    c.sleep(10)
    assert w.check() is None, "a small wall-clock step stays under the threshold"
    c.run(5)
    c.sleep(720)
    c.run(30)
    assert w.check() == pytest.approx(720) and w.last == (c.w, pytest.approx(720))
    assert w.check() is None, "a sleep is reported once"


def test_a_sleep_under_a_running_station_is_said_and_shown():
    c = _Clocks()
    ctl = _ctl()
    ctl.sleep_watch = session_ctl.SleepWatch(wall=lambda: c.w, mono=lambda: c.m)
    c.sleep(900)
    ctl.check_sleep()
    assert not ctl.notices, "no station running, nothing missed"
    ctl.start_daemon(_cfg())
    c.sleep(1200)
    ctl.check_sleep()
    kind, text = ctl.notices.popleft()
    assert kind == "warning" and "slept for 20 min" in text and "answered no calls" in text
    assert ctl.sleep_note(now=c.w + 60).startswith("the computer slept 20 min, woke ")
    assert ctl.sleep_note(now=c.w + session_ctl.SLEEP_NOTE_S + 1) == ""
    FakeProc.last.finish(0)
