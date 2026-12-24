"""The station daemon's native local API: newline-delimited JSON over TCP, the gpsd model.

`docs/reference/prd_ui_design_system_2026-12-06.md` §2.10a (owner GO 2026-12-06). The TNC's engine
(`fractor_tnc.py --radio`) is the long-lived station; this module is its API for Fractor's own clients (the operator
UI), beside the VARA-style ports it keeps for Pat.

Every message is one JSON object on one line, and every one carries ``"api": API_VERSION``.

* On connect the daemon sends ``{"type": "hello", "version", "state"}``: the state is the caller's snapshot, so a
  client that reconnects mid-contact (a UI reload) recovers the live contact.
* A client sends commands ``{"cmd": ..., "id": n, ...}``; each is answered ``{"type": "reply", "reply": n, "ok":
  true, ...}`` or ``{"type": "reply", "reply": n, "ok": false, "error": "..."}``. ``watch`` subscribes the connection
  to the event stream; ``ping`` answers at once; ``attach`` marks the connection as an operator console's, held for
  the console's life (option C, owner 2026-12-11: a station started by a console answers calls only while one is
  attached, and its socket closing is the console's leaving); any other command goes to the daemon's handler.
* Events ``{"type": "event", "wall": <unix s>, "off": <byte offset>, "rec": {...}}``: every station session-log record,
  verbatim, as it is written (`station_v0_03.LOG_OFFSET_SINKS`), with the offset of its end in the session log (absent for
  what the daemon publishes itself, such as ``audio``).
* ``watch`` with ``since`` (a byte offset in the session log, UI review A1, owner 2026-12-12) first replays the log's
  records from that offset (``"replay": true``, ``wall`` null), then streams live, with nothing lost or repeated in
  between: a client that keeps the last offset it saw resumes after a dropped connection or a console restart, as the
  log tail did. No log, or an offset past its end, is refused.

The station never waits on a client: :meth:`StationApi.publish` only enqueues, one dispatcher thread fans out, and a
client whose socket will not take a line within :data:`SEND_TIMEOUT_S` is dropped. Loopback only by default.
"""
from __future__ import annotations

import json
import os
import queue
import socket
import threading
import time
from typing import Callable

API_VERSION = 1
DEFAULT_PORT = 8310
#: A client that cannot take one line in this long is disconnected (the station's events never queue behind it).
SEND_TIMEOUT_S = 1.0
#: Events held for the dispatcher before the oldest are dropped (a stalled dispatcher must not grow without bound).
QUEUE_MAX = 10_000


def _line(obj: dict) -> bytes:
    return (json.dumps({"api": API_VERSION, **obj}, default=str, separators=(",", ":")) + "\n").encode()


class _Client:
    def __init__(self, sock: socket.socket, addr) -> None:
        self.sock, self.addr = sock, addr
        self.watching = False
        self.held: list | None = None          # live events held while this client's replay is sent (``watch since``)
        self.floor: int | None = None          # the replay's end: a live event at or below it was replayed already
        self.console = False                   # sent ``attach``: an operator console, for as long as it is connected
        self.alive = True
        self._wlock = threading.Lock()
        sock.settimeout(SEND_TIMEOUT_S)

    def send(self, data: bytes) -> bool:
        with self._wlock:
            if not self.alive:
                return False
            try:
                self.sock.sendall(data)
                return True
            except OSError:
                self.close()
                return False

    def close(self) -> None:
        self.alive = False
        try:
            self.sock.close()
        except OSError:
            pass


class StationApi:
    """The daemon's API server. ``hello()`` returns the state snapshot sent on connect; ``on_command(msg)`` handles
    any command but ``watch`` and ``ping`` and returns ``(ok, fields)`` (``fields["error"]`` when not ok)."""

    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_PORT, *, version: str = "",
                 hello: Callable[[], dict] | None = None,
                 on_command: Callable[[dict], tuple[bool, dict]] | None = None,
                 on_consoles: Callable[[int], None] | None = None, log_path: str | None = None) -> None:
        self.host, self.port = host, int(port)
        self.log_path = log_path               # the session log ``watch since`` replays (set by the daemon)
        self.version = version
        self._hello = hello or (lambda: {})
        self._on_command = on_command
        self._on_consoles = on_consoles
        self._clients: list[_Client] = []
        self._clock = threading.Lock()
        self._q: "queue.Queue[tuple[bytes, int | None] | None]" = queue.Queue(maxsize=QUEUE_MAX)
        self._srv: socket.socket | None = None
        self._stop = threading.Event()
        self.dropped = 0                       # events dropped on a full queue (telemetry)

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> "StationApi":
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(8)
        self.port = srv.getsockname()[1]
        self._srv = srv
        threading.Thread(target=self._accept, name="api-accept", daemon=True).start()
        threading.Thread(target=self._dispatch, name="api-dispatch", daemon=True).start()
        return self

    def close(self) -> None:
        self._stop.set()
        try:
            self._q.put_nowait(None)
        except queue.Full:
            pass
        if self._srv is not None:
            try:
                self._srv.close()
            except OSError:
                pass
        with self._clock:
            for c in self._clients:
                c.close()
            self._clients.clear()

    # ------------------------------------------------------------------ events
    def publish(self, rec: dict, wall: float | None = None, off: int | None = None) -> None:
        """Queue one event for every watching client. Never blocks and never raises (the station's log calls it)."""
        try:
            ev = {"type": "event", "wall": round(time.time() if wall is None else wall, 4)}
            if off is not None:
                ev["off"] = int(off)
            self._q.put_nowait((_line({**ev, "rec": rec}), off))
        except queue.Full:
            self.dropped += 1
        except Exception:                      # noqa: BLE001 -- an unserialisable record never reaches the station
            self.dropped += 1

    def watchers(self) -> int:
        """Connected clients that sent ``watch``."""
        with self._clock:
            return sum(1 for c in self._clients if c.watching and c.alive)

    def consoles(self) -> int:
        """Connected clients that sent ``attach`` (operator consoles)."""
        with self._clock:
            return sum(1 for c in self._clients if c.console and c.alive)

    def _consoles_changed(self) -> None:
        if self._on_consoles is None or self._stop.is_set():
            return
        try:
            self._on_consoles(self.consoles())
        except Exception:                      # noqa: BLE001 -- the daemon's fault never takes the API down
            pass

    def log_sink(self, rec: dict, wall: float, off: int | None = None) -> None:
        """The `station_v0_03.LOG_OFFSET_SINKS` entry: every session-log record, as written, with its end offset."""
        self.publish(rec, wall, off)

    def _dispatch(self) -> None:
        while not self._stop.is_set():
            item = self._q.get()
            if item is None:
                return
            data, off = item
            with self._clock:
                clients = [c for c in self._clients if c.alive and c.watching]
                held = [c for c in clients if c.held is not None]
                for c in held:
                    c.held.append((data, off))
            for c in clients:
                if c not in held and not (off is not None and c.floor is not None and off <= c.floor):
                    c.send(data)
            with self._clock:
                self._clients = [c for c in self._clients if c.alive]

    # ------------------------------------------------------------------ connections
    def _accept(self) -> None:
        while not self._stop.is_set():
            try:
                sock, addr = self._srv.accept()
            except OSError:
                return
            c = _Client(sock, addr)
            with self._clock:
                self._clients.append(c)
            threading.Thread(target=self._serve, args=(c,), name="api-client", daemon=True).start()

    def _serve(self, c: _Client) -> None:
        try:
            state = self._hello()
        except Exception as e:                 # noqa: BLE001
            state = {"error": repr(e)}
        c.send(_line({"type": "hello", "version": self.version, "state": state}))
        buf = b""
        while c.alive and not self._stop.is_set():
            try:
                chunk = c.sock.recv(65536)
            except socket.timeout:             # the socket keeps SEND_TIMEOUT_S for the dispatcher's sends
                continue
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                if raw.strip():
                    self._command(c, raw)
        c.close()
        if c.console:
            self._consoles_changed()           # a console left (closed, or died: the OS closes its socket)

    def _watch_since(self, c: _Client, cid, since) -> None:
        """``watch`` from a log offset: hold this client's live events, send the log's records from ``since`` to its
        end, then the held events past what the replay sent, then go live. The station writes a record to the file
        before it publishes it, under one lock (`station_v0_03._LOG_LOCK`), so a live event either lies inside the
        replayed bytes (and is dropped, held or still queued: the client's ``floor``) or after them (and is sent):
        nothing lost, nothing twice."""
        try:
            since = int(since)
            size = os.path.getsize(self.log_path) if self.log_path else None
        except (TypeError, ValueError, OSError):
            size = None
        if size is None or since < 0 or since > size:
            c.send(_line({"type": "reply", "reply": cid, "ok": False,
                          "error": "no session log to replay" if size is None else
                          f"offset {since} is not in the session log ({size} B)"}))
            return
        with self._clock:
            c.held = []
            c.watching = True
        c.send(_line({"type": "reply", "reply": cid, "ok": True, "watching": True, "since": since}))
        end = since
        try:
            with open(self.log_path, "rb") as fh:
                fh.seek(since)
                for raw in fh:
                    if not raw.endswith(b"\n"):
                        break                      # a record still being written: the live stream carries it
                    end += len(raw)
                    try:
                        rec = json.loads(raw)
                    except ValueError:
                        continue
                    if not c.send(_line({"type": "event", "wall": None, "off": end, "replay": True, "rec": rec})):
                        break
        except OSError:
            pass
        with self._clock:
            c.floor = end        # an event still in the dispatcher's queue may be in the replayed bytes too
        while True:
            with self._clock:
                held, c.held = c.held, ([] if c.held else None)
            if not held:
                return
            for data, off in held:
                if off is None or off > end:
                    c.send(data)

    def _command(self, c: _Client, raw: bytes) -> None:
        try:
            msg = json.loads(raw)
            if not isinstance(msg, dict):
                raise ValueError("not an object")
        except ValueError as e:
            c.send(_line({"type": "reply", "reply": None, "ok": False, "error": f"bad JSON: {e}"}))
            return
        cid, cmd = msg.get("id"), msg.get("cmd")
        if cmd == "watch":
            if msg.get("since") is not None and msg.get("enable", True):
                self._watch_since(c, cid, msg.get("since"))
                return
            c.watching = bool(msg.get("enable", True))
            c.send(_line({"type": "reply", "reply": cid, "ok": True, "watching": c.watching}))
            return
        if cmd == "ping":
            c.send(_line({"type": "reply", "reply": cid, "ok": True, "wall": round(time.time(), 4)}))
            return
        if cmd == "attach":
            first = not c.console
            c.console = True
            c.send(_line({"type": "reply", "reply": cid, "ok": True, "consoles": self.consoles()}))
            if first:
                self._consoles_changed()
            return
        if self._on_command is None:
            c.send(_line({"type": "reply", "reply": cid, "ok": False, "error": f"unknown command {cmd!r}"}))
            return
        try:
            ok, fields = self._on_command(msg)
        except Exception as e:                 # noqa: BLE001 -- a handler fault is the client's answer, not a crash
            ok, fields = False, {"error": repr(e)}
        c.send(_line({"type": "reply", "reply": cid, "ok": bool(ok), **(fields or {})}))


#: The audio tap's period: 5 events a second (PRD §2.10a step 4).
AUDIO_TAP_PERIOD_S = 0.2
#: At most this much audio per event: a stalled tap resumes from now, not with a backlog.
AUDIO_TAP_MAX_S = 0.5


def audio_event(x, fs: int) -> dict:
    """One ``audio`` event: mono 16-bit PCM, little-endian, base64. An addition within API 1 (§2.10a step 4 named a
    128-bin spectrum; the operator's band display also draws the I/Q scatter, the level and BW99 from the audio, so the
    daemon sends the audio and the client computes what it draws: 96 kB/s at 48 kHz over loopback)."""
    import base64  # noqa: PLC0415

    import numpy as np  # noqa: PLC0415

    pcm = np.clip(np.asarray(x, dtype=np.float32), -1.0, 1.0 - 1.0 / 32768)
    pcm = np.round(pcm * 32768.0).astype("<i2")
    return {"event": "audio", "fs": int(fs), "n": int(pcm.size),
            "pcm16": base64.b64encode(pcm.tobytes()).decode("ascii")}


class AudioTap:
    """Publishes the station's own capture as ``audio`` events while a client watches.

    It reads the capture's history ring (:meth:`radio.streaming.SoundCardStreamingCapture.history_since`), which every
    PortAudio callback writes whether or not a receive window is open, so the operator sees the band during a contact,
    between windows and while the station transmits (its own signal through the rig's monitor, if any). It never opens
    the sound card. ``capture`` returns the live capture or None (default :func:`radio.streaming.live_capture`)."""

    def __init__(self, api: StationApi, capture: Callable | None = None,
                 period_s: float = AUDIO_TAP_PERIOD_S) -> None:
        if capture is None:
            from radio.streaming import live_capture as capture  # noqa: PLC0415
        self.api, self._capture, self.period_s = api, capture, float(period_s)
        self._stop = threading.Event()
        self._cursor: dict[int, int] = {}       # id(capture) -> its ring cursor
        self.events = 0

    def start(self) -> "AudioTap":
        threading.Thread(target=self._run, name="api-audio", daemon=True).start()
        return self

    def close(self) -> None:
        self._stop.set()

    def tick(self) -> bool:
        """One read: publish the audio since the last, if a client watches and a capture is open."""
        if not self.api.watchers():
            return False
        cap = self._capture()
        if cap is None:
            return False
        key = id(cap)
        first = key not in self._cursor
        x, cur = cap.history_since(self._cursor.get(key, 0), int(cap.rate * AUDIO_TAP_MAX_S))
        self._cursor = {key: cur}
        if first or x.size == 0:                  # a new capture starts from now, not from its ring's past
            return False
        self.api.publish(audio_event(x, cap.rate))
        self.events += 1
        return True

    def _run(self) -> None:
        while not self._stop.wait(self.period_s):
            try:
                self.tick()
            except Exception:                     # noqa: BLE001 -- the display never takes the station down
                pass
