"""The PTT guard un-keys a dead station's radio (`prd_ptt_guard_2026-10-18.md` §4, unit leg).

A fake rigctld answers on a loopback port and records every command; the "station" and the "daemon"
are throwaway `sleep` processes (the daemon in its own session, as `HamlibRig.start` spawns rigctld),
so the guard's process checks and its SIGTERM act on real PIDs without any radio.
"""
from __future__ import annotations

import socket
import subprocess
import threading
import time

import pytest

from radio import ptt_guard


class FakeRigctld:
    """Loopback rigctld stand-in: `T n` sets PTT (answers RPRT 0), `t` reads it, anything else RPRT 0."""

    def __init__(self, ptt: int = 1, stuck: bool = False):
        self.ptt, self.stuck, self.commands = ptt, stuck, []
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            with conn:
                buf = b""
                while True:
                    chunk = conn.recv(256)
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        cmd = line.decode().strip()
                        self.commands.append(cmd)
                        if cmd.startswith("T "):
                            if not self.stuck:
                                self.ptt = int(cmd.split()[1])
                            conn.sendall(b"RPRT 0\n")
                        elif cmd == "t":
                            conn.sendall(f"{self.ptt}\n".encode())
                        else:
                            conn.sendall(b"RPRT 0\n")

    def close(self):
        self.srv.close()


def _sleeper(own_session: bool = False) -> subprocess.Popen:
    return subprocess.Popen(["sleep", "60"], start_new_session=own_session)


@pytest.fixture
def procs():
    made = []
    yield made
    for p in made:
        if p.poll() is None:
            p.kill()
        p.wait()


def test_dead_station_is_released_and_daemon_stopped(procs):
    rig = FakeRigctld(ptt=1)
    station, daemon = _sleeper(), _sleeper(own_session=True)
    procs += [station, daemon]
    station.kill(); station.wait()
    why = ptt_guard.run(station.pid, daemon.pid, rig.port, poll_s=0.05, log=lambda m: None)
    assert why == "released"
    assert "T 0" in rig.commands and rig.ptt == 0
    assert daemon.wait(timeout=5) is not None           # SIGTERMed by the guard
    rig.close()


def test_live_station_sends_nothing_and_guard_exits_with_the_daemon(procs):
    rig = FakeRigctld(ptt=1)
    station, daemon = _sleeper(), _sleeper(own_session=True)
    procs += [station, daemon]
    threading.Timer(0.5, daemon.kill).start()             # a clean close stops rigctld first
    t0 = time.monotonic()
    why = ptt_guard.run(station.pid, daemon.pid, rig.port, poll_s=0.05, log=lambda m: None)
    assert why == "daemon_gone" and time.monotonic() - t0 < 3.0
    assert rig.commands == [] and rig.ptt == 1             # never touched a live station's radio
    rig.close()


def test_a_readback_that_never_clears_is_reported_unconfirmed(procs):
    rig = FakeRigctld(ptt=1, stuck=True)
    station, daemon = _sleeper(), _sleeper(own_session=True)
    procs += [station, daemon]
    station.kill(); station.wait()
    why = ptt_guard.run(station.pid, daemon.pid, rig.port, poll_s=0.05, log=lambda m: None)
    assert why == "unconfirmed"
    assert rig.commands.count("T 0") == ptt_guard.RELEASE_TRIES
    rig.close()


def test_hamlib_rig_starts_and_stops_the_guard(monkeypatch, procs):
    """`HamlibRig._start_guard` spawns `python -m radio.ptt_guard` on this PID and the daemon's;
    `_kill_daemon` stops it."""
    from radio.hardware import HamlibRig
    rig = HamlibRig(model="1", device="/dev/null")
    daemon = _sleeper(own_session=True)
    procs.append(daemon)
    rig._proc, rig._tcp_port = daemon, 1
    rig._start_guard()
    try:
        assert rig.guard_pid is not None and ptt_guard.alive(rig.guard_pid)
        argv = rig._guard.args
        assert argv[1:3] == ["-m", "radio.ptt_guard"] and str(daemon.pid) in argv
    finally:
        rig._kill_daemon()
    assert rig.guard_pid is None


def test_a_guard_that_dies_at_start_is_dropped_and_named(monkeypatch, procs, tmp_path, capsys):
    """A6 on linux-box (2026-12-16, `RF-bench`): in the packaged app `sys.executable` is the `fractor` binary, which had
    no `-m`, so the guard exited 2 at once while the station printed its pid. A guard that dies before its ready line
    is now dropped (`guard_pid` None, so the station says NOT running) and its own words are printed."""
    import stat
    import sys
    from radio.hardware import HamlibRig
    fake = tmp_path / "fractor"
    fake.write_text("#!/bin/sh\necho \"fractor: unknown command '$1'; one of ui, station, tnc, doctor, version\" >&2\n"
                    "exit 2\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(sys, "executable", str(fake))
    rig = HamlibRig(model="1", device="/dev/null")
    daemon = _sleeper(own_session=True)
    procs.append(daemon)
    rig._proc, rig._tcp_port = daemon, 2
    rig._start_guard()
    assert rig.guard_pid is None
    err = capsys.readouterr().err
    assert "PTT guard exited at start (code 2" in err and "unknown command '-m'" in err


def test_the_packaged_entry_point_runs_the_guard_module():
    """The frozen app's entry point takes `-m MODULE` as Python does, so `[sys.executable, "-m", "radio.ptt_guard",
    ...]` runs the guard in the packaged app too (A6, 2026-12-16)."""
    import sys
    from pathlib import Path
    entry = Path(__file__).resolve().parents[2] / "packaging" / "fractor_entry.py"
    p = subprocess.run([sys.executable, str(entry), "-m", "radio.ptt_guard", "--help"], capture_output=True,
                       text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert "--station-pid" in p.stdout
