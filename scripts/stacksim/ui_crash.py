"""Does a console crash kill its station mid-transmission (UI review A6)? `stack-sim`. Since option C (owner
2026-12-11) it reads the PRD's D1-D3: the killed console's station finishes the contact (D1, B's inbox bit-exact),
answers nothing while detached (D2, B calls it; the medium logs no A key-down), and a second console reattaches to it
and starts no second station (D3).

One medium, station B a console-style daemon answering calls, and a stand-in console process (`ui_crash_console.py`)
whose `SessionController` starts station A and sends 3000 bytes to B. ``kill_after_s`` after A's log records its first
DATA key-down the console process is SIGKILLed; then for up to 120 s: is A's station alive, did the medium see A key
up before A left it (a ``tx`` with no closing ``keydown`` is a station left keyed), A's PTT-release verdict, B's
inbox, and the rigctlds left. Writes ``result.json`` in OUT_DIR.

    python scripts/stacksim/ui_crash.py results/stacksim/ui_crash_k1 1.0
"""
import json
import os
import random
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

A3 = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(A3 / "scripts" / "gui"), str(A3)]
import station_cmd  # noqa: E402
from config_store import StationConfig  # noqa: E402

PY = sys.executable


def block(n=7):
    while True:
        base = random.randint(20000, 60000 - n)
        socks = []
        try:
            for k in range(n):
                s = socket.socket(); socks.append(s); s.bind(("127.0.0.1", base + k))
            return base
        except OSError:
            pass
        finally:
            for s in socks:
                s.close()


def rigctlds():
    r = subprocess.run(["pgrep", "-fl", "rigctld"], capture_output=True, text=True)
    return [ln for ln in r.stdout.splitlines() if ln.strip()]


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    OUT = Path(argv[0]).resolve()
    KILL_AFTER = float(argv[1]) if len(argv) > 1 else 1.0
    OUT.mkdir(parents=True, exist_ok=True)
    info = None
    base = block()
    medium = f"127.0.0.1:{base}"
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", PYTHONUNBUFFERED="1",
               FRACTOR_ENV=str(OUT / "none.env"))
    env.pop("FRACTOR_CONFIG", None)
    rig_before = rigctlds()
    med = subprocess.Popen([PY, "-u", "-m", "stacksim.medium", "--host", "127.0.0.1", "--port", str(base), "--snr", "18.75",
                            "--seed", "1", "--log", str(OUT / "medium.jsonl")], cwd=A3, env=env,
                           stdout=open(OUT / "medium.out", "w"), stderr=subprocess.STDOUT)
    time.sleep(1.0)
    bcfg = StationConfig(callsign="JA2CALL", antenna="20m", jurisdiction="", rig_model="1", rig_port="/dev/null",
                         set_mode="PKTUSB", audio_device="0,1", ptt_method="rig", tx_peak="0.066")
    b_argv = station_cmd.daemon_argv(bcfg, log_path=OUT / "B.jsonl", inbox_dir=OUT / "b_inbox",
                                     drive_table=OUT / "b_drive.json", answering=True, port=base + 4, api_port=base + 6)
    b_argv[b_argv.index(str(station_cmd.TNC))] = str(A3 / "scripts" / "stacksim" / "tnc.py")
    from config_store import station_env  # noqa: E402
    b = subprocess.Popen(b_argv, cwd=A3, env=dict(env, **station_env(bcfg), STACKSIM_MEDIUM=medium, STACKSIM_NAME="B"),
                         stdout=open(OUT / "B.out", "w"), stderr=subprocess.STDOUT)
    t_b = time.monotonic() + 120
    while time.monotonic() < t_b and not ((OUT / "B.jsonl").exists() and '"rx_mode"' in (OUT / "B.jsonl").read_text()):
        time.sleep(0.5)
    ui = subprocess.Popen([PY, "-u", str(Path(__file__).with_name("ui_crash_console.py")), str(A3), str(OUT / "data"), medium, str(base + 1),
                           str(base + 3), "JA2CALL", str(OUT)], cwd=A3, env=env,
                          stdout=open(OUT / "ui.out", "w"), stderr=subprocess.STDOUT)
    res = {"kill_after_s": KILL_AFTER}
    try:
        t_end = time.monotonic() + 240
        info = None
        while time.monotonic() < t_end:
            if (OUT / "ui_info.json").exists() and info is None:
                info = json.loads((OUT / "ui_info.json").read_text())
            if info and Path(info["log"]).exists():
                evs = [json.loads(l) for l in Path(info["log"]).read_text().splitlines() if l.startswith("{")]
                data_tx = [e for e in evs if e.get("event") == "tx" and "DATA" in (e.get("frames") or [])]
                if data_tx:
                    break
            time.sleep(0.05)
        else:
            raise SystemExit("no DATA key-down from A")
        time.sleep(KILL_AFTER)
        t_kill = time.monotonic()
        res["rig_during"] = rigctlds()
        os.kill(ui.pid, signal.SIGKILL)
        ui.wait(10)
        res["killed_ui"] = True
        spid = info["station_pid"]

        def a_events():
            return [json.loads(l) for l in Path(info["log"]).read_text().splitlines() if l.startswith("{")]

        def a_medium_tx():
            return [e for e in (json.loads(l) for l in (OUT / "medium.jsonl").read_text().splitlines())
                    if e.get("station") == "A" and e.get("event") == "tx"]

        # D1: the detached station finishes the contact (option C); the message reaches B bit-exact
        payload = bytes((i * 7 + 3) % 251 for i in range(3000))
        got, t_d1 = None, time.monotonic() + 300
        while time.monotonic() < t_d1:
            if not alive(spid):
                break
            bins = sorted((OUT / "b_inbox").glob("*.bin")) if (OUT / "b_inbox").is_dir() else []
            if bins and any(e.get("event") == "session" for e in a_events()):
                got = bins[-1].read_bytes()
                break
            time.sleep(1.0)
        res["station_alive_after_contact"] = alive(spid)
        res["d1_bit_exact"] = got == payload
        res["d1_s"] = round(time.monotonic() - t_kill, 1)
        time.sleep(15.0)                  # the contact's tail: its close, a closing ID
        # D2: B calls A while A is detached; A keys nothing
        n_tx = len(a_medium_tx())
        import station_client  # noqa: E402,PLC0415
        res["d2_call"] = station_client.command("call", port=base + 6, target="JA1CALL", text="are you there")
        time.sleep(float(os.environ.get("UI_CRASH_D2_S", "60")))
        res["d2_a_tx_after_detach"] = len(a_medium_tx()) - n_tx
        station_client.command("stop", port=base + 6)
        # D3: a second console beside the detached station reattaches and starts no second station
        rig_before_d3 = rigctlds()
        ui2 = subprocess.Popen([PY, "-u", str(Path(__file__).with_name("ui_crash_console.py")), str(A3), str(OUT / "data"),
                                medium, str(base + 1), str(base + 3), "JA2CALL", str(OUT), "reattach"], cwd=A3, env=env,
                               stdout=open(OUT / "ui2.out", "w"), stderr=subprocess.STDOUT)
        t_d3 = time.monotonic() + 60
        while time.monotonic() < t_d3 and not (OUT / "ui_info_reattach.json").exists():
            time.sleep(0.5)
        r3 = json.loads((OUT / "ui_info_reattach.json").read_text()) if (OUT / "ui_info_reattach.json").exists() else {}
        res["d3"] = {"reattached": r3.get("reattached"), "attached": r3.get("attached"), "station_up": r3.get("station_up"),
                     "same_station": r3.get("station_pid") == spid,
                     "rigctlds_before": len(rig_before_d3), "rigctlds_after": len(rigctlds())}
        ui2.kill()
        ui2.wait(10)
        res["a_events_tail"] = [{k: e.get(k) for k in ("event", "t", "frames", "n", "done", "delivered_bytes")}
                                for e in a_events()[-8:]]
        res["b_inbox"] = sorted(p.name for p in (OUT / "b_inbox").glob("*")) if (OUT / "b_inbox").is_dir() else []
        res["rig_before"] = rig_before
        res["ui_out_tail"] = (OUT / "ui.out").read_text(errors="replace").splitlines()[-5:]
    finally:
        print(json.dumps(res, indent=1))
        Path(OUT, "result.json").write_text(json.dumps(res, indent=1))
        try:
            if info and alive(info["station_pid"]):
                os.kill(info["station_pid"], signal.SIGTERM)     # the orphaned station: its own teardown
                for _ in range(30):
                    if not alive(info["station_pid"]):
                        break
                    time.sleep(1)
        except NameError:
            pass
        if ui.poll() is None:
            ui.kill()
        for p in (b, med):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(30)
                except subprocess.TimeoutExpired:
                    p.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
