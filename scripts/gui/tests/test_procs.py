"""The Stop button's contract: it must never SIGKILL a station that may be keyed.

Engineering review 2026-09-05 R2 / todo 0.3. ``ProcRunner.stop`` used to escalate
SIGINT → SIGTERM → **SIGKILL** after 9 s. The station's PTT-off teardown takes up to
``radio.hardware.TEARDOWN_BUDGET_S``, so the supervisor's own impatience was the most
likely cause of a latched transmitter in the field — a SIGKILL mid-``_safe_off`` leaves
the rig keyed with no handler left to run. These tests pin the replacement: SIGINT,
SIGTERM, then *stop signalling* and say so.
"""

from __future__ import annotations

import importlib
import signal
import subprocess
import sys
import time

import pytest

procs = importlib.import_module("scripts.gui.procs")


# A child that installs SIG_IGN on both polite signals: the wedged-station model.
IGNORES_SIGNALS = (
    "import signal, time, sys;"
    "signal.signal(signal.SIGINT, signal.SIG_IGN);"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN);"
    "print('wedged', flush=True);"
    "time.sleep(60)"
)

# A child that exits 0 on SIGINT and 7 on SIGTERM, so the exit code names the signal.
EXITS_ON_SIGINT = (
    "import signal, time, sys;"
    "signal.signal(signal.SIGINT, lambda *a: sys.exit(0));"
    "signal.signal(signal.SIGTERM, lambda *a: sys.exit(7));"
    "print('ready', flush=True);"
    "time.sleep(60)"
)


@pytest.fixture
def short_graces(monkeypatch):
    """Real graces are 22.0/3.0 s (the station teardown budget). Tests pin behaviour, not
    duration, so shrink them — ``stop()`` must read the module constants at call time."""
    monkeypatch.setattr(procs, "SIGINT_GRACE_S", 0.6)
    monkeypatch.setattr(procs, "SIGTERM_GRACE_S", 0.4)


@pytest.fixture
def runner(tmp_path):
    """A started ProcRunner; whatever the test leaves alive is reaped here."""
    made: list[procs.ProcRunner] = []

    def _make(code: str) -> procs.ProcRunner:
        lines: list[str] = []
        r = procs.ProcRunner([sys.executable, "-c", code], tmp_path, on_line=lines.append)
        r.start()
        r.lines = lines                     # type: ignore[attr-defined]
        for _ in range(100):                # wait for the child's handlers to be installed
            if lines:
                break
            time.sleep(0.05)
        made.append(r)
        return r

    yield _make
    for r in made:
        if r.running:
            r._proc.kill()
            r._proc.wait(timeout=5)


def test_stop_never_sigkills_a_station_that_ignores_signals(runner, short_graces):
    """The hazard, directly: a wedged station survives Stop. Measured before the fix, the
    child came back rc=-9 after 9.0 s — a SIGKILL onto a possibly-keyed transmitter."""
    r = runner(IGNORES_SIGNALS)
    res = r.stop()
    assert res.outcome == "unresponsive", res
    assert r.running, "stop() killed a station that only ignored the polite signals"
    assert any("UNRESPONSIVE" in ln for ln in r.lines), r.lines


def test_stop_reports_clean_when_the_station_exits_on_sigint(runner, short_graces):
    r = runner(EXITS_ON_SIGINT)
    sent: list[int] = []
    real = r._proc.send_signal

    def spy(sig):
        sent.append(int(sig))
        real(sig)

    r._proc.send_signal = spy               # type: ignore[method-assign]
    res = r.stop()
    assert res.outcome == "clean", res
    assert res.rc == 0, res                 # 7 would mean SIGTERM did the work
    assert sent == [int(signal.SIGINT)], f"escalated past SIGINT: {sent}"


def test_sigint_grace_covers_the_station_teardown_budget():
    """The tripwire that stops 0.2's longer PTT-release ladder from re-creating the SIGKILL
    0.3 removes: the supervisor must out-wait the station's own bounded teardown."""
    import radio.hardware as hardware

    assert procs.SIGINT_GRACE_S >= hardware.TEARDOWN_BUDGET_S + 1.0, (
        f"GUI Stop ({procs.SIGINT_GRACE_S} s) does not cover the station teardown budget "
        f"({hardware.TEARDOWN_BUDGET_S} s)")


def test_force_kill_requires_explicit_confirmation(runner, short_graces):
    r = runner(IGNORES_SIGNALS)
    refused = r.force_kill(confirmed=False)
    assert r.running, "force_kill killed without confirmation"
    assert refused.outcome == "unresponsive", refused

    killed = r.force_kill(confirmed=True)
    assert killed.outcome == "terminated", killed
    for _ in range(100):
        if not r.running:
            break
        time.sleep(0.05)
    assert not r.running
    assert any("KEYED" in ln for ln in r.lines), r.lines


def test_station_process_captures_the_announced_daemon_address(tmp_path):
    """The station announces its detached rigctld (``start_new_session=True`` means no signal
    to the station reaps it). Without the address, Force-kill orphans a daemon holding the
    serial port and the next Start fails inside HamlibRig.start with a misleading message."""
    expect = {"daemon_pid": 4242, "daemon_port": 4532,
              "rig_device": "/dev/cu.usbserial-0001", "ptt_type": "RTS"}

    def _sp() -> procs.StationProcess:
        return procs.StationProcess([sys.executable, "-c", "pass"], tmp_path,
                                    tmp_path / "log.jsonl",
                                    on_line=lambda _ln: None, on_event=lambda _r: None)

    from_stdout = _sp()
    from_stdout.note_line("rigctld pid=4242 tcp=4532 device=/dev/cu.usbserial-0001 ptt_type=RTS")
    assert from_stdout.rig_info == expect

    from_jsonl = _sp()
    from_jsonl.note_event({"event": "start", "daemon_pid": 4242, "daemon_port": 4532,
                           "rig_device": "/dev/cu.usbserial-0001", "ptt_type": "RTS"})
    assert from_jsonl.rig_info == expect


def test_shutdown_does_not_kill_a_running_station(runner, short_graces):
    """Quitting the cockpit must never SIGKILL a keyed station: the browser tab closing is
    not evidence that the radio is safe."""
    app = importlib.import_module("scripts.gui.app")
    r = runner(IGNORES_SIGNALS)
    said: list[str] = []
    app.shutdown_processes([r], say=said.append)
    assert r.running, "app shutdown killed a station that ignored the polite signals"
    assert any(str(r._proc.pid) in ln for ln in said), said


# --------------------------------------------------------------------------- #
# P1 1.19(d)/(e) — the exit codes the GUI renders, and the model it names.
#
# `procs.py` is deliberately import-light (importing the station pulls numpy and the
# whole PHY into the GUI process), so the station's exit codes are MIRRORED here as
# literals. A mirror needs a tripwire; a test may be heavy, so this is where the import
# happens.
# --------------------------------------------------------------------------- #
def test_gui_exit_codes_match_the_station():
    """The mirror, pinned against its source. Without this the GUI can render a banner
    for a meaning the station no longer has — worse than no banner, because rc 3 and 4
    are statements about the *transmitter*."""
    station = importlib.import_module("scripts.stations.station_v0_03")
    assert procs.EXIT_PREFLIGHT == station.EXIT_PREFLIGHT
    assert procs.EXIT_PTT_UNVERIFIED == station.EXIT_PTT_UNVERIFIED
    assert procs.EXIT_WATCHDOG == station.EXIT_WATCHDOG
    assert procs.EXIT_AUDIO == station.EXIT_AUDIO


def test_exit_banners_cover_every_nonzero_station_exit_code():
    """Every code the station can exit with must have operator-facing text. A number in
    the feed with no banner is the state this replaces."""
    station = importlib.import_module("scripts.stations.station_v0_03")
    codes = {v for k, v in vars(station).items()
             if k.startswith("EXIT_") and isinstance(v, int) and v}
    assert codes, "the station no longer declares EXIT_* codes"
    missing = sorted(codes - set(procs.EXIT_BANNERS))
    assert not missing, f"no operator banner for station exit code(s) {missing}"
    for rc, text in procs.EXIT_BANNERS.items():
        assert " — " in text, (
            f"banner for rc={rc} has no headline/detail split; app.tick() renders the "
            f"half before the em dash as the status label")


def test_on_exit_fires_with_the_stations_return_code(tmp_path):
    """The hook `app.py` now depends on. It existed in `ProcRunner` from the start and
    was never wired to anything, so nothing would have caught it breaking."""
    got: list[int] = []
    r = procs.ProcRunner([sys.executable, "-c", "import sys; sys.exit(3)"], tmp_path,
                         on_line=lambda _ln: None, on_exit=got.append)
    r.start()
    for _ in range(200):
        if got:
            break
        time.sleep(0.05)
    assert got == [3], f"on_exit never fired with the station's rc: {got}"


def test_recovery_lines_name_the_model_from_argv(tmp_path):
    """`_recovery_lines` read `info["rig_model"]` — a key the station's announcement
    never carries (`_RIG_ANNOUNCE` parses pid/port/device/ptt_type only). Dead code on
    a safety path reads as a fallback that exists, which is worse than none."""
    argv = [sys.executable, "-c", "pass", "--rig-model", "3073",
            "--rig-port", "/dev/cu.usbserial-0001"]
    r = procs.StationProcess(argv, tmp_path, tmp_path / "log.jsonl",
                             on_line=lambda _ln: None, on_event=lambda _r: None)
    r.note_line("rigctld pid=4242 tcp=4532 device=/dev/cu.usbserial-0001 ptt_type=RTS")
    lines = r._recovery_lines()
    assert any("rigctl -m 3073 -r /dev/cu.usbserial-0001 T 0" in ln for ln in lines), lines
    assert not any("<model>" in ln for ln in lines), lines
    assert any("localhost:4532" in ln for ln in lines), lines


def test_a_file_backed_station_outlives_its_console_and_a_second_console_follows_it(tmp_path, short_graces):
    """Option C (owner 2026-12-11): with ``out_path`` the child runs in its own session with its output in a file, so
    a console that dies (here: a console process SIGKILLed while its child prints) leaves the child running; a second
    console follows it by pid (``attach``), reads its new output, stops it with SIGINT and sees its exit."""
    out = tmp_path / "station.out"
    child = ("import signal, sys, time;"
             "signal.signal(signal.SIGINT, lambda *a: sys.exit(0));"
             "[(print('tick', i, flush=True), time.sleep(0.1)) for i in range(600)]")
    console = (f"import sys, time; sys.path.insert(0, {str(procs.Path(procs.__file__).parent)!r});"
               "import procs;"
               f"r = procs.ProcRunner([sys.executable, '-c', {child!r}], {str(tmp_path)!r}, on_line=lambda l: None,"
               f" out_path={str(out)!r}); r.start(); print(r._proc.pid, flush=True); time.sleep(60)")
    con = subprocess.Popen([sys.executable, "-c", console], stdout=subprocess.PIPE, text=True)
    pid = int(con.stdout.readline())
    time.sleep(0.5)
    con.send_signal(signal.SIGKILL)
    con.wait(5)
    time.sleep(0.5)
    size = out.stat().st_size
    time.sleep(0.5)
    assert out.stat().st_size > size, "the child stopped printing when its console died"
    lines, exits = [], []
    r = procs.ProcRunner(["(attached)"], tmp_path, on_line=lines.append, on_exit=exits.append, out_path=out)
    r.attach(pid, offset=out.stat().st_size)
    time.sleep(0.5)
    assert r.running and any(l.startswith("tick") for l in lines)
    res = r.stop()
    assert res.outcome == "clean" and not r.running
    for _ in range(50):
        if exits:
            break
        time.sleep(0.05)
    assert exits == [0]


# ---- UI review A1 (owner 2026-12-12, "API with replay"): the console follows its station through the API ------------

def _station_api():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "station_api_procs", procs.Path(procs.__file__).resolve().parents[1] / "stations" / "station_api.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _wait(pred, timeout_s: float = 10.0) -> bool:
    t_end = time.monotonic() + timeout_s
    while time.monotonic() < t_end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


def test_the_console_follows_its_station_through_the_api_resumes_after_a_drop_and_drains_at_exit(tmp_path):
    """The log's earlier records replayed, live ones as published, the ones published while the connection was down
    replayed on the reconnect from the last offset, and the ones the station wrote after its API closed read from the
    file at its exit: every record once, in order, each with its end offset."""
    import json
    log = tmp_path / "s.jsonl"

    def emit(i: int, publish: bool = True) -> None:
        with open(log, "a") as fh:
            fh.write(json.dumps({"event": "rx", "n": i}) + "\n")
            off = fh.tell()
        if publish:
            api.publish({"event": "rx", "n": i}, off=off)

    got = []
    sp = procs.StationProcess([sys.executable, "-c", "import time; time.sleep(60)"], tmp_path, log,
                              on_line=lambda _ln: None, on_event=lambda rec, off: got.append((rec["n"], off)))
    api = _station_api().StationApi(port=0, hello=lambda: {"pid": sp._proc.pid}, log_path=str(log)).start()
    sp.api_port = api.port
    try:
        for i in range(3):
            emit(i)
        sp.start()
        assert _wait(lambda: len(got) == 3)
        for i in range(3, 6):
            emit(i)
        assert _wait(lambda: len(got) == 6)
        for c in list(api._clients):          # the connection drops (the console's side sees EOF)
            c.close()
        for i in range(6, 9):
            emit(i)
        assert _wait(lambda: len(got) == 9) and sp.via_api
        for i in range(9, 11):
            emit(i, publish=False)            # written after the station's API closed
        api.close()
        sp._proc.kill()
        assert _wait(lambda: len(got) == 11), got
        assert [n for n, _ in got] == list(range(11))
        assert [off for _, off in got] == sorted(off for _, off in got) and got[-1][1] == log.stat().st_size
    finally:
        api.close()
        if sp._proc and sp._proc.poll() is None:
            sp._proc.kill()


def test_a_station_whose_api_never_answers_is_followed_through_its_log(tmp_path, monkeypatch):
    import json
    import socket
    monkeypatch.setattr(procs, "API_WAIT_S", 0.5)
    with socket.socket() as s:                # a port nothing listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = tmp_path / "s.jsonl"
    log.write_text("".join(json.dumps({"event": "rx", "n": i}) + "\n" for i in range(4)))
    got, lines = [], []
    sp = procs.StationProcess([sys.executable, "-c", "import time; time.sleep(60)"], tmp_path, log,
                              on_line=lines.append, on_event=lambda rec, off: got.append((rec["n"], off)),
                              api_port=port)
    try:
        sp.start()
        assert _wait(lambda: len(got) == 4)
        assert [n for n, _ in got] == [0, 1, 2, 3] and got[-1][1] == log.stat().st_size and not sp.via_api
        assert any("not answering" in ln for ln in lines), lines
    finally:
        sp._proc.kill()


def test_a_station_slow_to_bring_up_its_api_is_still_followed_through_it(tmp_path, monkeypatch):
    """The wait before the file fallback starts at the log's first record, not the process's start: a station whose
    imports take longer than `API_WAIT_S` (a slow machine) is followed through its API once it answers."""
    import json
    import socket
    monkeypatch.setattr(procs, "API_WAIT_S", 0.5)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = tmp_path / "s.jsonl"
    got = []
    sp = procs.StationProcess([sys.executable, "-c", "import time; time.sleep(60)"], tmp_path, log,
                              on_line=lambda _ln: None, on_event=lambda rec, off: got.append(rec["n"]), api_port=port)
    api = None
    try:
        sp.start()
        time.sleep(1.5)                       # three fallback waits with no API and no log
        api = _station_api().StationApi(port=port, hello=lambda: {"pid": sp._proc.pid}, log_path=str(log)).start()
        with open(log, "a") as fh:
            fh.write(json.dumps({"event": "rx", "n": 0}) + "\n")
            api.publish({"event": "rx", "n": 0}, off=fh.tell())
        assert _wait(lambda: got == [0]) and sp.via_api
    finally:
        if api is not None:
            api.close()
        sp._proc.kill()
