"""The console's side of the station daemon's local API (`scripts/stations/station_api.py`, PRD ui_design_system
§2.10a): one short connection per command. A command the daemon runs between sessions (``check``, ``ptt_test``,
``calibrate``) answers with a ``<cmd>_result`` event carrying the command's id, so the connection watches first and
waits for that event."""
from __future__ import annotations

import json
import socket
import time

from station_cmd import STATION_API_PORT

DEFERRED = ("check", "ptt_test", "calibrate", "tune")


def command(cmd: str, *, port: int = STATION_API_PORT, timeout_s: float = 5.0, **fields) -> dict:
    """Send one command; return the daemon's reply, or for a deferred command its result event's fields.
    ``{"ok": False, "error": ...}`` when the daemon is not up or does not answer in time."""
    deferred = cmd in DEFERRED
    deadline = time.monotonic() + (max(timeout_s, 90.0) if deferred else timeout_s)
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=2.0) as sk:
            sk.settimeout(1.0)
            buf = b""

            def lines():
                nonlocal buf
                while time.monotonic() < deadline:
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        try:
                            yield json.loads(line)
                        except ValueError:
                            continue
                    try:
                        chunk = sk.recv(65536)
                    except socket.timeout:
                        continue
                    if not chunk:
                        return
                    buf += chunk
            if deferred:
                sk.sendall(b'{"cmd": "watch", "id": 0}\n')
            sk.sendall((json.dumps({"cmd": cmd, "id": 1, **fields}) + "\n").encode())
            replied = False
            for m in lines():
                if m.get("type") == "reply" and m.get("reply") == 1:
                    if not m.get("ok") or not deferred:
                        return {k: v for k, v in m.items() if k not in ("api", "type", "reply")}
                    replied = True
                elif deferred and replied and m.get("type") == "event":
                    rec = m.get("rec") or {}
                    if rec.get("event") == f"{cmd}_result" and rec.get("cid") == 1:
                        return {k: v for k, v in rec.items() if k not in ("event", "cid")}
    except OSError as e:
        return {"ok": False, "error": f"the station is not reachable ({e.strerror or e})"}
    return {"ok": False, "error": "the station did not answer in time"}
