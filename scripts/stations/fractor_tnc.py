#!/usr/bin/env python3
"""Fractor as a TNC: a command port and a data port over TCP (O5; Step 2, stream sessions).

`docs/reference/prd_host_interface_2026-10-13.md` (owner decisions 2026-10-13: copy the ARDOP/VARA TCP
shape; 2026-10-23: stream sessions, ARDOP/VARA ARQ's model). The baseline is VARA's verb set on
8300/8301, which Mercury copied so that Pat and Winlink Express drive it unchanged:
* a line-oriented command port;
* a data port at command + 1 carrying the session's bytes, both ways, while connected.

The host owns addressing, mail and files; the modem owns the link and the radio. The modem keys the
radio, always: the host never keys, and ``PTT`` is refused. Behind the ports an engine runs one stream
session at a time (`arq.turn.TurnSession(stream=True)`): the host's bytes go out as they are written,
the peer's come back as each record verifies, and the session stays open until either host
disconnects or it idles out.

Engines:
* :class:`RadioEngine` (``--radio``): the station's own session engine (`station_v0_03.run_held`, one
  bring-up kept across sessions) with this TNC as its stream host, so every key-down goes through `radio.band_plan.check_transmit` on the
  read-back dial, the antenna interlock, the station ID and the watchdog, as the station's do;
* :class:`SimEngine` (``--sim``): two stream sessions exchanging bursts in-process, for tests and the soak.

Verbs: ``MYCALL <call>``, ``VERSION``, ``LISTEN ON|OFF``, ``CONNECT <mycall> <target>``, ``DISCONNECT``,
``ABORT``, and VARA's settings verbs (``BW…``, ``CHAT``, ``COMPRESSION``, ``PUBLIC``, ``WINLINK SESSION``,
``P2P SESSION``, ``CLEANTXBUFFER``), accepted with ``OK``. Replies: ``OK``, ``WRONG <reason>``, and
asynchronously ``CONNECTED <source> <destination> <bw>``, ``BUFFER <n>`` (host bytes not yet acknowledged
by the peer), ``DISCONNECTED``, ``PTT ON`` / ``PTT OFF`` around each key-down, ``BUSY ON`` / ``BUSY OFF`` as the
listen-before-talk detector's verdict changes, and ``IAMALIVE`` every 60 s.

    python scripts/stations/fractor_tnc.py --sim --port 8300
    python scripts/stations/fractor_tnc.py --radio --port 8300 -- <station_v0_03.py flags>
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import queue
import re
import socket
import sys
import threading
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO))

VERSION = "FRACTOR-TNC 0.2 (O5 step 2, stream sessions)"
BANDWIDTH = "2750"                       # the station's emission class, as VARA names its widths
_CALL_RE = re.compile(r"^[A-Z0-9/]{3,10}$")
#: VARA settings verbs a host sends at start-up; they change nothing here and are answered ``OK``.
_SETTINGS_VERBS = {"BW500", "BW2300", "BW2750", "CHAT", "COMPRESSION", "PUBLIC", "WINLINK", "P2P",
                   "CLEANTXBUFFER", "LISTENCQ", "CWID"}


class _StreamHost:
    """The engine side of one session: what the host wrote and has not yet handed to the session, the
    BUFFER count, and the close request. Shared by both engines."""

    def __init__(self, tnc):
        self.tnc = tnc
        self._in = bytearray()
        self._lock = threading.Lock()
        self._close = False
        self.written = 0                 # host bytes accepted this session
        self.received = bytearray()      # bytes the peer delivered this session (filed when no host holds the mail)
        self._marks: list[tuple[int, int]] = []   # (stream offset after a write, host bytes so far)
        self.sess = None
        self.closed_reported = False     # the session reported its own end (`station_v0_03.live`)

    # called by the TNC
    def write(self, data: bytes) -> None:
        with self._lock:
            self._in += data
            self.written += len(data)

    def request_close(self) -> None:
        self._close = True

    def unacked(self) -> int:
        """Host bytes not yet acknowledged by the peer, record by record."""
        with self._lock:
            pending = len(self._in)
        sess = self.sess
        if sess is None:
            return self.written
        acked = sess.stream_acked
        done = max((n for end, n in self._marks if end <= acked), default=0)
        return max(pending, self.written - done)

    # called by the session loop (`station_v0_03.stream_exchange`)
    def pending_bytes(self) -> int:
        """Host bytes written and not yet taken by the session (the station's write grace polls it)."""
        with self._lock:
            return len(self._in)

    def pull(self) -> bytes:
        with self._lock:
            data, self._in = bytes(self._in), bytearray()
            self._pulled = self.written
        return data

    def mark(self, stream_end: int) -> None:
        """Called after the pulled bytes were appended: they are acknowledged once the peer's acks
        pass ``stream_end``."""
        self._marks.append((int(stream_end), int(getattr(self, "_pulled", self.written))))

    def push(self, data: bytes) -> None:
        self.received += data
        self.tnc.deliver(data)
        api = getattr(getattr(self.tnc, "engine", None), "api", None)
        if api is not None and data:
            import base64  # noqa: PLC0415
            api.publish({"event": "data", "bytes": len(data), "b64": base64.b64encode(bytes(data)).decode()})

    def close_requested(self) -> bool:
        return self._close

    def on_event(self, kind: str, peer: str) -> None:
        if kind == "connected":
            self.saw_connected = True
        if kind == "closed":
            self.closed_reported = True
            if not getattr(self, "saw_connected", False) and self.dial_pending():
                # BACKLOG 4d D1c: an idle listen ended for the host's own dial. Its end is not the dial's outcome, and
                # the TNC reports a closed session to a connecting host as DISCONNECTED (Pat's call would read failed).
                return
        self.tnc.engine_event(kind, peer)

    def dial_pending(self) -> bool:
        """A CONNECT from the host waits in the engine's queue (BACKLOG 4d D1c)."""
        eng = getattr(self.tnc, "engine", None)
        f = getattr(eng, "dial_pending", None)
        return bool(callable(f) and f())

    def listen_should_end(self) -> bool:
        """An idle listen ends for a queued dial (D1c), a queued rig job (the API's `check`, `ptt_test`, `calibrate`,
        `tune`: they run between sessions, so without this an always-on station's idle listen held them until a call
        came in; bench 2026-12-06), or because the host turned listening off (LISTEN OFF, the API's `stop`), as VARA
        stops listening on LISTEN OFF."""
        eng = getattr(self.tnc, "engine", None)
        job = getattr(eng, "rig_job_pending", None)
        return (self.dial_pending() or bool(callable(job) and job())
                or (eng is not None and hasattr(eng, "listening") and not eng.listening))

    def tick(self) -> None:
        """After every turn: BUFFER to the host. Pat throttles its writes on this count and adds each
        write to its own copy, so a host that is never told the count fell stalls (Pat-Vara `conn.Write`)."""
        self.tnc.report_buffer()


class SimEngine:
    """Two stream sessions exchanging bursts in-process: ``SimEngine.pair()`` links two TNCs; a lone
    engine's far end is an unattended sink whose received bytes collect in :attr:`delivered`.

    ``lose`` is a set of turn numbers whose burst is lost (the session's own recovery re-drives it).
    ``turn_s`` paces the turns: the default lets a host write between them; a radio-like pace (a second or
    more) keeps a released session draining long enough for a host's redial to land in it (BACKLOG O-redial)."""

    def __init__(self, lose: frozenset = frozenset(), turn_s: float = 0.002, **_ignored):
        self.lose = set(lose)
        self.turn_s = float(turn_s)
        self.peer: "SimEngine | None" = None
        self.tnc = None
        self.listening = False
        self.delivered: list[bytes] = []
        self.host: _StreamHost | None = None
        self._thread: threading.Thread | None = None

    @classmethod
    def pair(cls, **kw) -> "tuple[SimEngine, SimEngine]":
        a, b = cls(**kw), cls(**kw)
        a.peer, b.peer = b, a
        return a, b

    def attach(self, tnc) -> None:
        self.tnc = tnc

    def listen(self, on: bool) -> None:
        self.listening = bool(on)

    def connect(self, mycall: str, target: str) -> None:
        self.host = _StreamHost(self.tnc)
        self._thread = threading.Thread(target=self._run, args=(mycall, target), daemon=True)
        self._thread.start()

    def _run(self, mycall: str, target: str) -> None:
        from arq.turn import TurnRole, TurnSession, TurnState
        from scripts.stations.station_v0_03 import stream_exchange
        far = self.peer
        if far is not None and far.tnc is not None and not far.listening:
            self.host.on_event("closed", "")             # nobody listening at the far end
            return
        a = TurnSession(TurnRole.INITIATOR, session_id=9, callsign=mycall, target=target, stream=True)
        b = TurnSession(TurnRole.RESPONDER, session_id=9, callsign=target, stream=True)
        far_host = _StreamHost(far.tnc) if far is not None and far.tnc is not None else _Sink(self)
        if far is not None:
            far.host = far_host
        self.host.sess, far_host.sess = a, b
        import time
        act, cur, n, t_end = a.start(), b, 0, time.monotonic() + 600.0
        while not (a.done and b.state in (TurnState.LINGER, TurnState.DONE)) and time.monotonic() < t_end:
            time.sleep(self.turn_s)                      # pace the turns so a host can write between them
            stream_exchange(a, self.host)
            stream_exchange(b, far_host)
            if act.done or a.state is TurnState.DONE:
                break
            act = cur._on_timeout() if n in self.lose else cur.on_burst(act.frames, 10.0, 0.1)
            cur = a if cur is b else b
            n += 1
        stream_exchange(a, self.host)
        stream_exchange(b, far_host)
        self.host.on_event("closed", target)
        far_host.on_event("closed", mycall)


class _Sink:
    """The far end of a lone :class:`SimEngine`: keeps what arrives, never writes, never closes."""

    def __init__(self, engine):
        self.engine, self.sess = engine, None

    def pull(self) -> bytes:
        return b""

    def push(self, data: bytes) -> None:
        self.engine.delivered.append(data)

    def close_requested(self) -> bool:
        return False

    def on_event(self, kind: str, peer: str) -> None:
        pass

    def tick(self) -> None:
        pass


def _flag_value(argv: list[str], flag: str) -> str | None:
    """The last value given for ``flag`` in an argv (``--flag v`` or ``--flag=v``), as argparse would keep it."""
    val = None
    for i, a in enumerate(argv):
        if a == flag and i + 1 < len(argv):
            val = argv[i + 1]
        elif a.startswith(flag + "="):
            val = a.split("=", 1)[1]
    return val


class RadioEngine:
    """The station's session engine behind the ports: each ``CONNECT`` runs one initiator session, and
    ``LISTEN ON`` runs responder sessions back to back (the shape of `station_v0_03.serve`), each with
    this TNC as its stream host. ``station_argv`` are the station's own flags (rig, audio, licence).

    Sessions run on the process's MAIN thread (:meth:`run_forever`): `station_v0_03.live` installs its
    SIGINT/SIGTERM handlers, which Python allows only there (bench 2026-10-23: a session on a worker
    thread died at start-up). The ports run on worker threads and hand sessions over through a queue."""

    #: The API's jobs on the held rig, run on the main thread between sessions (never a CAT command in a session).
    RIG_JOBS = ("check", "ptt_test", "calibrate", "tune")

    def __init__(self, station_argv: list[str]):
        spec = importlib.util.spec_from_file_location(
            "station_v0_03_tnc", _REPO / "scripts" / "stations" / "station_v0_03.py")
        self.station = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.station)
        self.station_argv = list(station_argv)
        self.tnc = None
        self.host: _StreamHost | None = None
        self.listening = False
        # Option C (owner 2026-12-11, `prd_station_detach_2026-12-11.md`): a station a console started (`--console`)
        # answers calls only while a console is attached through the API; ``_want_listen`` is what was asked for.
        self.console_mode = False
        self.consoles = 0
        self._want_listen = False
        self._jobs: "queue.Queue[tuple]" = queue.Queue()
        self.inbox_dir: str | None = None     # --inbox: file what a session received when no host holds the mail
        self._seen: dict = {}                 # this session's peer and session records (the station's log sink)
        self.station.LOG_SINKS.append(self._note)

    def _note(self, rec: dict, wall: float) -> None:
        ev = rec.get("event")
        if ev in ("peer", "session"):
            self._seen[ev] = rec

    def _file_received(self, role: str) -> dict | None:
        """File one session's received bytes in the inbox, as the plain station's ``--inbox`` does (`radio.inbox`): the
        operator UI's mail. Only with ``--inbox`` and no VARA host on the data port (Pat holds its own mail); a session
        that received nothing files nothing unless it was answering a call (a connected-but-empty record, as the
        station's). Verified when the session's end-to-end stream check passed (``stream_crc``, no integrity failure)."""
        h, seen = self.host, dict(self._seen)
        self._seen.clear()
        if not self.inbox_dir or h is None or (self.tnc is not None and self.tnc._data_conn is not None):
            return None
        data = bytes(h.received)
        peer = (seen.get("peer") or {}).get("peer_callsign")
        if not data and not (role == "responder" and peer):
            return None
        srec = seen.get("session") or {}
        failed = bool(srec.get("integrity_failed") or srec.get("peer_integrity_abort"))
        ok = bool(data) and bool(srec.get("stream_crc")) and not failed
        reason = "" if ok else ("integrity_failed" if failed else "incomplete" if data else "nothing_received")
        from radio.inbox import write_delivery  # noqa: PLC0415
        side = write_delivery(self.inbox_dir, data=data if ok else b"", delivered=ok, reason=reason,
                              peer_callsign=peer, extra={"via": "daemon"})
        api = getattr(self, "api", None)
        if api is not None:
            api.publish({"event": "inbox", "delivered": ok, "bytes": len(data), "peer_callsign": peer,
                         "sidecar": side.get("sidecar"), "reason": reason})
        return side

    def attach(self, tnc) -> None:
        self.tnc = tnc

    def _parse(self, argv: list[str]):
        """The station's own parse and set-up (`station_v0_03.main`), stopped where it would call
        `live`: this engine's private copy of the module, so nothing else sees the swap."""
        got: list = []
        real = self.station.live
        self.station.live = lambda a, session_cleanups=None: got.append(a) or 0
        try:
            self.station.main(argv)
        finally:
            self.station.live = real
        if not got:
            raise RuntimeError("the station refused its flags; see its output")
        return got[0]

    def _args(self, role: str, mycall: str, target: str = ""):
        args = self._parse(self.station_argv + ["--role", role, "--callsign", mycall])
        args.target = target or None
        args.message = ""
        args.serve = False
        # A stream session lasts as long as the host keeps it open (bench 2026-10-23: the station's
        # default --max-keydowns ended a live Pat exchange at key-down 40); the hold, the idle limit and
        # the host's DISCONNECT bound it instead.
        args.max_keydowns = 10 ** 9
        self.host = _StreamHost(self.tnc)
        args.stream_host = self.host
        payload = getattr(self, "_api_payload", None)
        if role == "initiator" and payload:
            self._api_payload = None
            self.host.write(payload)               # the API's call: its message, then a close once acknowledged
            self.host.request_close()
        return args

    def connect(self, mycall: str, target: str) -> None:
        self._jobs.put(("initiator", mycall, target))

    def start_api(self, port: int):
        """The station daemon's native API (`station_api.py`, `prd_ui_design_system_2026-12-06.md` §2.10a): every
        session-log record pushed to watching clients as it is written, a state snapshot on connect."""
        spec = importlib.util.spec_from_file_location("station_api", Path(__file__).with_name("station_api.py"))
        station_api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(station_api)
        log_path = _flag_value(self.station_argv, "--log")   # the one log every session appends to, for ``watch since``
        api = station_api.StationApi(port=port, version=VERSION, hello=self.api_state,
                                     on_command=self.api_command, on_consoles=self.on_consoles,
                                     log_path=str(log_path) if log_path else None).start()
        self.station.LOG_OFFSET_SINKS.append(api.log_sink)
        self.audio_tap = station_api.AudioTap(api).start()     # the band display during a contact (§2.10a step 4)
        self.api = api
        return api

    def api_command(self, msg: dict) -> tuple[bool, dict]:
        """The API's commands (step 2a): ``call`` (target, ``text`` or ``b64``, optional ``mycall``), ``listen`` (``on``),
        ``stop``, ``status``. A call writes its payload into the session's host and asks it to close once the peer has
        acknowledged everything, as a VARA host's DISCONNECT after its last write does."""
        import base64  # noqa: PLC0415
        cmd = msg.get("cmd")
        t = self.tnc
        if cmd == "status":
            return True, {"state": self.api_state()}
        mycall = str(msg.get("mycall") or getattr(t, "mycall", None) or self._configured_call() or "").upper()
        if cmd in ("call", "listen") and not mycall:
            return False, {"error": "no callsign: pass mycall, or set FRACTOR_CALLSIGN"}
        if cmd == "call":
            target = str(msg.get("target") or "").upper()
            if not target:
                return False, {"error": "call needs a target callsign"}
            if getattr(t, "connected", False) or self.dial_pending():
                return False, {"error": "a session is already in progress"}
            data = (base64.b64decode(msg["b64"]) if msg.get("b64") is not None
                    else str(msg.get("text") or "").encode("utf-8"))
            if not data:
                return False, {"error": "call needs a payload (text or b64)"}
            t.mycall, t.target = mycall, target
            t._connecting = True
            self._api_payload = data
            self.connect(mycall, target)
            return True, {"mycall": mycall, "target": target, "bytes": len(data)}
        if cmd == "listen":
            t.mycall = mycall
            self.listen(bool(msg.get("on", True)))
            return True, {"listening": self.listening}
        if cmd == "tune":
            # one CAT "set to" (owner 2026-12-06): never in a contact; an idle listen ends for it, as for a dial
            if getattr(t, "connected", False) or self.dial_pending():
                return False, {"error": "a session is in progress: tune between contacts"}
            try:
                hz = float(msg["hz"])
            except (KeyError, TypeError, ValueError):
                return False, {"error": "tune needs hz"}
            self._jobs.put(("tune", msg.get("id"), hz))
            return True, {"queued": True}
        if cmd in ("check", "ptt_test", "calibrate"):
            # The rig is the main thread's: these run there between sessions, never during one (no CAT query in a
            # session), and answer as an event carrying this command's id.
            self._jobs.put((cmd, msg.get("id"), float(msg.get("seconds", 0.5))))
            return True, {"queued": True}
        if cmd == "stop":
            self.listening = False                 # an idle listen ends (`listen_should_end`)
            h = self.host
            if h is not None:
                h.request_close()                  # a session in progress closes, flushed
            with self._jobs.mutex:
                self._jobs.queue.clear()           # a dial not yet started is cancelled
            return True, {}
        return False, {"error": f"unknown command {cmd!r}"}

    def _run_rig_job(self, st, kind: str, cid, seconds: float) -> dict:
        """A `check`, `ptt_test` or `calibrate` on the held bring-up, on the main thread; the result is published as an
        event and returned."""
        api = getattr(self, "api", None)
        if st is None:
            res = {"ok": False, "error": "the station is not up (no callsign configured, or its bring-up failed)"}
        else:
            try:
                res = (st.check() if kind == "check" else st.calibrate() if kind == "calibrate"
                       else st.tune(seconds) if kind == "tune" else st.ptt_test(seconds))
            except Exception as e:                 # noqa: BLE001 -- the answer, not a crash
                res = {"ok": False, "error": repr(e)}
        if api is not None:
            api.publish({"event": f"{kind}_result", "cid": cid, **res})
        return res

    def _configured_call(self) -> str | None:
        try:
            c = str(getattr(self._parse(self.station_argv + ["--role", "responder"]), "callsign", "") or "")
        except Exception:                          # noqa: BLE001
            return None
        return None if c.upper() in ("", "N0CALL") else c

    def api_state(self) -> dict:
        """The `hello` snapshot: who the station is and what it is doing now."""
        t = self.tnc
        return {"callsign": getattr(t, "mycall", None), "listening": bool(self.listening),
                "connected": bool(getattr(t, "connected", False)), "target": getattr(t, "target", None),
                "pid": os.getpid(), "console_mode": self.console_mode, "consoles": self.consoles}

    def dial_pending(self) -> bool:
        """An initiator job (the host's CONNECT) is queued: a running idle listen ends for it (BACKLOG 4d D1c)."""
        with self._jobs.mutex:
            return any(j and j[0] == "initiator" for j in self._jobs.queue)

    def rig_job_pending(self) -> bool:
        """A rig job (`check`, `ptt_test`, `calibrate`, `tune`) is queued: a running idle listen ends for it, and the
        listen is re-armed after the job (`run_forever`)."""
        with self._jobs.mutex:
            return any(j and j[0] in self.RIG_JOBS for j in self._jobs.queue)

    def _bring_up_at_start(self, cleanups: list):
        """The station brought up before any host asks (BACKLOG 4d D1b, owner 2026-12-06), as the station's configured
        callsign's responder; ``None`` when no callsign is configured (``N0CALL``) or the bring-up fails, and then the
        first session brings it up, as before. A clean stop and the two PTT hazards still stop the engine."""
        try:
            call = str(getattr(self._parse(self.station_argv + ["--role", "responder"]), "callsign", "") or "").upper()
        except Exception:                        # noqa: BLE001 -- the first session reports a refusal itself
            return None
        if not call or call == "N0CALL":
            return None
        mod = self.station
        try:
            return mod.bring_up_idle(self._args("responder", call), cleanups)
        except SystemExit as e:
            if e.code in (0, None, mod.EXIT_PTT_UNVERIFIED, mod.EXIT_WATCHDOG, mod.EXIT_AUDIO):
                raise
        except Exception:                        # noqa: BLE001 -- as a faulted session: drop it, bring up later
            pass
        mod._drop(cleanups)
        return None

    def listen(self, on: bool) -> None:
        self._want_listen = bool(on)
        self.listening = self._want_listen and (not self.console_mode or self.consoles > 0)
        if self.listening and self.tnc is not None and self.tnc.mycall:
            self._jobs.put(("responder", self.tnc.mycall, ""))

    def on_consoles(self, n: int) -> None:
        """The API's count of attached consoles changed (option C). With ``--console``, the last one leaving pauses
        answering: an idle listen ends (`listen_should_end`), the contact in progress finishes, rig jobs the console
        queued are dropped, and nothing keys until a console attaches again, when answering resumes as asked."""
        before, self.consoles = self.consoles, int(n)
        if not self.console_mode or (before > 0) == (n > 0):
            return
        was = self.listening
        self.listening = self._want_listen and n > 0
        if n == 0:
            with self._jobs.mutex:
                kept = [j for j in self._jobs.queue if not (j and j[0] in self.RIG_JOBS)]
                self._jobs.queue.clear()
                self._jobs.queue.extend(kept)
            print("console: the last console left; answering paused until one attaches "
                  "(a contact in progress finishes)", flush=True)
        else:
            print(f"console: attached; {'answering calls' if self.listening else 'not answering'}", flush=True)
            if self.listening and not was and self.tnc is not None and self.tnc.mycall:
                self._jobs.put(("responder", self.tnc.mycall, ""))
        api = getattr(self, "api", None)
        if api is not None:
            api.publish({"event": "console", "consoles": n, "answering": self.listening})

    def run_forever(self) -> None:
        """Run sessions as the ports ask for them, one at a time, on this (the main) thread. A listening
        TNC re-arms a responder session after each one ends.

        One bring-up serves every session (`prd_station_ops_2026-11-25.md` §8, step 3b): the rig, its rigctld,
        the PTT guard, the calibrated drive and the capture are opened for the first session and kept, each
        session ending with the PTT release verified (`station_v0_03.run_held`); before, every ``CONNECT`` and
        every re-armed listen ran the whole station again (24-41 s to the first key-down, `RF-bench`). Any fault
        drops the bring-up, and the next session brings the station up again."""
        import time

        st, cleanups = None, []
        try:
            st = self._bring_up_at_start(cleanups)
            while True:
                role, mycall, target = self._jobs.get()
                if role == "stop":
                    return
                if role in self.RIG_JOBS:
                    res = self._run_rig_job(st, role, mycall, target)
                    if res.get("dropped"):             # a refused calibration released the station
                        self.station._drop(cleanups)
                        st = None
                    if self.listening and self._jobs.empty():
                        self._jobs.put(("responder", self.tnc.mycall, ""))
                    continue
                if role == "responder" and not self.listening:
                    continue
                args = self._args(role, mycall, target)
                wait, held = 0.0, False
                try:
                    st, _rc = self.station.run_held(st, args, cleanups)
                    held = True
                except SystemExit as e:
                    # `serve()`'s rule: a clean stop (Ctrl-C/SIGTERM, code 0) and the two PTT hazards (an
                    # unverified release, a latched watchdog) stop the engine; any other fault re-arms, slowly.
                    mod = self.station
                    if e.code in (0, None, mod.EXIT_PTT_UNVERIFIED, mod.EXIT_WATCHDOG, mod.EXIT_AUDIO):
                        raise
                    wait = 15.0 if e.code == mod.EXIT_PREFLIGHT else 2.0
                finally:
                    if not held:
                        self.station._drop(cleanups)
                        st = None
                    try:
                        self._file_received(role)
                    except Exception as e:         # noqa: BLE001 -- filing never takes the engine down, but says so
                        # 2026-12-11: a missing inbox lost a received message here in silence
                        print(f"*** INBOX: this session's received bytes were not filed ({e!r}) ***",
                              file=sys.stderr, flush=True)
                    if self.host is not None and not self.host.closed_reported:
                        # Only a session end the station did not report (a fault, a refused preflight): a second
                        # ``closed`` lands on the call the first one dialled (a CONNECT held for the drain) and
                        # reads as its failure (bench 2026-12-01 r4: Pat's redial got OK, then DISCONNECTED).
                        self.host.on_event("closed", "")
                if wait:
                    time.sleep(wait)
                if self.listening and self._jobs.empty():
                    self._jobs.put(("responder", self.tnc.mycall, ""))
        finally:
            self.station._drop(cleanups)          # the engine's end releases the station


class TNC:
    """The two ports and the session state. One host connection per port, as VARA and ARDOP do."""

    def __init__(self, engine, host: str = "127.0.0.1", cmd_port: int = 8300):
        self.engine = engine
        engine.attach(self)
        self.mycall: str | None = None
        self.target: str | None = None
        self.listening = False
        self.connected = False
        self._cmd_conn: socket.socket | None = None
        self._data_conn: socket.socket | None = None
        self._stop = threading.Event()
        self._closed = threading.Event()
        self._last_buffer: int | None = None
        self._connecting = False
        self._close_pending = False      # the host asked to disconnect with bytes outstanding
        self._draining = False           # released the host; the session still delivers its last bytes
        self._held_connect: tuple[str, str] | None = None   # a CONNECT that arrived while draining
        self._lock = threading.Lock()    # the draining session's end against a CONNECT held for it
        self.cmd_srv = socket.create_server((host, cmd_port))
        # VARA's data port is command + 1; an ephemeral command port (tests) takes an ephemeral one.
        self.data_srv = socket.create_server((host, cmd_port + 1 if cmd_port else 0))
        self.cmd_port = self.cmd_srv.getsockname()[1]
        self.data_port = self.data_srv.getsockname()[1]

    @property
    def _unacked(self) -> int:
        h = getattr(self.engine, "host", None)
        return h.unacked() if (h is not None and self.connected) else 0

    # ---------------------------------------------------------------- lifecycle
    def start(self) -> "TNC":
        for fn in (self._serve_cmd, self._serve_data, self._heartbeat, self._buffer_refresh):
            threading.Thread(target=fn, daemon=True).start()
        return self

    def _buffer_refresh(self, period_s: float = 15.0) -> None:
        """Repeat ``BUFFER`` while bytes are outstanding. Pat abandons a throttled write or a flush after
        60 s without a BUFFER line (Pat-Vara `conn.Write`, `conn.Flush`), and a deep turn can outlast that
        with the count unchanged; VARA reports it often for the same reason."""
        while not self._stop.wait(period_s):
            if self.connected and self._unacked > 0:
                self.report_buffer(force=True)

    def _heartbeat(self, period_s: float = 60.0) -> None:
        """VARA's ``IAMALIVE`` every 60 s: Pat's driver closes the modem after 2 minutes without a
        command-port line, and a deep CONNECT can take that long (Pat-Vara `vara.go` cmdListen)."""
        while not self._stop.wait(period_s):
            self._say("IAMALIVE")

    def close(self) -> None:
        self._stop.set()
        for s in (self.cmd_srv, self.data_srv):
            try:
                s.close()
            except OSError:
                pass

    # ---------------------------------------------------------------- engine callbacks
    def engine_event(self, kind: str, peer: str) -> None:
        if kind in ("ptt_on", "ptt_off"):
            # VARA's PTT lines: the modem keys, and says so (`station_v0_03._ptt_reporting`).
            self._say("PTT ON" if kind == "ptt_on" else "PTT OFF")
            return
        if kind in ("busy_on", "busy_off"):
            # VARA's BUSY lines: the listen-before-talk detector's verdict as it changes (`station_v0_03.RxTurn`).
            self._say("BUSY ON" if kind == "busy_on" else "BUSY OFF")
            return
        if kind == "connected" and not self.connected:
            self.connected, self._connecting, self._closed = True, False, threading.Event()
            if self.target:                          # we called
                self._say(f"CONNECTED {self.mycall} {self.target} {BANDWIDTH}")
            else:                                    # an incoming call to our listener
                self.target = peer or "UNKNOWN"
                self._say(f"CONNECTED {self.target} {self.mycall} {BANDWIDTH}")
        elif kind == "closed":
            with self._lock:
                held, self._held_connect = (self._held_connect if self._draining else None), None
                self._close_pending = self._draining = False
            if held is not None:
                # The drained session's end is not the held call's: dial it now (`_hold_connect`).
                self._closed.set()
                self.engine.connect(*held)
                return
            was = self.connected or self._connecting      # a failed call is reported too: Pat waits for it
            self.connected = self._connecting = False
            self.target = None
            self._closed.set()
            if was:
                self._say("DISCONNECTED")

    def deliver(self, data: bytes) -> None:
        conn = self._data_conn
        if conn is not None and data:
            try:
                conn.sendall(data)
            except OSError:
                pass

    def report_buffer(self, force: bool = False) -> None:
        n = self._unacked
        if force or n != self._last_buffer:
            self._last_buffer = n
            self._say(f"BUFFER {n}")
        if self._close_pending and self.connected and (n == 0 or self._host_bytes_taken()):
            self._close_pending = False
            self._release_host(draining=n > 0)

    def _host_bytes_taken(self) -> bool:
        """Every byte the host wrote is in the session's hands (pulled into its stream); a host object
        without the count keeps the strict "acknowledged" rule."""
        h = getattr(self.engine, "host", None)
        pending = getattr(h, "pending_bytes", None)
        return callable(pending) and pending() == 0

    def _release_host(self, draining: bool) -> None:
        """DISCONNECTED to the host. With bytes still unacknowledged the session keeps delivering them and
        tears the link down itself, as TCP's ``close()`` returns while the stack drains (SO_LINGER off,
        owner 2026-10-25): Pat's close waits 60 s, and at depth FQ's acknowledgement and the teardown
        take 300 s (`sim`, `scripts/run_pat_close.py`, -15 dB, 16 of 16 over 60 s). A CONNECT is
        held until that session ends (`_hold_connect`)."""
        self.connected = self._connecting = False
        self._draining = bool(draining)
        self._say("DISCONNECTED")

    # ---------------------------------------------------------------- command port
    def _say(self, line: str) -> None:
        conn = self._cmd_conn
        if conn is not None:
            try:
                conn.sendall((line + "\r").encode())
            except OSError:
                pass

    def _serve_cmd(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.cmd_srv.accept()
            except OSError:
                return
            self._cmd_conn = conn
            buf = b""
            while not self._stop.is_set():
                try:
                    chunk = conn.recv(4096)
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while True:
                    m = re.search(rb"[\r\n]", buf)
                    if not m:
                        break
                    line, buf = buf[:m.start()], buf[m.end():]
                    if line.strip():
                        reply = self.handle(line.decode(errors="replace").strip())
                        if reply:
                            self._say(reply)

    def handle(self, line: str) -> str:
        """One command line -> its immediate reply (``OK`` / ``WRONG ...`` / a value)."""
        verb, *args = line.split()
        verb = verb.upper()
        if verb == "VERSION":
            # VARA answers "VERSION <v>" and Pat waits for that prefix (Pat-Vara `Version()`); the
            # identity after it is ours, not a VARA version (PRD §3).
            return f"VERSION {VERSION}"
        if verb == "MYCALL":
            if len(args) < 1 or not _CALL_RE.match(args[0].upper()):
                return "WRONG callsign"
            self.mycall = args[0].upper()
            return "OK"
        if verb == "LISTEN":
            if len(args) != 1 or args[0].upper() not in ("ON", "OFF", "TRUE", "FALSE"):
                return "WRONG LISTEN ON|OFF"
            self.listening = args[0].upper() in ("ON", "TRUE")
            self.engine.listen(self.listening)
            return "OK"
        if verb == "CONNECT":
            if self.mycall is None:
                return "WRONG set MYCALL first"
            if len(args) != 2 or args[0].upper() != self.mycall or not _CALL_RE.match(args[1].upper()):
                return "WRONG CONNECT <mycall> <target>"
            if self.connected:
                return "WRONG already connected"
            if self._hold_connect(self.mycall, args[1].upper()):
                return ""
            self.target = args[1].upper()
            self._connecting = True
            self._say("OK")                           # acknowledged before the engine can report an outcome
            self.engine.connect(self.mycall, self.target)
            return ""
        if verb in ("DISCONNECT", "ABORT"):
            with self._lock:
                held, self._held_connect = self._held_connect, None
            if held is not None:
                # A held call never keyed: cancelling it is the failed call's report (Pat's dial cancels
                # with DISCONNECT and waits for DISCONNECTED, Pat-Vara `DialURLContext`).
                self._connecting = False
                self.target = None
                return "DISCONNECTED"
            h = getattr(self.engine, "host", None)
            if not self.connected or h is None:
                return "DISCONNECTED" if verb == "ABORT" else "WRONG not connected"
            h.request_close()
            if verb == "ABORT" or h.unacked() == 0:
                # Everything the host wrote is acknowledged, so the link's own teardown (DISCONNECT/ACK,
                # minutes on a deep path) need not hold the host: Pat aborts after 60 s without
                # DISCONNECTED (Pat-Vara `conn.Close`; bench 2026-10-23, deep). VARA's contract is
                # "flush, then disconnect", and the flush is done.
                self.connected = False
                self._connecting = False
                return "DISCONNECTED"
            # VARA's contract: "Disconnect the link, once the TX buffer is empty". DISCONNECTED goes to
            # the host once every byte it wrote is in the session's hands (`report_buffer`), and the
            # session drains them (`_release_host`): Pat aborts its close after 60 s, and at depth the last
            # bytes' acknowledgement and the teardown outlast that (bench 2026-10-24 and re-fly 4).
            if self._host_bytes_taken():
                self._release_host(draining=True)
                return ""
            self._close_pending = True
            return "OK"
        if verb in ("PTT", "PTTON", "PTTOFF"):
            return "WRONG the modem keys the radio; PTT is status only"
        if verb in _SETTINGS_VERBS or verb.startswith("BW"):
            return "OK"
        return f"WRONG unknown command {verb}"

    def _hold_connect(self, mycall: str, target: str) -> bool:
        """A CONNECT while the released session still drains (`_release_host`) is answered ``OK`` and dialled
        when that session ends. VARA's contract is ``CONNECT`` -> ``OK``, then ``CONNECTED`` or ``DISCONNECTED``
        (its native TNC commands, 2022), and its ``DISCONNECTED`` comes only once the link is down, so a
        host never redials into a teardown; ours releases the host early, so the teardown is ours to absorb.
        Pat's dial ignores ``WRONG`` and waits for one of the two outcomes (Pat-Vara `DialURLContext`): the
        refusal this replaces hung it (bench 2026-11-29 r3, BACKLOG O-redial). True if held."""
        with self._lock:
            if not self._draining:
                return False
            self._held_connect = (mycall, target)
            self.target = target
            self._connecting = True
        self._say("OK")
        return True

    # ---------------------------------------------------------------- data port
    def _serve_data(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.data_srv.accept()
            except OSError:
                return
            self._data_conn = conn
            while not self._stop.is_set():
                try:
                    chunk = conn.recv(65536)
                except OSError:
                    break
                if not chunk:
                    break
                h = getattr(self.engine, "host", None)
                if not self.connected or h is None:
                    continue                      # bytes outside a session are dropped, as VARA does
                h.write(chunk)
                self.report_buffer(force=True)            # every write: the host counts it on its side too
            # The host left (2026-12-11): forget its socket. Kept, it read as "a host holds the mail", so every later
            # session's received bytes went to a dead socket and were never filed in the inbox, in silence.
            if self._data_conn is conn:
                self._data_conn = None
            try:
                conn.close()
            except OSError:
                pass


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    station_argv = argv[argv.index("--") + 1:] if "--" in argv else []
    own = argv[:argv.index("--")] if "--" in argv else argv
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--sim", action="store_true", help="a simulated far end (tests, the soak)")
    mode.add_argument("--radio", action="store_true",
                      help="the station's session engine on this machine's rig; station flags after --")
    mode.add_argument("--sim-pair", action="store_true",
                      help="two TNCs in one process on --port and --port2, linked by the simulated engine: "
                           "two hosts (e.g. two Pats) exchange through them with no radio")
    ap.add_argument("--port", type=int, default=8300, help="command port (data port = +1)")
    ap.add_argument("--port2", type=int, default=8400, help="--sim-pair: the second TNC's command port")
    ap.add_argument("--sim-turn-s", type=float, default=0.002,
                    help="--sim/--sim-pair: seconds per simulated turn (a radio-like pace keeps a teardown long "
                         "enough for a host's redial to meet it)")
    ap.add_argument("--api-port", type=int, default=8310,
                    help="--radio: the station daemon's native API for Fractor's own clients (JSON lines on "
                         "127.0.0.1, `station_api.py`); 0 turns it off")
    ap.add_argument("--inbox", default=None,
                    help="--radio: file what each session received here (`radio.inbox`) when no VARA host is on "
                         "the data port: the operator UI's mail")
    ap.add_argument("--listen", action="store_true",
                    help="--radio: listen (answer calls) from the start; the API's listen command turns it off")
    ap.add_argument("--console", action="store_true",
                    help="--radio: started by an operator console; answer calls only while a console is attached "
                         "through the API (`attach`): when the last one leaves, the contact in progress finishes "
                         "and the station answers nothing until one attaches again (option C, owner 2026-12-11)")
    ap.add_argument("--host", default="127.0.0.1",
                    help="address to listen on (default this machine only; a LAN address lets a host elsewhere "
                         "drive the TNC, which then controls this station's transmitter)")
    a = ap.parse_args(own)
    if a.sim_pair:
        ea, eb = SimEngine.pair(turn_s=a.sim_turn_s)
        tnc = TNC(ea, host=a.host, cmd_port=a.port).start()
        tnc2 = TNC(eb, host=a.host, cmd_port=a.port2).start()
        print(f"{VERSION}: sim pair on command ports {tnc.cmd_port} and {tnc2.cmd_port} (Ctrl-C stops)", flush=True)
    else:
        inbox = None
        if a.radio:
            # The station's config file, read at start as the station reads it (`.env` first, so FRACTOR_CONFIG set
            # there counts): a bad file refuses the daemon by name (owner 2026-12-11), where the start-up bring-up
            # swallowed the station's refusal and the daemon listened on until its first session refused.
            import radio.station_config as station_config  # noqa: PLC0415
            from radio.station_env import load_dotenv  # noqa: PLC0415
            load_dotenv()
            try:
                cfg_path = station_config.default_path()
                if cfg_path is not None:
                    station_config.load(cfg_path)
            except station_config.ConfigError as e:
                print(f"*** REFUSED: the config file {e}. Nothing was opened and nothing was keyed. ***",
                      file=sys.stderr, flush=True)
                return 2
        if a.radio and a.inbox:
            # As the plain station does (`radio.inbox.prepare_inbox`): created and proved writable at start, so a bad
            # inbox refuses the start instead of losing a delivery at a session's end (2026-12-11: the daemon skipped
            # this, and a message received into a folder that did not exist yet was dropped in silence).
            from radio.inbox import InboxError, prepare_inbox  # noqa: PLC0415
            try:
                inbox = str(prepare_inbox(a.inbox))
            except InboxError as e:
                print(f"*** REFUSED: {e}. Nothing was opened and nothing was keyed. ***", file=sys.stderr, flush=True)
                return 2
        engine = RadioEngine(station_argv) if a.radio else SimEngine(turn_s=a.sim_turn_s)
        if a.radio:
            engine.inbox_dir = inbox
        tnc = TNC(engine, host=a.host, cmd_port=a.port).start()
        print(f"{VERSION}: command port {tnc.cmd_port}, data port {tnc.data_port} (Ctrl-C stops)", flush=True)
        api = None
        if a.radio and a.api_port:
            api = engine.start_api(a.api_port)
            print(f"{VERSION}: station API on 127.0.0.1:{api.port}", flush=True)
        if a.radio:
            engine.console_mode = bool(a.console)
            if a.listen:
                call = engine._configured_call()
                if call and engine.tnc is not None:
                    engine.tnc.mycall = call.upper()
                    engine.listen(True)
            code = 0
            try:
                engine.run_forever()                  # sessions on the main thread (signal handlers)
            except KeyboardInterrupt:
                pass
            except SystemExit as e:
                code = e.code or 0
            tnc.close()
            if api is not None:
                api.close()
            return int(code)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        tnc.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
