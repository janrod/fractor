"""The operator console end to end: the real station behind the real API, driven through Send (UI review A8). `stack-sim`.

Every other UI test runs against a fake process. This one runs two real station daemons (`fractor_tnc.py --radio`,
unmodified) on the stack-sim medium (`scripts/stacksim/tnc.py`: the sound card and Hamlib's Dummy substituted at the
operating-system boundary, nothing else). Station A is started by the console's own `SessionController` from the
console's own config, so its command line is `station_cmd.daemon_argv`'s; the process factory only points it at the
medium (the script path, two free ports, the medium's address). Station B is a second console-style daemon, answering
calls, filing into its own inbox. The page's Send calls B; the test reads B's inbox for the bytes, bit-exact, and A's
Sent record for the outcome.

What it catches that the fakes cannot: an API command the station does not take, a telemetry record the reducer
does not read, a console argv the daemon refuses, a message filed on the wrong record.
"""
from __future__ import annotations

import asyncio
import importlib
import json
import os
import socket
import subprocess
import sys
import time
from functools import partial
from pathlib import Path

import pytest

GUI = Path(__file__).resolve().parents[1]
REPO = GUI.parents[1]
sys.path.insert(0, str(GUI))

pytest.importorskip("nicegui")
from nicegui.testing.user_simulation import user_simulation  # noqa: E402

import datadir  # noqa: E402
import operator_views as ov  # noqa: E402
import readiness  # noqa: E402
import session_ctl  # noqa: E402
import station_client  # noqa: E402
import station_cmd  # noqa: E402
from config_store import StationConfig, station_env  # noqa: E402
from procs import StationProcess  # noqa: E402

app = importlib.import_module("scripts.gui.app")

pytestmark = pytest.mark.slow

STACKSIM_TNC = REPO / "scripts" / "stacksim" / "tnc.py"
A_CALL, B_CALL = "JA1CALL", "JA2CALL"
MESSAGE = "Fractor end to end: the console's Send, the real station, the real API."


def _port_block(n: int = 7) -> int:
    """``n`` consecutive free ports (a TNC's data port is its command port + 1, so ports picked one at a time
    collided: a station's API landed on the other's data port)."""
    import random
    for _ in range(200):
        base = random.randint(20000, 60000 - n)
        socks = []
        try:
            for k in range(n):
                s = socket.socket()
                socks.append(s)
                s.bind(("127.0.0.1", base + k))
            return base
        except OSError:
            continue
        finally:
            for s in socks:
                s.close()
    raise RuntimeError("no free block of ports")


def _on_medium(argv: list[str], ports: dict) -> list[str]:
    """The console's argv, pointed at the medium: the stack-sim launcher for the TNC script, free ports."""
    argv = list(argv)
    argv[argv.index(str(station_cmd.TNC))] = str(STACKSIM_TNC)
    argv[argv.index("--port") + 1] = str(ports["tnc"])
    argv[argv.index("--api-port") + 1] = str(ports["api"])
    return argv


def _sim_env(base: dict | None, medium: str, name: str, home: Path) -> dict:
    env = dict(base if base is not None else os.environ)
    env.update(STACKSIM_MEDIUM=medium, STACKSIM_NAME=name, FRACTOR_ENV=str(home / "none.env"),
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", PYTHONUNBUFFERED="1")
    env.pop("FRACTOR_CONFIG", None)
    return env


def _stop(p: subprocess.Popen) -> None:
    """SIGTERM and wait: a station's own teardown un-keys and stops its rigctld."""
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(30)
        except subprocess.TimeoutExpired:
            p.kill()


def test_send_from_the_console_reaches_the_other_station_bit_exact(tmp_path, monkeypatch):
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path / "data"))
    base = _port_block()
    med_port = base
    medium = f"127.0.0.1:{med_port}"
    a_ports = {"tnc": base + 1, "api": base + 3}       # A's data port is base + 2
    b_ports = {"tnc": base + 4, "api": base + 6}       # B's data port is base + 5
    procs: list[subprocess.Popen] = []
    out = tmp_path / "run"
    out.mkdir()
    base_env = _sim_env(None, medium, "medium", tmp_path)
    procs.append(subprocess.Popen([sys.executable, "-u", "-m", "stacksim.medium", "--host", "127.0.0.1", "--port",
                                   str(med_port), "--snr", "18.75", "--seed", "1", "--log", str(out / "medium.jsonl")],
                                  cwd=REPO, env=base_env, stdout=open(out / "medium.out", "w"),
                                  stderr=subprocess.STDOUT))
    time.sleep(1.0)

    # The console's config, as its Station tab would hold it for stack-sim's rig and sound card
    def cfg_for(call: str) -> StationConfig:
        # stack-sim's proven station setting: the Dummy rig at 14.118 MHz, a 20 m antenna, no jurisdiction declared
        # (keying only where all five plans allow, as on every stack-sim run)
        return StationConfig(callsign=call, antenna="20m", jurisdiction="", rig_model="1", rig_port="/dev/null",
                             set_mode="PKTUSB", audio_device="0,1", ptt_method="rig", tx_peak="0.066")

    # Station B: a console-style daemon answering calls, its own inbox
    b_inbox = tmp_path / "b_inbox"
    b_argv = _on_medium(station_cmd.daemon_argv(cfg_for(B_CALL), log_path=out / "B.jsonl", inbox_dir=b_inbox,
                                                drive_table=tmp_path / "b_drive.json", answering=True,
                                                port=b_ports["tnc"], api_port=b_ports["api"]), b_ports)
    b_env = {**os.environ, **station_env(cfg_for(B_CALL))}       # as the console starts its station
    procs.append(subprocess.Popen(b_argv, cwd=REPO, env=_sim_env(b_env, medium, "B", tmp_path),
                                  stdout=open(out / "B.out", "w"), stderr=subprocess.STDOUT))

    # Station A: the console's controller, its factory pointing the console's own argv at the medium
    def factory(argv, cwd, log_path, on_line, on_event, on_exit, env=None, **kw):
        return StationProcess(_on_medium(argv, a_ports), cwd, log_path, on_line=on_line, on_event=on_event,
                              on_exit=on_exit, env=_sim_env(env, medium, "A", tmp_path), **kw)
    # the console as shipped: its station detached and attached through the API (option C, owner 2026-12-11)
    ctl = session_ctl.SessionController(process_factory=factory, ps_reader=lambda: "", attach_api=True)
    ctl.api_port = a_ports["api"]
    ctl.command_fn = partial(station_client.command, port=a_ports["api"])
    shared = ov.Shared(ctl)
    shared.cfg = cfg_for(A_CALL)
    datadir.save_state(ptt_tested_at=time.time(), ptt_tested_sig=readiness.rig_signature(shared.cfg))
    monkeypatch.setattr(readiness, "read_dial", lambda cfg: {"ok": True, "freq_hz": 14_118_000, "mode": "PKTUSB"})

    def b_listening() -> bool:
        p = out / "B.jsonl"
        return p.exists() and '"rx_mode"' in p.read_text(errors="replace")

    try:
        assert shared.start_station() is None, "the console refused to start its station"

        async def go():
            async with user_simulation(root=app.make_root(shared, dev=False, vline="v")) as user:
                await user.open("/")
                await user.should_see(marker="contact-station-head")
                t_end = time.monotonic() + 180.0
                while time.monotonic() < t_end and not (ctl.station_up and b_listening()):
                    await asyncio.sleep(0.5)
                assert ctl.station_up, "station A never opened its capture: " + (out / "B.out").name
                assert b_listening(), "station B never listened"
                await asyncio.sleep(1.0)
                assert "Listening" in ov.station_state(shared, ctl.view)[1]
                user.find(marker="contact-message").type(MESSAGE)
                user.find(marker="contact-target").type(B_CALL.lower())
                user.find(marker="contact-start").click()
                # the contact runs on the medium: a CONNECT, the data, the close (real time, high SNR)
                t_end = time.monotonic() + 420.0
                while time.monotonic() < t_end:
                    got = [p for p in b_inbox.glob("*.bin")] if b_inbox.is_dir() else []
                    filed = list((datadir.root() / "sent").glob("*.json"))
                    done = [json.loads(f.read_text()) for f in filed]
                    if got and done and all(d.get("outcome") for d in done):
                        break
                    await asyncio.sleep(1.0)
                got = sorted(b_inbox.glob("*.bin")) if b_inbox.is_dir() else []
                assert got, "station B filed nothing"
                assert got[-1].read_bytes() == MESSAGE.encode("utf-8"), "not bit-exact"
                sent = [json.loads(f.read_text()) for f in (datadir.root() / "sent").glob("*.json")]
                assert len(sent) == 1 and sent[0].get("peer") == B_CALL, sent
                assert sent[0].get("outcome") == "delivered", sent[0]
                assert ctl.proc.via_api, "the console did not follow its station through the API (UI review A1)"
                assert ov.station_state(shared, ctl.view)[0] in ("listening", "contact"), \
                    "the console's station is back to listening after the contact"
        asyncio.run(go())
    finally:
        if ctl.running:
            ctl.stop()
        for p in reversed(procs):
            _stop(p)
