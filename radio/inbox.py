"""The station's durable inbox and file payloads (H-file, `docs/reference/prd_file_send_2026-11-06.md`).

The modem moves bytes and the receiving station names what it stores, as VARA and ARDOP leave naming to their host
application: no file name crosses the wire, so the wire is unchanged. The one piece of wire content that reaches the
file system is the peer's callsign, and it is hostile input (`prior_art_arq.md` "The one-way plane"): it is reduced
to ``[A-Z0-9-]`` before it is part of a name.

What is delivered is only ever what the session verified (`TurnSession.received_data`, the stream CRC-32, owner gate
2026-09-28) -- B2F's "deliver nothing unverified". A session that heard a peer but did not deliver leaves a sidecar
saying so, and no payload.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import time
from pathlib import Path

#: The largest payload ``--message-file`` sends: the largest transfer proven two-way on the bench (200 kB,
#: `RF-bench`). A file beyond what has been flown is refused rather than attempted.
MESSAGE_FILE_MAX_BYTES = 200_000

#: Longest callsign kept in a name; ITU callsigns are at most 7 characters, portable forms a few more.
_CALL_MAX = 12


class InboxError(ValueError):
    """A file payload or an inbox that cannot be used; raised before any radio opens."""


def read_message_file(path: str | os.PathLike) -> bytes:
    """The bytes of ``path`` to send, or :class:`InboxError` if it is unreadable, empty or too large."""
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError as e:
        raise InboxError(f"--message-file {path}: {e.strerror or e}") from e
    if not p.is_file():
        raise InboxError(f"--message-file {path}: not a regular file")
    if size == 0:
        raise InboxError(f"--message-file {path}: the file is empty")
    if size > MESSAGE_FILE_MAX_BYTES:
        raise InboxError(f"--message-file {path}: {size} bytes is over the {MESSAGE_FILE_MAX_BYTES}-byte limit "
                         f"(the largest transfer proven on the bench)")
    try:
        data = p.read_bytes()
    except OSError as e:
        raise InboxError(f"--message-file {path}: {e.strerror or e}") from e
    if len(data) > MESSAGE_FILE_MAX_BYTES:     # grew between stat and read
        raise InboxError(f"--message-file {path}: over the {MESSAGE_FILE_MAX_BYTES}-byte limit")
    return data


def prepare_inbox(path: str | os.PathLike) -> Path:
    """Create the inbox directory if needed and prove it writable, or raise :class:`InboxError`.

    Checked at start-up, before any radio opens, so a bad inbox refuses the start instead of losing a delivery
    at the end of a session."""
    d = Path(path).expanduser()
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / f".fractor-write-probe-{os.getpid()}"
        _atomic_write(probe, b"")       # the same write a delivery makes, so its failure surfaces here
        probe.unlink()
    except OSError as e:
        raise InboxError(f"--inbox {path}: not writable ({e.strerror or e})") from e
    return d


def safe_callsign(call: str | None) -> str:
    """The peer's callsign as a file-name component: ``[A-Z0-9-]``, at most 12 characters, else ``UNKNOWN``."""
    s = re.sub(r"[^A-Z0-9-]", "", str(call or "").upper().replace("/", "-")).strip("-")
    return s[:_CALL_MAX] or "UNKNOWN"


#: ``os.link`` errors that mean the file system has no hard links (FAT and exFAT, the usual USB stick, and some
#: network shares), not that ``p`` exists.
_NO_LINK = frozenset({errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EXDEV})


def _atomic_write(p: Path, data: bytes) -> None:
    """Write ``data`` to ``p`` by a temporary name and a link, so a reader never sees a partial file; never
    replaces an existing ``p`` (the link fails instead).

    Where the file system has no hard links, an exclusive placeholder claims ``p`` and the rename fills it: a
    reader can see an empty ``p`` for an instant, and another writer can still never take its name. The
    temporary is removed on every path, a failed write included."""
    tmp = p.with_name(f".{p.name}.tmp-{os.getpid()}")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, p)             # fails if p exists: never overwrite a delivery
        except OSError as e:
            if e.errno not in _NO_LINK:
                raise
            os.close(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))   # FileExistsError if taken
            os.replace(tmp, p)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:       # renamed into place, or never created
            pass


def write_delivery(inbox: str | os.PathLike, *, data: bytes, delivered: bool, reason: str = "",
                   peer_callsign: str | None = None, session_id: int | None = None,
                   extra: dict | None = None, now: float | None = None) -> dict:
    """Record one session in ``inbox``: ``<UTC>_<PEER>_<sid>.bin`` when ``delivered``, and always a ``.json``
    sidecar beside it. Returns the sidecar's contents (with the paths written).

    ``data`` must be what the session verified; when ``delivered`` is False nothing of it is written, whatever
    ``data`` holds (B2F: deliver nothing unverified)."""
    d = Path(inbox).expanduser()
    t = time.gmtime(time.time() if now is None else now)
    sid = "x" if session_id is None else f"{int(session_id):03d}"
    stem = f"{time.strftime('%Y%m%dT%H%M%SZ', t)}_{safe_callsign(peer_callsign)}_{sid}"
    # One stem for the pair: pick it so that neither name exists yet.
    n = 0
    while True:
        s = stem if n == 0 else f"{stem}-{n}"
        if not (d / f"{s}.bin").exists() and not (d / f"{s}.json").exists():
            break
        n += 1
    side = {"delivered": bool(delivered), "reason": "" if delivered else (reason or "incomplete"),
            "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", t), "peer_callsign": str(peer_callsign or ""),
            "session_id": session_id}
    if delivered:
        payload = d / f"{s}.bin"
        _atomic_write(payload, bytes(data))
        side.update(bytes=len(data), sha256=hashlib.sha256(bytes(data)).hexdigest(), payload=payload.name)
    else:
        side.update(bytes=0, sha256=None, payload=None)
    side.update(extra or {})
    meta = d / f"{s}.json"
    _atomic_write(meta, (json.dumps(side, indent=2, sort_keys=True) + "\n").encode())
    side["sidecar"] = meta.name
    return side
