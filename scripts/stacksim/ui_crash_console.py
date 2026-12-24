"""The stand-in console for `ui_crash.py` (UI review A6). `stack-sim`.

The console's own `SessionController` starts station A on the stack-sim medium from the console's own config and
sends 3000 bytes to B, then idles until `ui_crash.py` kills it. argv: REPO DATA_DIR MEDIUM A_TNC A_API B_CALL OUT_DIR [MODE]; MODE "reattach" (option C's D3) starts a second console
beside the station a killed one left running and reports whether it reattached instead of starting another."""
import json
import os
import sys
import time
from functools import partial
from pathlib import Path

A3, DATA, MEDIUM, A_TNC, A_API, B_CALL, OUT = sys.argv[1:8]
sys.path[:0] = [str(Path(A3) / "scripts" / "gui"), A3]
os.environ["FRACTOR_DATA_DIR"] = DATA
import datadir  # noqa: E402
import readiness  # noqa: E402
import session_ctl  # noqa: E402
import station_client  # noqa: E402
import station_cmd  # noqa: E402
from config_store import StationConfig  # noqa: E402
from procs import StationProcess  # noqa: E402

assert str(Path(session_ctl.__file__).resolve()).startswith(str(Path(A3).resolve())), session_ctl.__file__
TNC_SIM = str(Path(A3) / "scripts" / "stacksim" / "tnc.py")


def factory(argv, cwd, log_path, on_line, on_event, on_exit, env=None, **kw):
    argv = list(argv)
    argv[argv.index(str(station_cmd.TNC))] = TNC_SIM
    argv[argv.index("--port") + 1] = A_TNC
    argv[argv.index("--api-port") + 1] = A_API
    env = dict(env or os.environ, STACKSIM_MEDIUM=MEDIUM, STACKSIM_NAME="A", FRACTOR_ENV=str(Path(OUT) / "none.env"),
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", PYTHONUNBUFFERED="1")
    env.pop("FRACTOR_CONFIG", None)
    p = StationProcess(argv, cwd, log_path, on_line=on_line, on_event=on_event, on_exit=on_exit, env=env, **kw)
    return p


# the console as shipped since option C (owner 2026-12-11): its station detached, attached through the API
ctl = session_ctl.SessionController(process_factory=factory, ps_reader=lambda: "", attach_api=True)
ctl.api_port = int(A_API)
ctl.command_fn = partial(station_client.command, port=int(A_API))
MODE = sys.argv[8] if len(sys.argv) > 8 else "send"
cfg = StationConfig(callsign="JA1CALL", antenna="20m", jurisdiction="", rig_model="1", rig_port="/dev/null",
                    set_mode="PKTUSB", audio_device="0,1", ptt_method="rig", tx_peak="0.066")
if MODE == "send":
    datadir.save_state(ptt_tested_at=time.time(), ptt_tested_sig=readiness.rig_signature(cfg))
ctl.start_daemon(cfg, answering=True)
info = {"ui_pid": os.getpid(), "station_pid": ctl.proc._proc.pid, "log": str(ctl.log_path),
        "reattached": ctl.reattached}
Path(OUT, f"ui_info_{MODE}.json" if MODE != "send" else "ui_info.json").write_text(json.dumps(info))
if MODE != "send":                     # D3: a second console beside the detached station
    t_end = time.monotonic() + 20
    while time.monotonic() < t_end and not (ctl._link and ctl._link.attached):
        time.sleep(0.2)
    print("reattach", json.dumps({**info, "attached": bool(ctl._link and ctl._link.attached),
                                  "station_up": ctl.station_up}), flush=True)
    Path(OUT, "ui_info_reattach.json").write_text(json.dumps({**info, "attached": bool(ctl._link and ctl._link.attached),
                                                              "station_up": ctl.station_up}))
    while True:
        time.sleep(1)
t_end = time.monotonic() + 180
while time.monotonic() < t_end and not ctl.station_up:
    time.sleep(0.2)
print("station_up", ctl.station_up, flush=True)
payload = bytes((i * 7 + 3) % 251 for i in range(3000))
print("send", json.dumps(ctl.send(B_CALL, payload, source_name="a6")), flush=True)
while True:
    time.sleep(1)
