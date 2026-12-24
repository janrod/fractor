"""Inbox, sent items and contact history — what an operator reads after the contact.

`prd_alpha_operator_ui_and_installer.md` §4.6. Since H-file (2026-11-07) the station writes its own inbox
(`--inbox DIR`, `radio.inbox.write_delivery`): a verified delivery is ``<UTC>_<PEER>_<sid>.bin`` with a
``.json`` sidecar, and a session that heard a peer and did not deliver leaves only the sidecar, saying why.
The UI reads those files and never writes a received payload itself (revision 1 parsed the responder's
``received: b'…'`` stdout line; that is gone).

The sent side is the UI's own record, because the station keeps none: the payload is written to
``<data>/sent/<stem>.bin`` *before* the contact and handed to the station as ``--message-file``, so what
is filed as sent is byte for byte what the station read; its sidecar is completed with the outcome
when the session ends.

**Received data is untrusted** (§4.7.4): nothing here opens, executes or renders a payload; the station
named the files from a timestamp, a filtered callsign and the session id, never from the wire.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path


def _stamp(t: _dt.datetime | None = None) -> str:
    t = t or _dt.datetime.now(_dt.timezone.utc)
    return t.strftime("%Y%m%dT%H%M%SZ")


def is_text(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


@dataclass
class Message:
    path: Path | None       # the .bin; None for a received session that delivered nothing
    meta: dict
    sidecar: Path | None = None

    @property
    def size(self) -> int:
        return int(self.meta.get("bytes") or 0)

    @property
    def delivered(self) -> bool:
        return bool(self.meta.get("delivered", self.path is not None))

    def preview(self, limit: int = 400) -> str:
        if self.path is None:
            return f"(nothing delivered: {self.meta.get('reason') or 'incomplete'})"
        try:
            data = self.path.read_bytes()[:limit * 4]
        except OSError:
            return "(missing)"
        if is_text(data):
            return data.decode("utf-8", errors="replace")[:limit]
        return f"(binary, {self.size} bytes)"


# --------------------------------------------------------------------------- received (the station's)
def received_from_sidecar(side: Path) -> Message | None:
    """One station sidecar -> a message; None for unreadable JSON or a payload named but missing."""
    try:
        meta = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    name = meta.get("payload")
    if name:
        b = side.parent / Path(str(name)).name      # a name, never a path from the file
        if not b.is_file():
            return None
        return Message(b, meta, side)
    return Message(None, meta, side)


def list_received(folder: Path, *, include_undelivered: bool = True) -> list[Message]:
    """The station's inbox, newest first (its names start with the UTC stamp)."""
    out = []
    if not folder.is_dir():
        return out
    for side in sorted(folder.glob("*.json"), reverse=True):
        m = received_from_sidecar(side)
        if m is not None and (include_undelivered or m.delivered):
            out.append(m)
    return out


def received_for_log(folder: Path, log_path: Path | str, seen: set[str]) -> list[Message]:
    """Sidecars the station wrote for one session log (``extra={"log": ...}``) not yet in ``seen``."""
    out = []
    for m in list_received(folder):
        key = m.sidecar.name if m.sidecar else ""
        if key and key not in seen and str(m.meta.get("log") or "") == str(log_path):
            seen.add(key)
            out.append(m)
    return out


# --------------------------------------------------------------------------- sent (the UI's)
def begin_sent(sent: Path, data: bytes, *, session_id: int | None, peer: str = "",
               source_name: str = "", log_path: str | None = None, log_offset: int | None = None,
               when: _dt.datetime | None = None) -> Message:
    """Write the payload the station will send (its ``--message-file``) and an open sidecar."""
    sent.mkdir(parents=True, exist_ok=True)
    stem = f"{_stamp(when)}_s{session_id if session_id is not None else 'x'}"
    bin_path = sent / f"{stem}.bin"
    n = 1
    while bin_path.exists():
        n += 1
        bin_path = sent / f"{stem}-{n}.bin"
    meta = {
        "direction": "sent",
        "peer": peer or "",
        "session_id": session_id,
        "utc": (when or _dt.datetime.now(_dt.timezone.utc)).isoformat(timespec="seconds"),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "text": is_text(data),
        "source_name": source_name,
        "outcome": "in progress",
        "session_log": log_path,
        # where the station's log stood when the call was asked for: a console that reattaches to the station (option
        # C) finishes this record from the first ``session`` record after it, never an earlier contact's
        "session_log_offset": log_offset,
    }
    bin_path.write_bytes(data)
    side = bin_path.with_suffix(".json")
    side.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return Message(bin_path, meta, side)


def finish_sent(msg: Message, *, outcome: str, session_rec: dict | None, peer: str = "") -> Message:
    rec = session_rec or {}
    msg.meta.update(outcome=outcome, keydowns=rec.get("keydowns"),
                    goodput_bps=rec.get("goodput_bps"), peer=peer or msg.meta.get("peer", ""))
    if msg.sidecar is not None:
        msg.sidecar.write_text(json.dumps(msg.meta, indent=1), encoding="utf-8")
    return msg


def close_stale_sent(folder: Path) -> list[Message]:
    """File every Sent record still "in progress" as "not completed" (UI review A6, `stack-sim` 2026-12-11): when the
    console process dies mid-contact its station follows it within seconds (PTT released, verified) and the message
    is not delivered, but the record the dead console would have closed stayed "in progress" for ever. Called when a
    console starts its station, holding the machine's station lock, so no other console is sending."""
    out = []
    for m in list_messages(folder):
        if m.meta.get("outcome") == "in progress":
            out.append(finish_sent(m, outcome="not completed", session_rec=None))
    return out


def list_messages(folder: Path) -> list[Message]:
    """The sent folder, newest first. A sidecar without its .bin (or unreadable JSON) is skipped."""
    out = []
    if not folder.is_dir():
        return out
    for side in sorted(folder.glob("*.json"), reverse=True):
        b = side.with_suffix(".bin")
        try:
            meta = json.loads(side.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if b.exists():
            out.append(Message(b, meta, side))
    return out


# --------------------------------------------------------------------------- history
@dataclass
class SessionSummary:
    log: Path
    started: str
    role: str
    peer: str
    outcome: str
    delivered_bytes: int | None
    goodput_bps: float | None
    keydowns: int | None
    rungs: list
    dial_hz: float | None


def summarise_log(path: Path) -> list[SessionSummary]:
    """One station JSONL -> one summary per session in it (``--serve`` logs several)."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out: list[SessionSummary] = []
    started, role, peer, dial, rungs, acked = "", "", "", None, [], None
    for ln in lines:
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        ev = rec.get("event")
        role = rec.get("role") or role
        if ev == "start":
            started = str(rec.get("started_at") or started)
        elif ev == "preflight" and rec.get("freq_hz"):
            dial = float(rec["freq_hz"])
        elif ev == "peer":
            peer = str(rec.get("peer_callsign") or "")
        elif ev == "tx" and rec.get("rung") is not None:
            if rec.get("stream_bytes"):
                acked = rec.get("stream_acked")
            if rec["rung"] not in rungs:
                rungs.append(rec["rung"])
        elif ev == "session":
            failed = rec.get("integrity_failed") or rec.get("peer_integrity_abort")
            if role == "responder":
                outcome = "received" if rec.get("delivered_bytes") and not failed else "failed"
            else:
                ok = rec.get("delivery_complete") or (rec.get("done") and not rec.get("gave_up"))
                outcome = "delivered" if ok and not failed else "failed"
            if role == "responder" and not peer and not rec.get("delivered_bytes"):
                # a listen nobody called (the always-on station's idle listen, ended by a Send or a restart): not a
                # contact (bench 2026-12-06: a "failed" row before every Send)
                peer, rungs, acked = "", [], None
                continue
            nbytes = rec.get("delivered_bytes")
            if role != "responder" and not nbytes and acked:
                # a sender's bytes are what the peer acknowledged; delivered_bytes counts what it received back
                nbytes = acked
            out.append(SessionSummary(path, started, role, peer, outcome,
                                      nbytes, rec.get("goodput_bps") or None,
                                      rec.get("keydowns"), sorted(rungs), dial))
            peer, rungs, acked = "", [], None
    if not out and lines and (peer or role == "initiator"):
        out.append(SessionSummary(path, started, role, peer, "incomplete", None, None,
                                  None, sorted(rungs), dial))
    return out


def history(sessions_dir: Path, limit: int = 200) -> list[SessionSummary]:
    rows: list[SessionSummary] = []
    if not sessions_dir.is_dir():
        return rows
    for p in sorted(sessions_dir.glob("*.jsonl"), reverse=True)[:limit]:
        rows.extend(summarise_log(p))
    return rows
