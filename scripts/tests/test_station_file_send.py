"""H-file through the deployable (`docs/reference/prd_file_send_2026-11-06.md` §4): `--message-file` and `--inbox`
on the station's own dry run (the mock loopback plays both ends), and every refusal before a radio opens."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"
CALL = "JA1CALL"


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("station_v0_03_file_send", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _dry(st, monkeypatch, *extra):
    monkeypatch.setattr(st, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("FRACTOR_INBOX", raising=False)
    return st.main(["--role", "initiator", "--callsign", CALL, "--dry-run", "--dry-run-snr", "25",
                    "--session-id", "9", "--no-log", *extra])


def _inbox(d: Path):
    sides = [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))]
    return sides, {p.name: p.read_bytes() for p in d.glob("*.bin")}


@pytest.mark.slow
@pytest.mark.parametrize("n", [1, 1000, 20_000])
def test_a_binary_file_arrives_in_the_inbox_bit_exact(st, monkeypatch, capsys, tmp_path, n):
    """F1: random bytes (incompressible, every byte value) through the whole stack, SHA-256 equal."""
    import numpy as np
    data = np.random.default_rng(n).integers(0, 256, n, dtype=np.uint8).tobytes()
    src = tmp_path / "payload.bin"
    src.write_bytes(data)
    rc = _dry(st, monkeypatch, "--message-file", str(src), "--inbox", str(tmp_path / "inbox"))
    out = capsys.readouterr().out
    assert rc == 0 and "WIRING OK" in out, out[-2000:]
    sides, bins = _inbox(tmp_path / "inbox")
    assert len(sides) == 1 and sides[0]["delivered"] is True and sides[0]["bytes"] == n
    assert sides[0]["sha256"] == hashlib.sha256(data).hexdigest()
    assert list(bins.values()) == [data]
    assert sides[0]["peer_callsign"] == CALL and sides[0]["session_id"] == 9


@pytest.mark.slow
def test_a_text_file_and_the_same_message_deliver_identical_bytes(st, monkeypatch, capsys, tmp_path):
    """F1 and F3: `--message-file` of a text equals `--message` of it, byte for byte."""
    text = "QSL de JA1CALL, 73 — Fractor file send"
    src = tmp_path / "msg.txt"
    src.write_text(text, encoding="utf-8")
    assert _dry(st, monkeypatch, "--message-file", str(src), "--inbox", str(tmp_path / "a")) == 0
    assert _dry(st, monkeypatch, "--message", text, "--inbox", str(tmp_path / "b")) == 0
    capsys.readouterr()
    (_, a), (_, b) = _inbox(tmp_path / "a"), _inbox(tmp_path / "b")
    assert list(a.values()) == list(b.values()) == [text.encode("utf-8")]


@pytest.mark.slow
def test_without_the_options_nothing_is_written(st, monkeypatch, capsys, tmp_path):
    """F3: no `--inbox`, no file: the dry run is the one it always was and writes nothing."""
    monkeypatch.chdir(tmp_path)
    assert _dry(st, monkeypatch, "--message", "plain") == 0
    out = capsys.readouterr().out
    assert "WIRING OK" in out and "inbox ->" not in out and "payload:" not in out
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("case", ["empty", "missing", "oversized", "both", "responder", "unwritable"])
def test_every_refusal_comes_before_a_radio_opens(st, monkeypatch, capsys, tmp_path, case):
    """F5: each bad combination exits EXIT_PREFLIGHT from main(), and neither the dry run nor live() runs."""
    reached = []
    monkeypatch.setattr(st, "dry_run", lambda args: reached.append("dry") or 0)
    monkeypatch.setattr(st, "live", lambda args, *a, **k: reached.append("live") or 0)
    monkeypatch.setattr(st, "serve", lambda args: reached.append("serve") or 0)
    f = tmp_path / "f.bin"
    f.write_bytes(b"x" * {"empty": 0, "oversized": st_max() + 1}.get(case, 10))
    args = {"empty": ["--message-file", str(f)], "missing": ["--message-file", str(tmp_path / "nope")],
            "oversized": ["--message-file", str(f)], "both": ["--message-file", str(f), "--message", "hi"],
            "responder": ["--message-file", str(f), "--role", "responder"],
            "unwritable": ["--inbox", str(f / "sub")]}[case]
    rc = _dry(st, monkeypatch, *args)
    err = capsys.readouterr().err
    assert rc == st.EXIT_PREFLIGHT and "REFUSED" in err and "nothing was keyed" in err
    assert reached == []


def st_max() -> int:
    from radio.inbox import MESSAGE_FILE_MAX_BYTES
    return MESSAGE_FILE_MAX_BYTES


def test_an_inbox_on_an_initiator_is_a_note_not_a_refusal(st, monkeypatch, capsys, tmp_path):
    """$FRACTOR_INBOX lives in a .env both roles share: an initiator notes it and runs."""
    seen = {}
    monkeypatch.setattr(st, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(st, "live", lambda args, *a, **k: seen.setdefault("inbox", args.inbox) or 0)
    monkeypatch.setattr(st, "normalise_callsign", lambda c: c)
    rc = st.main(["--role", "initiator", "--callsign", CALL, "--inbox", str(tmp_path / "in"), "--vox",
                  "--no-log", "--session-id", "3"])
    assert rc == 0 and seen == {"inbox": None}
    assert "unused on an initiator" in capsys.readouterr().out


def _sess(st, *, delivered, integrity_failed=False, peer="JA1CALL", data=b"msg"):
    return types.SimpleNamespace(role=st.TurnRole.RESPONDER, peer_callsign=peer, session_id=4,
                                 delivery_complete=delivered, integrity_failed=integrity_failed,
                                 received_data=lambda: data if delivered and not integrity_failed else b"")


def test_the_station_writes_only_a_verified_delivery(st, capsys, tmp_path):
    """F2 at the station's seam: a failed check and an incomplete stream leave a sidecar and no payload; a
    session that heard no peer writes nothing."""
    args = types.SimpleNamespace(inbox=str(tmp_path))
    st._record_inbox(args, _sess(st, delivered=False, integrity_failed=True))
    st._record_inbox(args, _sess(st, delivered=False))
    st._record_inbox(args, _sess(st, delivered=False, peer=""))
    sides, bins = _inbox(tmp_path)
    assert bins == {}
    assert sorted(s["reason"] for s in sides) == ["incomplete", "integrity_failed"]
    st._record_inbox(args, _sess(st, delivered=True))
    sides, bins = _inbox(tmp_path)
    assert list(bins.values()) == [b"msg"] and len(sides) == 3
    assert "nothing delivered" in capsys.readouterr().out


def test_an_inbox_write_failure_does_not_raise(st, capsys, tmp_path):
    """A full disk after the session must not turn a delivery into a crash; it says so on stderr."""
    gone = tmp_path / "gone"
    st._record_inbox(types.SimpleNamespace(inbox=str(gone)), _sess(st, delivered=True))
    assert "INBOX WRITE FAILED" in capsys.readouterr().err


def test_a_completed_delivery_is_recorded_before_the_session_ends(st, monkeypatch, tmp_path):
    """The inbox is written the window the message completes, once: a responder that had decoded every frame died in
    its linger (stack-sim 2026-11-10, a stalled capture) and its end-of-session write never ran."""
    from arq.link import AdaptiveLink
    from arq.turn import TurnAction, TurnConfig, TurnSession
    state = {"delivered": False}

    class Responder(TurnSession):
        delivery_complete = property(lambda self: state["delivered"])
        peer_callsign = property(lambda self: CALL)

        def received_data(self):
            return b"msg" if state["delivered"] else b""

    link = AdaptiveLink()
    sess = Responder(st.TurnRole.RESPONDER, session_id=4, k=link.k,
                     config=TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s))
    rx = st.RxTurn(link, sess, lambda *a, **k: None, verbose=False)
    rx.on_delivered = lambda: st._record_inbox(types.SimpleNamespace(inbox=str(tmp_path)), sess)
    monkeypatch.setattr(st, "absorb_window", lambda *a, **k: TurnAction(listen_s=1.0))
    for delivered in (False, True, True):
        state["delivered"] = delivered
        rx.after_decode([], float("nan"), 3, keyed=False, n=1, slots=1, listen_s=1.0)
        assert rx.delivered_recorded is delivered
    sides, bins = _inbox(tmp_path)
    assert list(bins.values()) == [b"msg"] and len(sides) == 1
