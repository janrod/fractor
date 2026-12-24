"""H-file's inbox (`docs/reference/prd_file_send_2026-11-06.md` §4, F2 and F4): only a verified delivery is written
as a payload, a hostile peer callsign never leaves the inbox, and nothing is ever overwritten."""
import hashlib
import json
import os

import pytest

from radio.inbox import (MESSAGE_FILE_MAX_BYTES, InboxError, prepare_inbox, read_message_file, safe_callsign,
                         write_delivery)

T0 = 1_793_000_000.0   # a fixed instant, so two writes land in the same second


def test_a_delivery_writes_the_bytes_and_a_sidecar_that_hashes_them(tmp_path):
    data = bytes(range(256)) * 3
    side = write_delivery(tmp_path, data=data, delivered=True, peer_callsign="JA1CALL", session_id=7, now=T0)
    assert (tmp_path / side["payload"]).read_bytes() == data
    meta = json.loads((tmp_path / side["sidecar"]).read_text())
    assert meta["delivered"] is True and meta["bytes"] == len(data)
    assert meta["sha256"] == hashlib.sha256(data).hexdigest()
    assert side["payload"].endswith("_JA1CALL_007.bin")


@pytest.mark.parametrize("reason", ["integrity_failed", "incomplete"])
def test_an_undelivered_session_leaves_a_sidecar_and_no_payload(tmp_path, reason):
    """F2: whatever bytes are handed in, nothing of them is written when the session did not deliver."""
    side = write_delivery(tmp_path, data=b"unverified prefix", delivered=False, reason=reason,
                          peer_callsign="JA1CALL", session_id=7, now=T0)
    assert side["payload"] is None
    assert [p.suffix for p in tmp_path.iterdir()] == [".json"]
    meta = json.loads((tmp_path / side["sidecar"]).read_text())
    assert meta == {**meta, "delivered": False, "reason": reason, "bytes": 0, "sha256": None}
    assert b"unverified" not in (tmp_path / side["sidecar"]).read_bytes()


@pytest.mark.parametrize("call", ["../../etc", "A/B", "", None, "X" * 40, "ja1call/p", "..", "a\x00b", "../"])
def test_a_hostile_callsign_never_names_a_path_outside_the_inbox(tmp_path, call):
    """F4: the callsign is the only wire content in a name; it reduces to [A-Z0-9-]."""
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    side = write_delivery(inbox, data=b"x", delivered=True, peer_callsign=call, session_id=1, now=T0)
    for name in (side["payload"], side["sidecar"]):
        assert (inbox / name).resolve().parent == inbox.resolve()
        assert "/" not in name and ".." not in name
    assert sorted(p.name for p in tmp_path.iterdir()) == ["inbox"]


def test_safe_callsign_keeps_a_real_callsign_and_bounds_the_rest():
    assert safe_callsign("JA1CALL") == "JA1CALL"
    assert safe_callsign("ja1call/p") == "JA1CALL-P"
    assert safe_callsign("../../etc") == "ETC"
    assert safe_callsign("") == safe_callsign(None) == safe_callsign("//") == "UNKNOWN"
    assert len(safe_callsign("X" * 40)) == 12


def test_two_deliveries_in_the_same_second_never_overwrite(tmp_path):
    """F4: same peer, session and second: the second pair takes a suffix, the first is intact."""
    a = write_delivery(tmp_path, data=b"first", delivered=True, peer_callsign="JA1CALL", session_id=7, now=T0)
    b = write_delivery(tmp_path, data=b"second", delivered=True, peer_callsign="JA1CALL", session_id=7, now=T0)
    c = write_delivery(tmp_path, data=b"", delivered=False, peer_callsign="JA1CALL", session_id=7, now=T0)
    assert len({a["payload"], b["payload"], a["sidecar"], b["sidecar"], c["sidecar"]}) == 5
    assert (tmp_path / a["payload"]).read_bytes() == b"first"
    assert (tmp_path / b["payload"]).read_bytes() == b"second"
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".")]   # no temporary left behind


def test_read_message_file_refuses_empty_missing_oversized_and_directories(tmp_path):
    """F5, the file half: each refusal is an InboxError, raised before anything opens."""
    ok = tmp_path / "ok.bin"
    ok.write_bytes(b"\x00\xff" * 10)
    assert read_message_file(ok) == b"\x00\xff" * 10
    edge = tmp_path / "edge.bin"
    edge.write_bytes(b"a" * MESSAGE_FILE_MAX_BYTES)
    assert len(read_message_file(edge)) == MESSAGE_FILE_MAX_BYTES
    (tmp_path / "empty").write_bytes(b"")
    (tmp_path / "big").write_bytes(b"a" * (MESSAGE_FILE_MAX_BYTES + 1))
    for bad in ("empty", "big", "missing", "."):
        with pytest.raises(InboxError):
            read_message_file(tmp_path / bad)


def test_prepare_inbox_creates_the_directory_and_refuses_an_unwritable_one(tmp_path):
    d = prepare_inbox(tmp_path / "a" / "b")
    assert d.is_dir() and not list(d.iterdir())
    ro = tmp_path / "ro"
    ro.mkdir()
    os.chmod(ro, 0o500)
    try:
        if os.access(ro, os.W_OK):        # running as root: permissions do not bind
            pytest.skip("permissions do not bind for this user")
        with pytest.raises(InboxError):
            prepare_inbox(ro)
    finally:
        os.chmod(ro, 0o700)
    blocker = tmp_path / "file"
    blocker.write_bytes(b"")
    with pytest.raises(InboxError):
        prepare_inbox(blocker)


def _no_hard_links(monkeypatch):
    def refuse(src, dst, *a, **k):
        raise OSError(1, "Operation not permitted")       # what macOS and Linux return on FAT / exFAT
    monkeypatch.setattr(os, "link", refuse)


def test_a_file_system_without_hard_links_still_delivers_and_never_overwrites(tmp_path, monkeypatch):
    """A FAT or exFAT USB stick, the likely inbox on a Pi: the delivery lands, the inbox check passes, and the
    second delivery in the same second still takes a new name."""
    _no_hard_links(monkeypatch)
    assert prepare_inbox(tmp_path) == tmp_path
    a = write_delivery(tmp_path, data=b"first", delivered=True, peer_callsign="JA1CALL", session_id=7, now=T0)
    b = write_delivery(tmp_path, data=b"second", delivered=True, peer_callsign="JA1CALL", session_id=7, now=T0)
    assert (tmp_path / a["payload"]).read_bytes() == b"first"
    assert (tmp_path / b["payload"]).read_bytes() == b"second"
    assert json.loads((tmp_path / b["sidecar"]).read_text())["sha256"] == hashlib.sha256(b"second").hexdigest()
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".")]


def test_a_failed_write_leaves_no_temporary_and_no_payload(tmp_path, monkeypatch):
    """A full disk at the end of a session: the error reaches the caller, and the inbox holds nothing partial."""
    def full(fd):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError):
        write_delivery(tmp_path, data=b"x" * 100, delivered=True, peer_callsign="JA1CALL", session_id=7, now=T0)
    assert list(tmp_path.iterdir()) == []
