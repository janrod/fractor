#!/usr/bin/env python3
"""Serve the operator console as shipped, driving a real station on stack-sim, for the site's screenshots. `stack-sim`.

No radio: Hamlib's dummy rig (model 1) on /dev/null, the station's audio the stack-sim medium, placeholder callsigns
(JA1CALL calls JA2CALL; neither can be issued). The setup is ``scripts/gui/tests/test_operator_e2e.py``'s: a medium, a
station B answering, and station A started by the console's own ``SessionController`` with its process factory
pointed at the medium. After DELAY seconds A sends a 50 kB message to B through ``ctl.send``, as the Send button does.

    python scripts/site/console_demo.py HOME PORT DELAY SNR
    node scripts/site/console_shots.mjs "http://127.0.0.1:PORT/?tab=contact" OUTPREFIX COUNT INTERVAL_S

HOME is a scratch directory (data dir, logs, inboxes). The site's console images (site/img/console/, 2026-12-25)
came from this at SNR 14 dB in 4 kHz, the shots then converted to WebP at 1600 px with no metadata.
"""
from __future__ import annotations

import importlib
import os
import signal
import subprocess
import sys
import threading
import time
from functools import partial
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GUI = REPO / "scripts" / "gui"
A_CALL, B_CALL = "JA1CALL", "JA2CALL"
BASE = 41000
MESSAGE = (b"Fractor on the simulated medium: a message from the console's Send, carried by the real station "
           b"to the other station's inbox. " * 400)


def main(argv: list[str]) -> int:
    home, port, delay = Path(argv[0]), int(argv[1]), float(argv[2])
    snr = argv[3] if len(argv) > 3 else "14"
    home.mkdir(parents=True, exist_ok=True)
    os.environ["FRACTOR_DATA_DIR"] = str(home / "data")
    os.environ["FRACTOR_ENV"] = str(home / "none.env")
    os.environ.pop("FRACTOR_CONFIG", None)
    os.environ["FRACTOR_CALLSIGN"] = A_CALL
    sys.path[:0] = [str(GUI), str(REPO)]

    import datadir
    import operator_views as ov
    import readiness
    import session_ctl
    import station_client
    import station_cmd
    import views_contact
    from config_store import StationConfig, station_env
    from nicegui import ui
    from procs import StationProcess
    app_mod = importlib.import_module("scripts.gui.app")

    medium = f"127.0.0.1:{BASE}"
    a_ports = {"tnc": BASE + 1, "api": BASE + 3}
    b_ports = {"tnc": BASE + 4, "api": BASE + 6}
    out = home / "run"
    out.mkdir(exist_ok=True)
    tnc = REPO / "scripts" / "stacksim" / "tnc.py"

    def on_medium(av, ports):
        av = list(av)
        av[av.index(str(station_cmd.TNC))] = str(tnc)
        av[av.index("--port") + 1] = str(ports["tnc"])
        av[av.index("--api-port") + 1] = str(ports["api"])
        return av

    def sim_env(base, name):
        env = dict(base if base is not None else os.environ)
        env.update(STACKSIM_MEDIUM=medium, STACKSIM_NAME=name, FRACTOR_ENV=str(home / "none.env"),
                   OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", PYTHONUNBUFFERED="1")
        env.pop("FRACTOR_CONFIG", None)
        return env

    def cfg_for(call):
        return StationConfig(callsign=call, antenna="20m", jurisdiction="", rig_model="1", rig_port="/dev/null",
                             set_mode="PKTUSB", audio_device="0,1", ptt_method="rig", tx_peak="0.066")

    # Each helper in its own process group, so shutting down ends the stations' rigctld and PTT guard too.
    procs = [subprocess.Popen([sys.executable, "-u", "-m", "stacksim.medium", "--host", "127.0.0.1",
                               "--port", str(BASE), "--snr", snr, "--seed", "1", "--log", str(out / "medium.jsonl")],
                              cwd=REPO, env=sim_env(None, "medium"), stdout=open(out / "medium.out", "w"),
                              stderr=subprocess.STDOUT, start_new_session=True)]
    time.sleep(1.0)
    b_argv = on_medium(station_cmd.daemon_argv(cfg_for(B_CALL), log_path=out / "B.jsonl", inbox_dir=home / "b_inbox",
                                               drive_table=home / "b_drive.json", answering=True,
                                               port=b_ports["tnc"], api_port=b_ports["api"]), b_ports)
    procs.append(subprocess.Popen(b_argv, cwd=REPO, env=sim_env({**os.environ, **station_env(cfg_for(B_CALL))}, "B"),
                                  stdout=open(out / "B.out", "w"), stderr=subprocess.STDOUT, start_new_session=True))

    def factory(av, cwd, log_path, on_line, on_event, on_exit, env=None, **kw):
        return StationProcess(on_medium(av, a_ports), cwd, log_path, on_line=on_line, on_event=on_event,
                              on_exit=on_exit, env=sim_env(env, "A"), **kw)

    ctl = session_ctl.SessionController(process_factory=factory, ps_reader=lambda: "", attach_api=True)
    ctl.api_port = a_ports["api"]
    ctl.command_fn = partial(station_client.command, port=a_ports["api"])
    views_contact.STATION_API_PORT = a_ports["api"]      # the band card follows this constant (8310 in the field)
    shared = ov.Shared(ctl)
    shared.cfg = cfg_for(A_CALL)
    datadir.save_state(ptt_tested_at=time.time(), ptt_tested_sig=readiness.rig_signature(shared.cfg))
    readiness.read_dial = lambda cfg: {"ok": True, "freq_hz": 14_118_000, "mode": "PKTUSB"}   # the dummy rig's dial
    print("start:", shared.start_station(), flush=True)

    def later():
        time.sleep(delay)
        print("send:", ctl.send(B_CALL, MESSAGE), flush=True)

    threading.Thread(target=later, daemon=True).start()

    def stop_all():
        ctl.force_kill()
        for p in procs:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    app_mod.app.on_shutdown(stop_all)
    ui.run(root=app_mod.make_root(shared, dev=False, vline="v0.1.0a1"), host="127.0.0.1", port=port,
           title="Fractor", reload=False, show=False, show_welcome_message=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
