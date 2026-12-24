"""The always-on station, supervised: start it, reduce its telemetry, file what its contacts produce.

The operator view is a renderer over this object; everything that decides something lives
here so it is testable without a browser, a radio or a station (`test_session_ctl.py` drives
it with a fake process). Three responsibilities:

1. **Start** — refuse if a station is already running here, if the UI's station lock is held
   by another UI on this machine, or if a ``rigctld`` is already holding the configured rig
   port (an orphaned daemon makes a station key with no RF, or wedge CAT; the bench has
   lost sessions to it). Then build the daemon's argv and launch the supervised station.
2. **Reduce** — feed every JSONL record and stdout line to :class:`contact.ContactReducer`.
3. **File** — a sent message is written to the Sent folder before the call and gets its outcome
   when its ``session`` record arrives (or "not completed" if the station exits first); the daemon
   files received mail itself (``--inbox``) and the UI picks up the sidecars that are new.

**Detach (option C, owner 2026-12-11, `prd_station_detach_2026-12-11.md`).** The station runs in its own session with
its output in a file beside its log and holds the station lock with the console, so a console that dies leaves it
running; the console's presence is one API connection that sent ``attach`` (:class:`_ConsoleLink`), and the daemon
(``--console``) answers calls only while one is attached. A console that starts beside a running station reattaches
(``station.json`` names it; the API's ``hello`` confirms its pid) instead of starting a second.

The per-contact initiator/responder launch and Pat mode's separate TNC were retired by deletion
when the always-on station replaced them (owner 2026-12-06; UI review A3).

Stop and Force-kill are :class:`procs.StationProcess`'s, unchanged: SIGINT → SIGTERM → stop
and say so, never SIGKILL a possibly-keyed station except on an explicit, confirmed press.
"""
from __future__ import annotations

import datetime as _dt
import fcntl
import json
import os
import shlex
import socket
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

import datadir
import inbox
from config_store import StationConfig, station_env
from contact import ContactReducer
from procs import StationProcess, StopResult
from station_cmd import STATION_API_PORT, TNC_PORT, check_payload, check_target, config_problems, daemon_argv

REPO = Path(__file__).resolve().parents[2]


#: The running station a console started, for the next console to reattach to (option C): pid, log, output, API port.
STATION_STATE = "station.json"


def api_hello(port: int, timeout_s: float = 2.0) -> dict | None:
    """The station API's ``hello`` state on ``port``, or None when nothing answers as a station."""
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout_s) as sk:
            sk.settimeout(timeout_s)
            buf = b""
            while b"\n" not in buf:
                chunk = sk.recv(65536)
                if not chunk:
                    return None
                buf += chunk
        msg = json.loads(buf.split(b"\n", 1)[0])
    except (OSError, ValueError):
        return None
    return msg.get("state") if isinstance(msg, dict) and msg.get("type") == "hello" else None


class _ConsoleLink:
    """The console's presence at its station (option C): one API connection that sent ``attach``, held while the
    station runs and re-made if it drops. A console that dies closes it with the process, and its daemon then stops
    answering calls once the contact in progress ends."""

    def __init__(self, port: int, alive):
        self.port, self._alive = int(port), alive
        self.attached = False
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, name="console-link", daemon=True)

    def start(self) -> "_ConsoleLink":
        self._t.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set() and self._alive():
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=2.0) as sk:
                    sk.sendall(b'{"cmd": "attach", "id": 0}\n')
                    sk.settimeout(0.5)
                    self.attached = True
                    while not self._stop.is_set() and self._alive():
                        try:
                            if not sk.recv(65536):
                                break
                        except socket.timeout:
                            continue
            except OSError:
                pass
            self.attached = False
            self._stop.wait(0.5)


class StartRefused(RuntimeError):
    pass


def rigctld_holding(port: str, ps_output: str | None = None) -> list[str]:
    """Running ``rigctld`` processes whose command line names ``port``. ``ps_output`` is for
    tests; otherwise ``ps`` is read. Any failure to read the process table returns []."""
    if not port.strip():
        return []
    if ps_output is None:
        try:
            ps_output = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True,
                                       text=True, timeout=5).stdout
        except Exception:  # noqa: BLE001 - best effort; the station's own start still guards
            return []
    hits = []
    for line in ps_output.splitlines():
        cmd = line.strip()
        if "rigctld" in cmd and port in cmd.split():
            hits.append(cmd[:160])
    return hits


class _Lock:
    """An flock on ``<data>/station.lock`` held for the life of one station process, so two
    operator UIs on one machine cannot both key the same rig."""

    def __init__(self, path: Path):
        self.path = path
        self.fh = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        fh.seek(0)
        fh.truncate()
        fh.write(f"{os.getpid()}\n")
        fh.flush()
        self.fh = fh
        return True

    def release(self) -> None:
        if self.fh is not None:
            try:
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
            finally:
                self.fh.close()
                self.fh = None


#: A gap this long between what the wall clock and the monotonic clock advanced is the computer sleeping.
SLEEP_GAP_S = 30.0
#: How long the Listening line says the computer slept, after it wakes.
SLEEP_NOTE_S = 1800.0


class SleepWatch:
    """Did the computer sleep since the last look? (UI review U12, 2026-12-06: a sleeping computer silently stops a
    listening station, and nothing said so.)

    The monotonic clock stops while macOS or Linux sleeps (``mach_absolute_time``; ``CLOCK_MONOTONIC`` excludes
    suspend) and the wall clock does not, so the difference of what each advanced between two looks is the time spent
    asleep. It accumulates whenever the looks happen, so a page that only ticks while it is open still sees a sleep
    that happened while it was closed. A wall-clock step (NTP, a time-zone change) reads the same way; the threshold
    keeps the small ones out."""

    def __init__(self, wall=time.time, mono=time.monotonic):
        self._wall, self._mono = wall, mono
        self._w, self._m = wall(), mono()
        self.last: tuple[float, float] | None = None      # (the wall time it woke, seconds asleep)

    def check(self) -> float | None:
        """Seconds asleep since the last look, if at least :data:`SLEEP_GAP_S`; else None."""
        w, m = self._wall(), self._mono()
        gap = (w - self._w) - (m - self._m)
        self._w, self._m = w, m
        if gap < SLEEP_GAP_S:
            return None
        self.last = (w, gap)
        return gap


def _span(s: float) -> str:
    return f"{s / 60:.0f} min" if s < 5400 else f"{s / 3600:.1f} h"


def refusal_text(line: str) -> str:
    """The station's own sentence when it refuses to run, else "" (UI review U5: the console said "stopped with an
    error (exit 2)" while the station had printed why). Every refusal the station exits on prints one ``*** ... ***``
    line to stderr; three of them (no callsign, no rig port, a calibration that needs an ALC meter) log no event, and
    neither does an option the station's parser rejects (argparse's ``prog: error: ...``). Shown, never parsed for
    state: the contact's phase stays event-driven (§4.1)."""
    s = line.strip()
    if s.startswith("***"):
        return s.strip("*").strip()
    if ": error: " in s:
        return "the station rejected an option: " + s.split(": error: ", 1)[1].strip()
    return ""


class SessionController:
    def __init__(self, process_factory=StationProcess, ps_reader=None, sleep_watch: SleepWatch | None = None,
                 attach_api: bool | None = None):
        self._factory = process_factory
        # option C's API presence and reattach: on for the real station; a test's stand-in opts in, so a fake never
        # attaches to a real station's port on the test's machine
        self.attach_api = (process_factory is StationProcess) if attach_api is None else bool(attach_api)
        self._link: _ConsoleLink | None = None
        self.reattached = False
        self.api_port = STATION_API_PORT     # the station API this console starts its station on and attaches to
        self._ps_reader = ps_reader
        self.proc = None
        self.reducer: ContactReducer | None = None
        self.last_refusal = ""       # the station's own words for its last refusal (display only; refusal_text)
        self.feed: deque[str] = deque(maxlen=5000)
        self.notices: deque[tuple[str, str]] = deque(maxlen=50)   # (kind, text) for toasts
        self.argv: list[str] = []
        self.log_path: Path | None = None
        self.exit_rc: int | None = None
        self.stopped_by_operator = False
        self._mu = threading.RLock()
        self._lock = _Lock(datadir.root() / "station.lock")
        # filing state
        self._role = ""
        self._sent: inbox.Message | None = None
        self._inbox_dir: Path | None = None
        self._seen_sidecars: set[str] = set()
        self.filed: list[inbox.Message] = []
        self.station_up = False          # the always-on station has its capture open (its `rx_mode` record)
        self.sleep_watch = sleep_watch or SleepWatch()

    def check_sleep(self) -> None:
        """Look for a sleep since the last look (any page's tick calls this); while a station runs, say what it cost."""
        gap = self.sleep_watch.check()
        if gap is not None and self.running:
            self.notices.append(("warning", f"The computer slept for {_span(gap)}: the station heard nothing and "
                                            "answered no calls in that time"))

    def sleep_note(self, now: float | None = None) -> str:
        """The Listening line's note for :data:`SLEEP_NOTE_S` after a wake, else ""."""
        last = self.sleep_watch.last
        now = time.time() if now is None else now
        if last is None or now - last[0] > SLEEP_NOTE_S:
            return ""
        return f"the computer slept {_span(last[1])}, woke {time.strftime('%H:%M', time.localtime(last[0]))}"

    # ------------------------------------------------------------------ state
    @property
    def running(self) -> bool:
        return bool(self.proc and self.proc.running)

    @property
    def view(self):
        return self.reducer.view if self.reducer else None

    # ------------------------------------------------------------------ start
    def start_daemon(self, cfg: StationConfig, *, answering: bool = True,
                     extra: list[str] | None = None) -> list[str]:
        """The always-on station (owner 2026-12-06, the WSJT-X model): the TNC daemon, started with the UI and kept
        running; it listens the moment it is up, answers calls when ``answering``, and the console sends through its
        API. Its sessions append to one log, and the reducer opens a contact per session, as Pat mode does."""
        self._answering = bool(answering)
        return self.start(cfg, extra=extra)

    # ---- the always-on station's commands (its API; `station_client.command`) ----------------------------------
    def _cmd(self, cmd: str, **fields) -> dict:
        fn = getattr(self, "command_fn", None)
        if fn is None:
            from station_client import command  # noqa: PLC0415
            return command(cmd, port=self.api_port, **fields)
        return fn(cmd, **fields)

    @property
    def is_daemon(self) -> bool:
        return self._role == "station" and self.running

    def send(self, target: str, data: bytes, *, source_name: str = "") -> dict:
        """Send a message from the always-on station: filed in Sent now, finished when its session ends."""
        if not self.is_daemon:
            return {"ok": False, "error": "the station is not running"}
        data, tgt = check_payload(data), check_target(target)
        if not tgt:
            return {"ok": False, "error": "a call needs the partner's callsign"}
        if self._sent is not None:
            return {"ok": False, "error": "a message is already being sent"}
        try:
            offset = self.log_path.stat().st_size if self.log_path is not None else None
        except OSError:
            offset = 0
        sent = inbox.begin_sent(datadir.path("sent"), data, session_id=None, peer=tgt, source_name=source_name,
                                log_path=str(self.log_path), log_offset=offset)
        import base64  # noqa: PLC0415
        if self.reducer is not None:
            self.reducer.next_target = tgt
        r = self._cmd("call", target=tgt, b64=base64.b64encode(data).decode())
        if r.get("ok"):
            self._sent = sent
        else:
            self.filed.append(inbox.finish_sent(sent, outcome="not started", session_rec=None))
        return r

    def set_answering(self, on: bool) -> dict:
        self._answering = bool(on)
        return self._cmd("listen", on=bool(on)) if self.is_daemon else {"ok": True}

    def cancel(self) -> dict:
        """End the contact in progress; the station keeps listening (and answering, if it was)."""
        r = self._cmd("stop")
        if getattr(self, "_answering", True):
            self._cmd("listen", on=True)
        return r

    def station_check(self) -> dict:
        return self._cmd("check")

    def station_ptt_test(self, seconds: float = 0.5) -> dict:
        return self._cmd("ptt_test", seconds=float(seconds))

    def station_calibrate(self) -> dict:
        return self._cmd("calibrate")

    def station_tune(self, hz: float) -> dict:
        """One CAT "set to" through the station that holds the rig (owner 2026-12-06), between contacts."""
        return self._cmd("tune", hz=float(hz))

    def start(self, cfg: StationConfig, *, extra: list[str] | None = None,
              tnc_port: int = TNC_PORT) -> list[str]:
        with self._mu:
            if self.running:
                raise StartRefused("a station is already running")
            if self.attach_api:
                found = self._find_detached()
                if found is not None:
                    return self._reattach(found)
            probs = config_problems(cfg)
            if probs:
                raise StartRefused("; ".join(probs))
            port = cfg.rig_port if cfg.ptt_method != "vox" else ""
            held = rigctld_holding(port, self._ps_reader() if self._ps_reader else None)
            if held:
                raise StartRefused(
                    f"a rigctld is already holding {port} (another station, or an orphan "
                    f"left by one). Stop that station, or end the orphan, before starting: "
                    f"{held[0]}")
            if not self._lock.acquire():
                raise StartRefused("a station is already running on this machine (another console's, or one a "
                                   "console left running that did not answer as a station); stop it first")
            try:
                ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                self.log_path = datadir.path("sessions") / f"session_{ts}_station.jsonl"
                self._sent = None
                # a record a console that stopped mid-contact left open (A6): its station went with it
                self.filed.extend(inbox.close_stale_sent(datadir.path("sent")))
                self._inbox_dir = (Path(cfg.inbox).expanduser() if cfg.inbox.strip()
                                   else datadir.path("inbox"))
                self._seen_sidecars = {p.name for p in self._inbox_dir.glob("*.json")} \
                    if self._inbox_dir.is_dir() else set()
                self.argv = daemon_argv(cfg, log_path=self.log_path, inbox_dir=self._inbox_dir,
                                        drive_table=datadir.root() / "drive.json",
                                        answering=getattr(self, "_answering", True), port=tnc_port,
                                        api_port=self.api_port, console=self.attach_api, extra=extra)
                self.feed.clear()
                self.feed.append("$ " + " ".join(shlex.quote(a) for a in self.argv))
                self.reducer = ContactReducer(role="tnc")
                self.exit_rc = None
                self.last_refusal = ""
                self.station_up = False
                self.stopped_by_operator = False
                self._role = "station"
                self.reattached = False
                kw = {}
                if self.attach_api:
                    kw = {"out_path": self.log_path.with_suffix(".out"), "pass_fds": (self._lock.fh.fileno(),),
                          "api_port": self.api_port}
                self.proc = self._factory(self.argv, REPO, self.log_path,
                                          on_line=self._on_line, on_event=self._on_event,
                                          on_exit=self._on_exit, env=station_env(cfg), **kw)
                self.proc.start()
                if self.attach_api:
                    self._write_state()
                    self._link = _ConsoleLink(self.api_port, lambda: self.running).start()
            except BaseException:
                if self._sent is not None:       # written, never handed to a running station
                    inbox.finish_sent(self._sent, outcome="not started", session_rec=None)
                    self._sent = None
                self._lock.release()
                raise
            return self.argv

    # ------------------------------------------------------------------ detach and reattach (option C)
    def _write_state(self) -> None:
        st = {"pid": self.proc._proc.pid, "log": str(self.log_path), "out": str(self.log_path.with_suffix(".out")),
              "api_port": self.api_port, "argv": self.argv,
              "inbox": str(self._inbox_dir) if self._inbox_dir is not None else "", "started": time.time()}
        tmp = datadir.root() / (STATION_STATE + ".tmp")
        tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
        tmp.replace(datadir.root() / STATION_STATE)

    def _find_detached(self) -> dict | None:
        """The station a console that is gone left running, if it is still there: ``station.json``'s pid alive and
        its API's ``hello`` naming the same pid."""
        try:
            st = json.loads((datadir.root() / STATION_STATE).read_text(encoding="utf-8"))
            pid = int(st["pid"])
            os.kill(pid, 0)
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if int(st.get("api_port") or 0) != self.api_port:
            return None
        hello = api_hello(self.api_port)
        if not hello or hello.get("pid") != pid:
            return None
        return st

    def _reattach(self, st: dict) -> list[str]:
        """Follow a running station this console did not start: its log replayed into a fresh reducer from the start
        (the API's ``watch since`` 0, UI review A1; nothing re-filed), the message a dead console was sending adopted
        and finished from the first ``session`` record after it, then followed live, and this console attached
        through the API."""
        self.log_path = Path(st["log"])
        self._inbox_dir = Path(st["inbox"]) if st.get("inbox") else datadir.path("inbox")
        self._seen_sidecars = {p.name for p in self._inbox_dir.glob("*.json")} if self._inbox_dir.is_dir() else set()
        self.argv = list(st.get("argv") or [])
        self.feed.clear()
        self.feed.append(f"[reattached to the running station, pid {st['pid']}]")
        self.reducer = ContactReducer(role="tnc")
        self.exit_rc = None
        self.last_refusal = ""
        self.station_up = False
        self.stopped_by_operator = False
        self._role = "station"
        self.reattached = True
        self._sent = None
        open_sent = [m for m in inbox.list_messages(datadir.path("sent"))
                     if m.meta.get("outcome") == "in progress" and m.meta.get("session_log") == str(self.log_path)]
        if open_sent:
            self._sent = open_sent[0]
        self.proc = self._factory(self.argv, REPO, self.log_path, on_line=self._on_line, on_event=self._on_event,
                                  on_exit=self._on_exit, env={}, out_path=Path(st["out"]), api_port=self.api_port)
        out = Path(st["out"])
        self.proc.attach(int(st["pid"]), offset=out.stat().st_size if out.exists() else 0, log_offset=0)
        self._link = _ConsoleLink(self.api_port, lambda: self.running).start()
        return self.argv

    # ------------------------------------------------------------------ callbacks (threads)
    def _on_line(self, line: str) -> None:
        self.feed.append(line)
        said = refusal_text(line)
        if said:
            self.last_refusal = said
        with self._mu:
            if self.reducer:
                self.reducer.on_line(line)

    def _on_event(self, rec: dict, off: int | None = None) -> None:
        """One session-log record; ``off`` its end offset in the log, when the process knows it (the API's events)."""
        if rec.get("event") == "rx_mode":
            self.station_up = True
        with self._mu:
            if self.reducer:
                self.reducer.on_event(rec)
            if rec.get("event") == "session":
                # a message is finished only by a session that ended after it was sent: a replay, or a record still in
                # flight when Send was pressed, carries an earlier session's outcome
                sent_at = int(self._sent.meta.get("session_log_offset") or 0) if self._sent is not None else 0
                self._file(rec if off is None or off > sent_at else None)

    def _on_exit(self, rc: int) -> None:
        if self._link is not None:
            self._link.stop()
        try:
            st = datadir.root() / STATION_STATE
            if self.proc is not None and json.loads(st.read_text(encoding="utf-8")).get("pid") == self.proc._proc.pid:
                st.unlink()
        except (OSError, ValueError, AttributeError):
            pass
        with self._mu:
            self.exit_rc = rc
            self._file(None, final=True)
            if self.reducer:
                if self.stopped_by_operator and self.reducer.view.phase not in (
                        "delivered", "received", "failed", "refused"):
                    self.reducer.view.phase = "stopped"
                    self.reducer.view.detail = "stopped by the operator"
                else:
                    self.reducer.on_exit(rc)
        self._lock.release()

    # ------------------------------------------------------------------ filing
    def _file(self, rec: dict | None, final: bool = False) -> None:
        """A ``session`` record (or the process exit, ``final``) files what the station produced."""
        peer = self.reducer.view.peer if self.reducer else ""
        if self._inbox_dir is not None:
            # the daemon files its own mail (`fractor_tnc.py --inbox`); pick up what is new since it started
            for msg in inbox.list_received(self._inbox_dir):
                name = msg.sidecar.name if msg.sidecar else None
                if not name or name in self._seen_sidecars:
                    continue
                self._seen_sidecars.add(name)
                self.filed.append(msg)
                who = msg.meta.get("peer_callsign") or peer or "the peer"
                self.notices.append(("positive", f"Message from {who}, {msg.size:,} B") if msg.delivered
                                    else ("warning", f"{who} connected; nothing delivered"))
        if self._sent is None:
            return
        if rec is not None and self.reducer is not None and self.reducer.view.role == "initiator":
            self.filed.append(inbox.finish_sent(self._sent, outcome=self.reducer.view.phase, session_rec=rec,
                                                peer=self.reducer.view.peer))
            self._sent = None
        elif final:
            # the station exited with the message in flight: file it, or it stays pending for ever
            self.filed.append(inbox.finish_sent(self._sent, outcome="not completed", session_rec=None, peer=peer))
            self._sent = None

    # ------------------------------------------------------------------ stop
    def stop(self) -> StopResult | None:
        """Blocking (up to ~30 s): run it off the UI event loop."""
        if not self.running:
            return None
        self.stopped_by_operator = True
        return self.proc.stop()

    def force_kill(self) -> StopResult | None:
        if not self.proc:
            return None
        return self.proc.force_kill(True)
