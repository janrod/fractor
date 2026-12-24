"""M3, Pat mode (`prd_alpha_operator_ui_and_installer.md` §4.4, F8): the UI runs the TNC for Pat.

The TNC (`fractor_tnc.py --radio`) runs the station's own session engine, so the UI's job is the
command line, supervision and the per-session view. The last test runs the real TNC on its simulated
engine under the UI's own process supervisor, talks to its command port the way Pat does, and stops it
with the PTT-safe SIGINT. No radio, no sound card.
"""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

import pytest

GUI = Path(__file__).resolve().parents[1]
REPO = GUI.parents[1]
sys.path.insert(0, str(GUI))
sys.path.insert(0, str(REPO))

import contact  # noqa: E402
import station_cmd  # noqa: E402
import station_options  # noqa: E402
from config_store import StationConfig  # noqa: E402
from procs import StationProcess  # noqa: E402


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path / "data"))


def _cfg(**kw):
    base = dict(callsign="JA1XYZ", antenna="dummy", rig_model="3073", rig_port="/dev/cu.x",
                ptt_method="rig", set_mode="PKTUSB")
    base.update(kw)
    return StationConfig(**base)


def _daemon(tmp_path, **kw):
    return station_cmd.daemon_argv(_cfg(tx_peak="0.07"), log_path=tmp_path / "t.jsonl", inbox_dir=tmp_path / "in",
                                   drive_table=tmp_path / "drive.json", **kw)


def test_daemon_argv_is_localhost_and_carries_only_operator_station_flags(tmp_path):
    """The always-on station (the TNC daemon) binds to localhost: a LAN address would let a host elsewhere key this
    transmitter. After ``--`` it carries only the operator's identity, wiring and changed options (PRD F7)."""
    argv = _daemon(tmp_path, answering=True, extra=["--max-burst", "8"])
    assert Path(argv[1]) == station_cmd.TNC and argv[2] == "--radio"
    own, station = argv[2:argv.index("--")], argv[argv.index("--") + 1:]
    assert own == ["--radio", "--port", str(station_cmd.TNC_PORT), "--host", "127.0.0.1",
                   "--api-port", str(station_cmd.STATION_API_PORT), "--inbox", str(tmp_path / "in"), "--listen"]
    flags = {a for a in station if a.startswith("--")}
    assert flags - {"--max-burst"} <= station_cmd.OPERATOR_FLAGS
    assert station[station.index("--callsign") + 1] == "JA1XYZ" and "--role" not in station
    assert "--listen" not in _daemon(tmp_path, answering=False), "Answer calls off: the daemon does not listen"
    with pytest.raises(ValueError):
        _daemon(tmp_path, answering=True, extra=["--callsign", "X1X"])


def test_daemon_station_flags_parse_on_the_station(tmp_path):
    """The TNC hands these to `station_v0_03.main` with `--role` added; the station's parser is the judge (F8's
    offline half)."""
    argv = _daemon(tmp_path, answering=True)
    ok, err = station_options.validate(argv[argv.index("--") + 1:])
    assert ok, err


def test_each_tnc_session_is_its_own_contact_with_its_own_role():
    r = contact.ContactReducer(role="tnc")
    r.on_event({"event": "start", "role": "responder"}, now=0)
    assert r.view.role == "responder" and r.view.phase == "listening"
    r.on_event({"event": "peer", "peer_callsign": "AB1CD", "role": "responder"}, now=1)
    r.on_event({"event": "session", "done": True, "delivered_bytes": 900, "stream_crc": True,
                "role": "responder"}, now=2)
    assert r.view.phase == "received"
    r.on_event({"event": "start", "role": "initiator"}, now=3)
    assert r.view.role == "initiator" and r.view.phase == "calling" and r.view.peer == ""
    assert [h.peer for h in r.history] == ["AB1CD"]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_the_real_tnc_runs_under_the_ui_supervisor_and_stops_on_sigint(tmp_path):
    port = _free_port()
    lines: list[str] = []
    ready = threading.Event()
    exited: list[int] = []

    def on_line(ln):
        lines.append(ln)
        if "command port" in ln:
            ready.set()
    argv = [sys.executable, str(station_cmd.TNC), "--sim", "--port", str(port), "--host", "127.0.0.1"]
    proc = StationProcess(argv, REPO, tmp_path / "none.jsonl", on_line=on_line,
                          on_event=lambda r: None, on_exit=exited.append)
    proc.start()
    try:
        assert ready.wait(60), lines[-5:]
        with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
            s.sendall(b"MYCALL JA1XYZ\r")
            buf = b""
            deadline = time.monotonic() + 10
            while b"\r" not in buf and time.monotonic() < deadline:
                buf += s.recv(256)
            assert buf.strip() == b"OK", buf
        res = proc.stop()
        assert res.outcome == "clean", (res, lines[-5:])
    finally:
        if proc.running:
            proc.stop()
