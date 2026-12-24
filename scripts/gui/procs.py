"""Subprocess supervisors for the GUI: the station and the sweep harnesses.

The GUI runs the station as a *supervised subprocess of the real CLI*, not an
in-process import, for two load-bearing reasons:

- Call-shape parity (CLAUDE.md consolidation rule, WS6 6.9): the GUI flies the
  byte-identical code path the field campaign flies — same argv surface, same
  ``live()`` loop, same ``_safe_off`` PTT teardown. A GUI that re-wired the loop
  would be the sim/live drift class all over again.
- Signal safety: ``station_v0_03.live()`` owns SIGINT/SIGTERM handlers and an
  atexit hook that guarantee PTT-off + serial release (review T2/E1). Those
  only work in a process's main thread; in its own process they keep working,
  and the GUI's Stop is SIGINT first — the proven path.

Stop is never SIGKILL (engineering review 2026-09-05 R2, todo 0.3). The station's
PTT-off teardown is bounded but not instant, so a supervisor that loses patience
mid-``_safe_off`` is itself the most likely cause of a latched transmitter: the
handler that would have un-keyed the radio is the thing SIGKILL removes. ``stop()``
therefore ends at SIGTERM and reports ``"unresponsive"``; ``force_kill(confirmed)``
is the one SIGKILL path and it takes an explicit operator decision.

Live telemetry is the station's own ``--log`` JSONL records (SessionLog), so the UI feed and the forensics record
are one mechanism. A console's station (``api_port``) sends them through its API, each with its end offset in the
log, and a dropped connection resumes from the last offset (``watch since``, UI review A1, owner 2026-12-12); the file
is tailed only when the API does not answer, and read for what the station wrote after its API closed.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# Grace periods, as literals so this module stays import-light (the GUI must not drag
# radio/ or its hardware deps in). ``radio.hardware.TEARDOWN_BUDGET_S`` is 25.0 s — the
# station's own bounded PTT-release + watchdog-join + rig-close ladder — and the
# supervisor must out-wait it, or 0.2's longer release ladder re-creates the very
# SIGKILL 0.3 removes.
# ``test_procs.test_sigint_grace_covers_the_station_teardown_budget`` pins the inequality.
SIGINT_GRACE_S = 27.0       # >= radio.hardware.TEARDOWN_BUDGET_S (25.0) + 2.0
SIGTERM_GRACE_S = 3.0
# Worst-case Stop before "unresponsive" is therefore 30 s, and only for a wedged station
# — one that needs a rig refusing to un-key in 12 s, a watchdog trip in flight AND a
# station ignoring SIGINT. In exchange the station stops reporting a false "teardown
# overran ... PTT MAY STILL BE KEYED" on the one path where a real hazard is likeliest.

# The station's exit codes, mirrored from scripts/stations/station_v0_03.py:65-67 as
# literals for the same import-light reason (importing the station pulls numpy and the
# whole PHY into the GUI process). ``test_gui_exit_codes_match_the_station`` is the
# tripwire that keeps the mirror honest — it may import the station, a test can be heavy.
EXIT_PREFLIGHT = 2          # usage error, or the bring-up preflight refused to transmit
EXIT_PTT_UNVERIFIED = 3     # teardown could not verify the transmitter is un-keyed
EXIT_WATCHDOG = 4           # the PTT watchdog tripped and latched
EXIT_AUDIO = 5              # the sound card stopped and will not come back by itself (2af)

# What each nonzero exit means to the operator standing next to the radio. Rendered into
# the feed by the GUI's ``on_exit`` hook; 3 and 4 also raise the red banner, because both
# say something about the transmitter rather than about the software.
EXIT_BANNERS: dict[int, str] = {
    # Plain words (fresh-eyes UI review, 2026-12-08): "preflight", "PTT release" and "the rigctl line" meant nothing to
    # an operator whose rig may be transmitting.
    EXIT_PREFLIGHT: ("Not started — nothing was sent: the rig's mode, its cable or a setting needs fixing (the "
                     "activity list says which), then Start station."),
    EXIT_PTT_UNVERIFIED: ("Transmitter may still be keyed — switch the radio to receive now, on its front panel; the "
                          "station could not confirm it let go."),
    EXIT_WATCHDOG: ("Transmission cut off — it ran too long. Check the transmitter, then Start station again."),
    EXIT_AUDIO: ("Stopped — the sound card stopped answering (a screen lock or the audio service). Restart the "
                 "computer's audio (macOS: sudo killall coreaudiod) or replug the radio's USB cable, then Start "
                 "station."),
}


@dataclass(frozen=True)
class StopResult:
    """What Stop achieved, in the operator's terms.

    ``clean``        the station exited on SIGINT — its ``_safe_off`` ran, PTT is released.
    ``terminated``   it exited on SIGTERM (or on an operator-confirmed force-kill); the
                     teardown may not have finished, so the radio's state is unknown.
    ``unresponsive`` it is *still running*. No further signal was sent.
    """

    outcome: str            # "clean" | "terminated" | "unresponsive"
    rc: int | None
    detail: str


class ProcRunner:
    """Spawn argv, pump merged stdout/stderr lines to a callback, stop politely.

    ``stop()`` escalates SIGINT → SIGTERM and then **stops**: SIGINT first because the
    station's handler runs PTT-off on it, and no third step because SIGKILL on a station
    that may be keyed is the hazard, not the remedy (todo 0.3).
    """

    def __init__(self, argv: list[str], cwd: str | Path,
                 on_line: Callable[[str], None],
                 on_exit: Callable[[int], None] | None = None,
                 env: dict[str, str] | None = None, out_path: str | Path | None = None,
                 pass_fds: tuple[int, ...] = ()):
        self.argv = [str(a) for a in argv]
        self.cwd = str(cwd)
        self.on_line = on_line
        self.on_exit = on_exit
        # Option C (owner 2026-12-11, `prd_station_detach_2026-12-11.md`): with ``out_path`` the process runs in its
        # own session with its output in that file, so a console that dies leaves it running (a pipe to a dead
        # console was the likely way a station followed its console, `ui_crash_a6_2026-12-11.md`).
        self.out_path = Path(out_path) if out_path is not None else None
        self.pass_fds = tuple(pass_fds)
        # Extra environment for the child, over the inherited one. The operator UI passes the
        # station config it just showed the operator (FRACTOR_ANTENNA_BAND etc.), so the
        # station judges the configuration on screen rather than a stale shell variable.
        self.env = dict(env or {})
        self._proc: subprocess.Popen | None = None
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        if self.running:
            raise RuntimeError("already running")
        if self.out_path is not None:
            self.out_path.parent.mkdir(parents=True, exist_ok=True)
            offset = self.out_path.stat().st_size if self.out_path.exists() else 0
            with open(self.out_path, "ab") as fh:
                self._proc = subprocess.Popen(
                    self.argv, cwd=self.cwd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    start_new_session=True, pass_fds=self.pass_fds,
                    env={**os.environ, **self.env, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
                         "MKL_NUM_THREADS": "1", "PYTHONUNBUFFERED": "1"})
            t = threading.Thread(target=self._pump_file, args=(offset,), daemon=True)
            t.start()
            self._threads = [t]
            return
        self._proc = subprocess.Popen(
            self.argv, cwd=self.cwd, text=True, bufsize=1,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env={**os.environ, **self.env,
                 # sweeps must not fight their own BLAS pool (CLAUDE.md measurement discipline)
                 "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
                 "MKL_NUM_THREADS": "1", "PYTHONUNBUFFERED": "1"})
        t = threading.Thread(target=self._pump, daemon=True)
        t.start()
        self._threads = [t]

    def _pump(self) -> None:
        assert self._proc and self._proc.stdout
        for line in self._proc.stdout:
            self._emit_line(line.rstrip("\n"))
        rc = self._proc.wait()
        self.on_line(f"[process exited rc={rc}]")
        if self.on_exit:
            self.on_exit(rc)

    def attach(self, pid: int, offset: int = 0) -> None:
        """Follow a process this console did not start (option C: a station a dead console left running), by pid,
        its output read from ``out_path`` from ``offset``."""
        if self.running:
            raise RuntimeError("already running")
        assert self.out_path is not None, "attaching needs the process's output file"
        self._proc = _PidProc(int(pid))
        t = threading.Thread(target=self._pump_file, args=(int(offset),), daemon=True)
        t.start()
        self._threads = [t]

    def _pump_file(self, offset: int) -> None:
        """The file-backed ``_pump``: lines as they are appended, the rest once the process is gone."""
        assert self.out_path is not None and self._proc is not None
        while not self.out_path.exists() and self.running:
            time.sleep(0.1)
        part = ""
        if self.out_path.exists():
            with open(self.out_path, encoding="utf-8", errors="replace") as fh:
                fh.seek(offset)
                while True:
                    chunk = fh.readline()
                    if chunk:
                        part += chunk
                        if part.endswith("\n"):
                            self._emit_line(part.rstrip("\n"))
                            part = ""
                        continue
                    if self.running:
                        time.sleep(0.05)
                        continue
                    for line in (part + fh.read()).splitlines():
                        self._emit_line(line)
                    break
        rc = self._proc.wait()
        self.on_line(f"[process exited rc={rc}]")
        if self.on_exit:
            self.on_exit(rc)

    def _emit_line(self, line: str) -> None:
        """One merged stdout/stderr line. Subclasses read it before the UI does."""
        self.on_line(line)

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def returncode(self) -> int | None:
        return self._proc.poll() if self._proc else None

    def _recovery_lines(self) -> list[str]:
        """The manual un-key routes, printed the moment SIGTERM is sent so the operator can
        act *during* the wait rather than after it. Both routes are named: the daemon may
        still be answering (it outlives the station — ``start_new_session=True``), and if it
        is not, the serial device is free for a direct rigctl. See build_spec D-3 rule 4.

        The model comes from argv only: the station's announcement carries pid, port,
        device and ptt_type and nothing else (``_RIG_ANNOUNCE``), so the old
        ``info.get("rig_model")`` was a key nothing ever sets — dead code on a safety
        path, which is worse than no code because it reads as a fallback that exists."""
        info = getattr(self, "rig_info", {}) or {}
        port = info.get("daemon_port", 4532)
        device = info.get("rig_device") or self._argv_value("--rig-port") or "<device>"
        model = self._argv_value("--rig-model") or "<model>"
        return [f"[stop]   if the transmitter is still keyed:  "
                f"rigctl -m 2 -r localhost:{port} T 0",
                f"[stop]   or:  rigctl -m {model} -r {device} T 0   "
                f"or use the front panel / power switch"]

    def _argv_value(self, flag: str) -> str | None:
        if flag in self.argv:
            i = self.argv.index(flag)
            if i + 1 < len(self.argv):
                return self.argv[i + 1]
        return None

    def stop(self) -> StopResult:
        """SIGINT (the station's PTT-safe teardown), then SIGTERM, then leave it alive.

        Never signals past SIGTERM: a station that has not exited may be mid-``_safe_off``
        with the transmitter keyed, and SIGKILL removes the only handler that can un-key it
        (engineering review 2026-09-05 R2). ``force_kill`` is the operator's separate call.
        """
        if not self.running:
            rc = self.returncode
            return StopResult("clean", rc, f"already exited rc={rc}")
        assert self._proc
        pid = self._proc.pid

        self.on_line(f"[stop] SIGINT sent — waiting {SIGINT_GRACE_S:.1f} s for the station's "
                     f"_safe_off (PTT-off, verify, release)")
        rc = self._signal_and_wait(signal.SIGINT, SIGINT_GRACE_S)
        if rc is not None:
            self.on_line(f"[stop] station exited cleanly rc={rc}")
            return StopResult("clean", rc, f"exited on SIGINT rc={rc}")

        self.on_line(f"[stop] no exit; SIGTERM sent — waiting {SIGTERM_GRACE_S:.1f} s")
        for line in self._recovery_lines():
            self.on_line(line)
        rc = self._signal_and_wait(signal.SIGTERM, SIGTERM_GRACE_S)
        if rc is not None:
            self.on_line(f"[stop] station terminated rc={rc}")
            return StopResult("terminated", rc, f"exited on SIGTERM rc={rc}")

        self.on_line(f"[stop] STATION UNRESPONSIVE (pid {pid}). No further signal sent — the "
                     f"station process still holds the sound card and the rig port. Use "
                     f"Force-kill only after un-keying the radio.")
        return StopResult("unresponsive", None,
                          f"pid {pid} ignored SIGINT and SIGTERM; still running")

    def _signal_and_wait(self, sig: int, grace: float) -> int | None:
        """Send `sig`, wait up to `grace`. Returns the exit code, or None if still alive."""
        assert self._proc
        try:
            self._proc.send_signal(sig)
        except ProcessLookupError:
            return self._proc.poll()
        try:
            return self._proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            return None

    def force_kill(self, confirmed: bool) -> StopResult:
        """SIGKILL — the only one in this module, and only on an explicit operator decision.

        A SIGKILLed station cannot un-key the radio, so the hazard text prints first, every
        time. Afterwards the announced rigctld is SIGTERMed (build_spec D-3 rule 5): the
        daemon is detached (``start_new_session=True``), so nothing else reaps it, and an
        orphan holding the serial port makes both the operator's own recovery command and
        the next Start fail — the latter inside ``HamlibRig.start`` with a misleading
        "rigctld exited on start".
        """
        if not confirmed:
            return StopResult("unresponsive", self.returncode,
                              "force-kill refused: it needs an explicit operator "
                              "confirmation, after the radio is verified un-keyed")
        if not self.running:
            rc = self.returncode
            return StopResult("clean", rc, f"already exited rc={rc}")
        assert self._proc
        pid = self._proc.pid
        self.on_line(f"[force-kill] SIGKILL to pid {pid} — THE RADIO MAY STILL BE KEYED; "
                     f"the station cannot run its PTT-off teardown after this.")
        for line in self._recovery_lines():
            self.on_line(line)
        self._proc.kill()
        try:
            rc = self._proc.wait(timeout=SIGTERM_GRACE_S)
        except subprocess.TimeoutExpired:
            rc = None
        self._kill_announced_daemon()
        return StopResult("terminated", rc, f"pid {pid} force-killed rc={rc}")

    def _kill_announced_daemon(self) -> None:
        info = getattr(self, "rig_info", {}) or {}
        pid = info.get("daemon_pid")
        if not pid:
            self.on_line("[force-kill] no rigctld pid was announced — if one is running it "
                         "still holds the serial port; check with `pgrep rigctld`.")
            return
        try:
            os.kill(int(pid), signal.SIGTERM)
        except (OSError, ValueError) as exc:
            self.on_line(f"[force-kill] rigctld pid {pid}: {exc}")
        else:
            self.on_line(f"[force-kill] SIGTERM to the announced rigctld pid {pid} "
                         f"(it is detached; the station's death does not reap it)")


class _PidProc:
    """The `subprocess.Popen` surface `ProcRunner` uses, for a process this console did not start (option C reattach):
    followed by pid. Its exit code is not this process's to read, so an exit reads as 0."""

    def __init__(self, pid: int):
        self.pid = pid
        self._rc: int | None = None

    def poll(self) -> int | None:
        if self._rc is None:
            try:
                os.kill(self.pid, 0)
            except ProcessLookupError:
                self._rc = 0
            except PermissionError:
                pass
        return self._rc

    def wait(self, timeout: float | None = None) -> int:
        t_end = None if timeout is None else time.monotonic() + timeout
        while self.poll() is None:
            if t_end is not None and time.monotonic() > t_end:
                raise subprocess.TimeoutExpired(f"pid {self.pid}", timeout)
            time.sleep(0.1)
        return self._rc

    def send_signal(self, sig: int) -> None:
        os.kill(self.pid, sig)

    def kill(self) -> None:
        os.kill(self.pid, signal.SIGKILL)


# The station's one-line announcement of the rigctld it started, e.g.
#   rigctld pid=4242 tcp=4532 device=/dev/cu.usbserial-0001 ptt_type=RTS
_RIG_ANNOUNCE = re.compile(
    r"^rigctld\s+pid=(?P<pid>\d+)\s+tcp=(?P<port>\d+)\s+"
    r"device=(?P<device>\S+)\s+ptt_type=(?P<ptt>\S+)")


#: How long a console waits for its station's API to answer as that station before it reads the session log instead
#: (a port another program holds leaves the station without an API, `station_v0_03._start_station_api`). The station
#: brings its API up before it writes its first record, so a wait this long is a station that has none.
API_WAIT_S = 15.0


class StationProcess(ProcRunner):
    """ProcRunner + a tail thread on the station's ``--log`` JSONL telemetry.

    The log file appears when SessionLog writes its first record, so the tail
    polls for existence, then follows appends. Parsed records go to
    ``on_event``; unparseable lines are surfaced raw rather than dropped.

    It also captures the station's announced rigctld address into ``rig_info``. The
    daemon is spawned with ``start_new_session=True`` (``radio/hardware.py``), so it is
    *detached*: no signal to the station reaps it. Without its pid and port, a force-kill
    orphans a daemon that holds the serial port — which blocks both the operator's manual
    `rigctl … T 0` and the next Start. Both channels are parsed (stdout line and the
    ``start`` JSONL record); whichever arrives first wins.
    """

    def __init__(self, argv: list[str], cwd: str | Path, log_path: str | Path,
                 on_line: Callable[[str], None],
                 on_event: Callable[[dict], None],
                 on_exit: Callable[[int], None] | None = None,
                 env: dict[str, str] | None = None, out_path: str | Path | None = None,
                 pass_fds: tuple[int, ...] = (), api_port: int | None = None):
        super().__init__(argv, cwd, on_line, on_exit, env=env, out_path=out_path, pass_fds=pass_fds)
        self.log_path = Path(log_path)
        self.on_event = on_event
        self.rig_info: dict = {}
        # UI review A1 (owner 2026-12-12, "API with replay"): with ``api_port`` the records come from the station's API,
        # ``watch`` from the last offset seen (a dropped connection resumes there), and ``on_event`` is called as
        # ``on_event(rec, off)`` with each record's end offset in the log. The file is read only when the API does not
        # answer as this station (`API_WAIT_S`) and for what the station wrote after its API closed, at its exit.
        self.api_port = int(api_port) if api_port is not None else None
        self.log_off = 0                 # the end offset of the last record delivered
        self.via_api = False             # the last record came through the API (instrument; tests)

    def note_line(self, line: str) -> dict:
        """Parse the stdout announcement. Returns ``rig_info`` (unchanged on a miss)."""
        m = _RIG_ANNOUNCE.match(line.strip())
        if m and not self.rig_info:
            self.rig_info = {"daemon_pid": int(m["pid"]), "daemon_port": int(m["port"]),
                             "rig_device": m["device"], "ptt_type": m["ptt"]}
        return self.rig_info

    def note_event(self, rec: dict) -> dict:
        """Parse the same fields off the ``start`` JSONL record."""
        if not self.rig_info and rec.get("daemon_pid"):
            self.rig_info = {"daemon_pid": int(rec["daemon_pid"]),
                             "daemon_port": int(rec.get("daemon_port") or 0),
                             "rig_device": rec.get("rig_device", ""),
                             "ptt_type": rec.get("ptt_type", "")}
        return self.rig_info

    def _emit_line(self, line: str) -> None:
        self.note_line(line)
        self.on_line(line)

    def start(self) -> None:
        super().start()
        t = threading.Thread(target=self._follow, daemon=True)
        t.start()
        self._threads.append(t)

    def attach(self, pid: int, offset: int = 0, log_offset: int = 0) -> None:
        """Follow a running station (option C reattach): its output from ``offset``, its log from ``log_offset`` (0
        replays the whole log through ``on_event``, as the API's ``watch since`` sends it)."""
        super().attach(pid, offset)
        t = threading.Thread(target=self._follow, args=(int(log_offset),), daemon=True)
        t.start()
        self._threads.append(t)

    def _deliver(self, rec: dict, off: int | None) -> None:
        trace = os.environ.get("FRACTOR_UI_TRACE")      # instrument: when the UI read each record
        if trace:
            with open(trace, "a") as tf:
                tf.write(f"{time.time():.3f} {rec.get('event')} {rec.get('n')} {rec.get('t')}\n")
        self.note_event(rec)
        if self.api_port is None:
            self.on_event(rec)
        else:
            self.on_event(rec, off)

    def _follow(self, offset: int = 0) -> None:
        """The records, from ``offset``: through the API when it has a port, else the file tail."""
        self.log_off = int(offset)
        if self.api_port is not None:
            self._follow_api()
            if not self.running:
                self._tail(self.log_off, drain=True)    # what the station wrote after its API closed
                return
        self._tail(self.log_off)

    def _follow_api(self) -> None:
        """``watch since`` the last offset, re-made whenever the connection drops, while the station runs. Returns when
        the process is gone, or when the log exists and nothing has answered as this station for `API_WAIT_S` (the
        caller tails the file). The clock starts at the log's first record, not the process's start: the station
        brings its API up before it writes one, however long its imports take."""
        import socket  # noqa: PLC0415
        silent_since: float | None = None
        while self.running:
            pid = getattr(self._proc, "pid", None)
            answered = False
            try:
                with socket.create_connection(("127.0.0.1", self.api_port), timeout=2.0) as sk:
                    sk.settimeout(0.5)
                    t_conn = time.monotonic()
                    buf = b""
                    hello_seen = False
                    while True:
                        while b"\n" not in buf:
                            try:
                                chunk = sk.recv(65536)
                            except (socket.timeout, TimeoutError):
                                if not self.running:
                                    raise OSError("the station is gone") from None
                                if not hello_seen and time.monotonic() - t_conn > 2.0:
                                    raise OSError("no hello") from None
                                continue
                            if not chunk:
                                raise OSError("the API closed the connection")
                            buf += chunk
                        raw, buf = buf.split(b"\n", 1)
                        try:
                            msg = json.loads(raw)
                        except ValueError:
                            continue
                        if not hello_seen:
                            state = msg.get("state") if msg.get("type") == "hello" else None
                            if not isinstance(state, dict) or (pid is not None and state.get("pid") not in (None, pid)):
                                raise OSError("not this station's API")
                            hello_seen = True
                            sk.sendall(json.dumps({"cmd": "watch", "id": "follow", "since": self.log_off}).encode()
                                       + b"\n")
                            continue
                        if msg.get("type") == "reply" and msg.get("reply") == "follow":
                            if not msg.get("ok"):
                                raise OSError(str(msg.get("error")))   # no log yet: the station has written nothing
                            answered, silent_since = True, None
                            continue
                        off = msg.get("off")
                        if msg.get("type") != "event" or off is None or not isinstance(msg.get("rec"), dict):
                            continue                    # the daemon's own events (audio, command results)
                        if off <= self.log_off:
                            continue
                        self.log_off = int(off)
                        self.via_api = True
                        self._deliver(msg["rec"], self.log_off)
            except (OSError, ValueError):
                pass
            if not self.running:
                return
            if not answered and silent_since is None and self.log_path.exists():
                silent_since = time.monotonic()
            if silent_since is not None and time.monotonic() - silent_since > API_WAIT_S:
                self.on_line(f"[station API on port {self.api_port} not answering; reading the session log]")
                return
            time.sleep(0.2)

    def _tail(self, offset: int = 0, drain: bool = False) -> None:
        # wait for the file, but give up once the process is gone and the tail is drained
        while not self.log_path.exists():
            if not self.running:
                return
            time.sleep(0.2)
        with open(self.log_path, "rb") as fh:
            fh.seek(offset)
            pos, part = offset, b""
            while True:
                line = fh.readline()
                if line:
                    part += line
                    if not part.endswith(b"\n") and (self.running and not drain):
                        continue                   # a record still being written
                    line, part = part, b""
                    pos += len(line)
                    self.log_off = pos
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        self.on_line(f"[log?] {line.decode('utf-8', 'replace').rstrip()}")
                        continue
                    self._deliver(rec, pos)
                elif self.running and not drain:
                    time.sleep(0.05)       # 0.2 s added up to the UI's ~1.4 s lag behind the station (bench 2026-12-06)
                else:
                    return


def format_event(rec: dict) -> str:
    """One JSONL telemetry record → one compact feed line.

    Session meta (callsign/tag/watts/...) rides every record by design; strip
    it here so the feed shows what *changed* this event.
    """
    meta = {"callsign", "tag", "watts", "distance_m", "role", "pinned", "t2",
            "chase", "doppler_declared", "t", "event"}
    t, event = rec.get("t", "?"), rec.get("event", "?")
    rest = " ".join(f"{k}={v}" for k, v in rec.items() if k not in meta)
    return f"[{t:>8}s] {event:<12} {rest}".rstrip()
