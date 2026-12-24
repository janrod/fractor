"""The operator UI's non-UI core: the telemetry reducer, the inbox and sent records, the argv.

`prd_alpha_operator_ui_and_installer.md` revision 2. Each test names the PRD claim it pins. None of these
touch a sound card, a serial port or a rig. The config store and the token gate are in
`test_config_store.py`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

GUI = Path(__file__).resolve().parents[1]
REPO = GUI.parents[1]
sys.path.insert(0, str(GUI))
sys.path.insert(0, str(REPO))

import config_store  # noqa: E402
import contact  # noqa: E402
import inbox  # noqa: E402
import station_cmd  # noqa: E402
from radio.inbox import write_delivery  # noqa: E402


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path / "data"))


# --------------------------------------------------------------------------- contact
def _r(role="initiator", target=""):
    return contact.ContactReducer(role=role, session_id=137, target=target)


def test_initiator_happy_path_states():
    r = _r()
    r.on_event({"event": "start"}, now=0)
    assert r.view.phase == "calling" and "whoever is listening" in r.view.detail
    r.on_event({"event": "preflight", "freq_hz": 21090000, "mode": "PKTUSB"}, now=0)
    r.on_event({"event": "tx", "n": 1, "rung": 3, "info_bps": 669.4, "frames": ["CONNECT"],
                "airtime_s": 2.0}, now=1)
    assert r.view.tx_state(now=2.0) == "tx"
    r.on_event({"event": "turn_timing", "n": 1}, now=3.5)
    assert r.view.tx_state(now=3.6) == "rx"
    r.on_event({"event": "peer", "peer_callsign": "JA1XYZ"}, now=5)
    assert r.view.phase == "connected" and r.view.peer == "JA1XYZ"
    r.on_event({"event": "tx", "n": 2, "rung": 3, "info_bps": 669.4, "frames": ["DATA", "DATA"],
                "airtime_s": 3.0, "stream_acked": 0, "stream_bytes": 400, "rx_frontier": 0}, now=6)
    assert r.view.phase == "sending" and r.view.progress == 0.0
    r.on_event({"event": "rx", "heard": 1, "snr4k_db": 3.1, "frames": ["ACK"], "rung_used": 3}, now=10)
    assert r.view.snr_rx_db == 3.1
    r.on_event({"event": "tx", "n": 3, "rung": 3, "frames": ["DATA"], "airtime_s": 1.0,
                "stream_acked": 300, "stream_bytes": 400}, now=11)
    assert r.view.progress == pytest.approx(0.75)
    r.on_event({"event": "session", "done": True, "gave_up": False, "delivery_complete": True,
                "stream_crc": True, "keydowns": 4, "delivered_bytes": 0, "goodput_bps": 0.0,
                "peer_snr_final": 1.4}, now=20)
    v = r.view
    assert v.phase == "delivered" and v.integrity == "verified" and v.snr_peer_db == 1.4


def test_addressed_call_names_the_partner():
    """`--target` is real since v5: the detail says whom we call, not 'whoever is listening'."""
    r = _r(target="JA1XYZ")
    r.on_event({"event": "start"}, now=0)
    assert r.view.detail == "calling JA1XYZ"


def test_responder_receives():
    r = _r("responder")
    r.on_event({"event": "start"}, now=0)
    assert r.view.phase == "listening"
    r.on_event({"event": "rx", "heard": 2, "frames": ["DATA", "DATA"], "snr4k_db": -3.0,
                "rung_used": 7}, now=1)
    assert r.view.phase == "receiving"
    r.on_event({"event": "session", "done": True, "delivered_bytes": 13, "stream_crc": True}, now=2)
    assert r.view.phase == "received"


def test_stdout_is_never_parsed_for_state():
    r = _r("responder")
    before = (r.view.phase, r.view.detail)
    r.on_line("received: b'hello'")
    assert (r.view.phase, r.view.detail) == before


def test_integrity_failure_is_a_failure_not_a_delivery():
    r = _r("responder")
    r.on_event({"event": "session", "done": True, "delivered_bytes": 50, "integrity_failed": True}, now=0)
    assert r.view.phase == "failed" and r.view.integrity == "failed"
    assert "integrity" in r.view.detail


def test_gave_up_initiator_is_failed_with_a_reason():
    r = _r()
    r.on_event({"event": "session", "done": False, "gave_up": True}, now=0)
    assert r.view.phase == "failed" and "gave up" in r.view.detail


def test_tx_indicator_goes_unknown_never_green_when_the_stream_stalls():
    """PRD F4: a stalled telemetry stream is not evidence of an un-keyed rig."""
    r = _r()
    r.on_event({"event": "tx", "n": 1, "rung": 3, "frames": ["DATA"], "airtime_s": 5.0}, now=0)
    end = 5.0 + contact.KEY_BRACKET_S
    assert r.view.tx_state(now=end) == "tx"
    assert r.view.tx_state(now=end + contact.TX_GRACE_S + 0.01) == "unknown"
    r.on_event({"event": "ptt_watchdog_trip"}, now=1)
    assert r.view.tx_state(now=0.5) == "unknown"


def test_a_cw_id_or_the_drive_ramp_keyed_on_its_own_shows_tx():
    """UI review A2 (2026-12-11): the session-end and calibration IDs and the drive ramp key the rig outside the data
    key-down's `tx` / `turn_timing` bracket. Their `station_id` / `drive_calibration` records come after, so the
    indicator read RX through a whole CW ID. The station's `ptt` records bracket them."""
    r = _r()
    r.on_event({"event": "tx", "n": 1, "rung": 3, "frames": ["DISCONNECT"], "airtime_s": 1.0}, now=0)
    r.on_event({"event": "turn_timing", "n": 1}, now=1.5)
    assert r.view.tx_state(now=2.0) == "rx"
    r.on_event({"event": "ptt", "on": True, "what": "id", "airtime_s": 6.6}, now=2.0)
    assert r.view.tx_state(now=5.0) == "tx"
    assert r.view.tx_state(now=2.0 + 6.6 + contact.KEY_BRACKET_S) == "tx"
    r.on_event({"event": "ptt", "on": False, "what": "id"}, now=8.8)
    assert r.view.tx_state(now=8.9) == "rx"
    # a release that never reports (the station died mid-ID) goes amber one grace past the end, never green
    r.on_event({"event": "ptt", "on": True, "what": "ramp", "airtime_s": 1.0}, now=20.0)
    assert r.view.tx_state(now=20.5) == "tx"
    assert r.view.tx_state(now=20.0 + 1.0 + contact.KEY_BRACKET_S + contact.TX_GRACE_S + 0.01) == "unknown"


def test_refusals_carry_the_stations_own_words():
    r = _r()
    r.on_event({"event": "antenna", "blocked": True, "reason": "declared 15m; 28.13 is not on it"})
    assert r.view.phase == "refused" and "28.13" in r.view.detail
    r2 = _r()
    r2.on_event({"event": "preflight", "blocked": True, "problems": ["rig in USB (voice)"]})
    assert r2.view.phase == "refused" and "voice" in r2.view.detail


def test_serve_mode_opens_a_fresh_contact_after_a_closed_one():
    r = _r("responder")
    r.on_event({"event": "peer", "peer_callsign": "AA1AA"}, now=0)
    r.on_event({"event": "session", "done": True, "delivered_bytes": 3, "stream_crc": True}, now=1)
    r.on_event({"event": "peer", "peer_callsign": "BB2BB"}, now=2)
    assert r.view.peer == "BB2BB" and r.view.delivered_bytes is None
    assert r.history and r.history[0].peer == "AA1AA"


def test_serve_mode_keeps_the_verdict_through_the_next_sessions_start():
    """The next session's start follows the close at once (bench 2026-12-06): the verdict stays until a peer."""
    r = _r("responder")
    r.on_event({"event": "peer", "peer_callsign": "AA1AA"}, now=0)
    r.on_event({"event": "session", "done": True, "delivered_bytes": 3, "stream_crc": True}, now=1)
    r.on_event({"event": "start", "role": "responder"}, now=1.1)
    assert r.view.phase == "received" and r.view.detail.endswith("listening for the next call")
    r.on_event({"event": "peer", "peer_callsign": "BB2BB"}, now=2)
    assert r.view.phase == "connected" and r.view.peer == "BB2BB"


def test_rung_family_matches_the_shipped_ladder_for_every_rung():
    """rung_family() uses a literal set so the UI stays import-light; pin it to the ladder's modes."""
    from arq.rate_control import DEFAULT_LADDER
    for i, op in enumerate(DEFAULT_LADDER):
        assert contact.rung_family(i) == ("robust" if op.mode == "robust" else "coherent"), (i, op.name)
    assert max(contact.ROBUST_RUNGS) < len(DEFAULT_LADDER)


def test_robust_only_note_fires_only_when_every_data_key_down_was_robust():
    """The opening CONNECT is robust by design, so it alone shows nothing (bench 2026-12-06); robust DATA does, and a
    coherent DATA key-down clears it."""
    r = _r()
    r.on_event({"event": "tx", "n": 1, "rung": 4, "frames": ["CONNECT"], "airtime_s": 1}, now=0)
    assert not r.view.robust_only
    r.on_event({"event": "tx", "n": 2, "rung": 4, "frames": ["DATA"], "airtime_s": 1}, now=1)
    assert r.view.robust_only
    r.on_event({"event": "tx", "n": 3, "rung": 3, "frames": ["DATA"], "airtime_s": 1}, now=2)
    assert not r.view.robust_only


def test_a_confirmed_release_after_an_alarm_turns_the_indicator_off_once_the_station_is_gone():
    """Bench 2026-12-06 (F4): after a watchdog trip, the station's verified release and its exit left the chip amber."""
    r = _r()
    r.on_event({"event": "tx", "n": 1, "rung": 3, "frames": ["DATA"], "airtime_s": 1}, now=0)
    r.on_event({"event": "ptt_watchdog_trip"}, now=8)
    assert r.view.tx_state(now=8, running=True) == "unknown"
    r.on_event({"event": "ptt_release", "verdict": "confirmed"}, now=9)
    assert r.view.tx_state(now=9, running=True) == "unknown"       # still running: the alarm stands
    assert r.view.tx_state(now=10, running=False) == "off"


def test_an_alarm_without_a_verified_release_stays_amber_after_exit():
    r = _r()
    r.on_event({"event": "tx", "n": 1, "rung": 3, "frames": ["DATA"], "airtime_s": 2.0}, now=0)
    r.on_event({"event": "ptt_unverified"}, now=5)
    assert r.view.ptt_alarm.startswith("Transmitter may still be keyed") and not r.view.rig_silent
    assert r.view.tx_state(now=6, running=False) == "unknown"


def test_a_rig_that_never_answered_and_was_never_keyed_is_not_a_transmitter_hazard():
    """Bench 2026-12-07: the app started with the IC-7300 off; the station's PTT-off check found rigctld silent before
    anything was keyed, and the console said the transmitter might still be keyed."""
    r = _r()
    for ev in ({"event": "start"}, {"event": "antenna"}, {"event": "preflight"}):
        r.on_event(ev, now=0)
    r.on_event({"event": "ptt_unverified", "device": "/dev/cu.usbserial-0001",
                "last_error": "RigError: rigctld 'T 0' did not answer"}, now=15)
    v = r.view
    assert v.rig_silent and "not answering CAT on /dev/cu.usbserial-0001" in v.ptt_alarm
    assert "Nothing was transmitted" in v.ptt_alarm and "may still be keyed" not in v.ptt_alarm
    assert v.tx_state(now=16, running=False) == "off"
    assert any("not answering CAT" in a["text"] for a in r.activity)
    assert not any("PTT hazard" in a["text"] for a in r.activity)


def test_any_keying_makes_a_later_unverified_release_a_hazard():
    for ev in ({"event": "station_id", "keyed": True}, {"event": "drive_calibration"}, {"event": "ptt_test"}):
        r = _r()
        r.on_event(ev, now=0)
        r.on_event({"event": "ptt_unverified"}, now=5)
        assert not r.view.rig_silent and "may still be keyed" in r.view.ptt_alarm, ev


def test_the_tx_indicator_goes_amber_one_grace_past_the_expected_end():
    from contact import KEY_BRACKET_S, TX_GRACE_S
    assert TX_GRACE_S == 1.0
    r = _r()
    r.on_event({"event": "tx", "n": 1, "rung": 3, "frames": ["DATA"], "airtime_s": 2.0}, now=0)
    end = 2.0 + KEY_BRACKET_S
    assert r.view.tx_state(now=end + TX_GRACE_S - 0.01) == "tx"
    assert r.view.tx_state(now=end + TX_GRACE_S + 0.01) == "unknown"


def test_the_bring_up_is_narrated_before_the_call():
    """Bench 2026-12-06: STARTING showed nothing for 20-70 s while the station calibrated and identified."""
    r = _r()
    r.on_event({"event": "start"}, now=0)
    r.on_event({"event": "ramp_lbt", "clear": True}, now=1)
    assert "ramp" in r.view.detail
    r.on_event({"event": "station_id", "position": "calibration", "keyed": True}, now=2)
    assert "CW" in r.view.detail
    r.on_event({"event": "drive_calibration"}, now=3)
    assert r.view.detail.startswith("drive calibrated")
    r.on_event({"event": "listen_before_call", "busy": True}, now=4)
    assert "busy" in r.view.detail


# --------------------------------------------------------------------------- inbox (the station's files)
def test_received_reads_the_stations_own_sidecars(tmp_path):
    """The station writes the inbox (H-file); the UI reads `radio.inbox.write_delivery`'s output as is."""
    ok = write_delivery(tmp_path, data=b"hello", delivered=True, peer_callsign="JA1XYZ",
                        session_id=7, extra={"log": "/x/s.jsonl"}, now=1_800_000_000)
    bad = write_delivery(tmp_path, data=b"ignored", delivered=False, reason="integrity_failed",
                         peer_callsign="JA1XYZ", session_id=8, extra={"log": "/x/s.jsonl"},
                         now=1_800_000_100)
    rows = inbox.list_received(tmp_path)
    assert [m.sidecar.name for m in rows] == [bad["sidecar"], ok["sidecar"]]     # newest first
    assert rows[1].delivered and rows[1].size == 5 and rows[1].preview() == "hello"
    assert not rows[0].delivered and rows[0].path is None and "integrity_failed" in rows[0].preview()
    assert [m.sidecar.name for m in inbox.list_received(tmp_path, include_undelivered=False)] == \
        [ok["sidecar"]]


def test_received_for_log_files_each_sidecar_once(tmp_path):
    write_delivery(tmp_path, data=b"a", delivered=True, peer_callsign="AA1AA", session_id=1,
                   extra={"log": "/x/mine.jsonl"})
    write_delivery(tmp_path, data=b"b", delivered=True, peer_callsign="BB2BB", session_id=2,
                   extra={"log": "/x/other.jsonl"})
    seen: set[str] = set()
    first = inbox.received_for_log(tmp_path, "/x/mine.jsonl", seen)
    assert [m.meta["peer_callsign"] for m in first] == ["AA1AA"]
    assert inbox.received_for_log(tmp_path, "/x/mine.jsonl", seen) == []


def test_a_sidecar_naming_a_path_is_read_as_a_name_only(tmp_path):
    """Received data is untrusted (§4.7.4): a sidecar's `payload` is joined as a bare name."""
    (tmp_path / "secret.bin").write_bytes(b"x")
    inner = tmp_path / "inbox"
    inner.mkdir()
    (inner / "a.json").write_text(json.dumps({"delivered": True, "payload": "../secret.bin", "bytes": 1}))
    assert inbox.list_received(inner) == []


def test_sent_is_written_before_and_completed_after(tmp_path):
    m = inbox.begin_sent(tmp_path, b"\x00\x01binary ok", session_id=5, peer="JA1XYZ",
                         source_name="x.bin", log_path="/x/s.jsonl")
    assert m.path.read_bytes() == b"\x00\x01binary ok"
    assert json.loads(m.sidecar.read_text())["outcome"] == "in progress"
    inbox.finish_sent(m, outcome="delivered", session_rec={"keydowns": 6, "goodput_bps": 40.0})
    back = inbox.list_messages(tmp_path)[0]
    assert back.meta["outcome"] == "delivered" and back.meta["keydowns"] == 6
    assert back.preview().startswith("(binary")


def test_history_summarises_a_station_log(tmp_path):
    log = tmp_path / "session_x.jsonl"
    recs = [{"event": "start", "role": "initiator", "started_at": "2026-10-03T06:00:00+0900"},
            {"event": "preflight", "role": "initiator", "freq_hz": 28580000},
            {"event": "peer", "role": "initiator", "peer_callsign": "JA1XYZ"},
            {"event": "tx", "role": "initiator", "rung": 3},
            {"event": "tx", "role": "initiator", "rung": 7},
            {"event": "session", "role": "initiator", "done": True, "delivery_complete": True,
             "keydowns": 6, "delivered_bytes": 0, "goodput_bps": 0.0},
            ]
    log.write_text("\n".join(json.dumps(r) for r in recs) + "\nnot json\n")
    rows = inbox.history(tmp_path)
    assert len(rows) == 1
    h = rows[0]
    assert (h.outcome, h.peer, h.rungs, h.dial_hz) == ("delivered", "JA1XYZ", [3, 7], 28580000)


# --------------------------------------------------------------------------- station_cmd
def _cfg(**kw):
    base = dict(callsign="JA1XYZ", antenna="dummy", rig_model="3073", rig_port="/dev/cu.x",
                rig_baud="115200", ptt_method="rig", set_mode="PKTUSB")
    base.update(kw)
    return config_store.StationConfig(**base)


def _flags(argv):
    return {a for a in argv[2:] if a.startswith("--")}


@pytest.mark.parametrize("cfg", [_cfg(), _cfg(ptt_method="serial-rts"), _cfg(ptt_method="vox"),
                                 _cfg(audio_device="3", civaddr="0x94", tx_peak="0.066",
                                      ptt_port="/dev/cu.y", ptt_method="rts")])
def test_daemon_argv_uses_only_operator_flags(cfg, tmp_path):
    """PRD F7: no receiver/protocol flag can leave the operator console, so every research
    default is the station's own."""
    argv = station_cmd.daemon_argv(cfg, log_path=tmp_path / "l.jsonl", inbox_dir=tmp_path / "in",
                                   drive_table=tmp_path / "d.json", answering=True)
    station = argv[argv.index("--"):]
    assert _flags(station) <= station_cmd.OPERATOR_FLAGS, _flags(station) - station_cmd.OPERATOR_FLAGS


def test_every_operator_flag_parses_on_the_station(tmp_path):
    """The station's own parser is the authority; a renamed flag fails here, not in the field."""
    import station_options_probe
    parser = station_options_probe.station_parser()
    known = {s for a in parser._actions for s in a.option_strings}
    missing = sorted(station_cmd.OPERATOR_FLAGS - known)
    assert not missing, f"the station has no {missing}"


@pytest.mark.parametrize("data,ok", [(b"plain text", True), ("ünïcode ✓".encode(), True),
                                     (b"\x00binary", True), (b"\xff\xfe", True), (b"", False)])
def test_payload_accepts_any_bytes_the_station_can_send(data, ok):
    if ok:
        assert station_cmd.check_payload(data) == data
    else:
        with pytest.raises(station_cmd.PayloadError):
            station_cmd.check_payload(data)


def test_payload_cap_is_the_stations_own():
    from radio.inbox import MESSAGE_FILE_MAX_BYTES
    assert station_cmd.MAX_PAYLOAD_BYTES == MESSAGE_FILE_MAX_BYTES
    station_cmd.check_payload(b"a" * MESSAGE_FILE_MAX_BYTES)
    with pytest.raises(station_cmd.PayloadError):
        station_cmd.check_payload(b"a" * (MESSAGE_FILE_MAX_BYTES + 1))


@pytest.mark.parametrize("call,ok", [("JA1XYZ", True), ("", True), ("N0CALL", False), ("JA 1", False),
                                     ("ABCDEF", False)])
def test_target_is_validated_by_the_stations_rule(call, ok):
    if ok:
        assert station_cmd.check_target(call) == call
    else:
        with pytest.raises(station_cmd.PayloadError):
            station_cmd.check_target(call)


def test_config_problems_block_before_any_argv():
    assert station_cmd.config_problems(_cfg()) == []
    assert any("antenna" in p for p in station_cmd.config_problems(_cfg(antenna="")))
    assert any("callsign" in p for p in station_cmd.config_problems(_cfg(callsign="")))


# --------------------------------------------------------------------------- bug report
def test_bug_report_is_the_stations_plus_the_uis_extras(tmp_path, monkeypatch):
    """§4.6: one allow-listed zip; the station's own report (`scripts/bug_report.py`) is its base."""
    import zipfile
    import bugreport
    monkeypatch.setenv("SOME_SECRET", "hunter2")
    monkeypatch.setenv("FRACTOR_CALLSIGN", "JA1XYZ")
    log = tmp_path / "session_x.jsonl"
    log.write_text('{"event": "start", "schema": 1}\n')
    (tmp_path / "session_x_slow_1.npy").write_bytes(b"\x93NUMPY")
    out = bugreport.make(log, tmp_path / "reports")
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        env = json.loads(z.read("station_env.json"))
        blob = b"".join(z.read(n) for n in names)
    assert {"about.json", "station_env.json", "logs/session_x.jsonl", "logs/session_x_slow_1.npy",
            "version.json", "ui_state.json", "doctor.txt"} <= names
    assert env.get("FRACTOR_CALLSIGN") == "JA1XYZ" and all(k.startswith("FRACTOR_") for k in env)
    assert b"hunter2" not in blob


def test_a_worked_contact_exports_as_a_session_report(tmp_path):
    """A8 (prd_tester_protocol_2026-12-06.md §2): the History tab's export of a contact that delivered or received is
    named a session report, so testers return the sessions that worked and none is read as a bug."""
    import bugreport
    log = tmp_path / "session_y.jsonl"
    log.write_text('{"event": "start", "schema": 1}\n')
    assert bugreport.make(log, tmp_path / "a", worked=True).name.startswith("fractor_session_worked_")
    assert bugreport.make(log, tmp_path / "b").name.startswith("fractor_report_")
    assert bugreport.worked_outcome("delivered") and bugreport.worked_outcome("received")
    assert not bugreport.worked_outcome("failed") and not bugreport.worked_outcome(None)


def test_drive_summary_reads_the_stored_table(tmp_path, monkeypatch):
    """The drive is calibrated once per band and stored (owner 2026-12-06); the Station tab reads the table."""
    import json as _json

    import operator_views as ov
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path))
    assert ov.drive_summary().startswith("Limp mode: not calibrated on any band")
    (tmp_path / "drive.json").write_text(_json.dumps({
        "10m": {"peak": None, "natural_ok": True, "top_peak": 0.03, "d_db": 17.0},
        "15m": {"peak": 0.066, "natural_ok": False, "top_peak": 0.066, "d_db": 0.0},
        "20m": {"peak": 0.15, "natural_ok": False}}))
    assert ov.drive_summary() == ("Calibrated 10m: natural, no fastest mode (its clean drive costs 17 dB) · "
                                  "15m: peak 0.066 · 20m: peak 0.150, fastest mode after a new calibration; "
                                  "other bands in limp mode (the safe level, no fastest modes)")

def test_history_counts_a_senders_acknowledged_bytes(tmp_path):
    """A sender's session record counts what it received back (0 on a one-way send); History shows what the
    peer acknowledged, the last tx record's stream_acked (bench 2026-12-06: "delivered, 0 bytes")."""
    log = tmp_path / "session_20261206_083337_initiator.jsonl"
    recs = [{"event": "start", "role": "initiator", "started_at": "2026-12-06 08:33:37"},
            {"event": "tx", "role": "initiator", "rung": 10, "stream_acked": 0, "stream_bytes": 48},
            {"event": "tx", "role": "initiator", "rung": 3, "stream_acked": 48, "stream_bytes": 48},
            {"event": "session", "role": "initiator", "done": True, "gave_up": False, "keydowns": 3,
             "delivered_bytes": 0, "goodput_bps": 0.0}]
    log.write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    (s,) = inbox.summarise_log(log)
    assert (s.outcome, s.delivered_bytes, s.goodput_bps, s.rungs) == ("delivered", 48, None, [3, 10])


def test_activity_lines_use_plain_words_and_warn_of_the_drive_once_per_band():
    """UI review U10 (2026-12-06): the wire's frame names in the activity list, and the drive warning once per band;
    since A13 (2026-12-11) the warning names limp mode, from the station's `limp_mode` record."""
    r = contact.ContactReducer(role="tnc")
    for k in range(3):
        r.next_target = "N1CALL"
        r.on_event({"event": "start", "role": "initiator"}, now=10 * k)
        r.on_event({"event": "drive", "source": "safe", "band": "10m"}, now=10 * k + 0.1)
        r.on_event({"event": "limp_mode", "source": "safe", "band": "10m"}, now=10 * k + 0.2)
    r.on_event({"event": "limp_mode", "source": "safe", "band": "6m"}, now=40)
    r.on_event({"event": "tx", "n": 1, "rung": 3, "frames": ["KEEPALIVE"], "airtime_s": 1.0}, now=41)
    r.on_event({"event": "rx", "n": 1, "heard": 3, "rung_used": 3, "snr4k_db": 4.0,
                "frames": ["DATA", "DATA", "ACK"]}, now=43)
    lines = [a["text"] for a in r.activity]
    assert sum(ln.startswith("Limp mode on 10m") for ln in lines) == 1
    assert sum(ln.startswith("Limp mode on 6m") for ln in lines) == 1
    assert "Transmitting a keep-alive · rung 3 · 1.0 s" in lines
    assert "Heard N1CALL: data, an acknowledgement · rung 3 · +4.0 dB" in lines
    assert not any(w in ln for ln in lines for w in ("KEEPALIVE", "CONNECT_ACK", ": DATA"))


def test_the_activity_list_narrates_a_real_contact_step_by_step():
    """Owner 2026-12-06: a step-by-step list of what the station is doing, the step under way kept current. The event
    sequence is the bench-b's call of 2026-12-06 15:01 (RF-bench): every gap was the other station transmitting."""
    r = contact.ContactReducer(role="tnc")
    r.on_event({"event": "start", "role": "responder"}, now=0)
    r.on_event({"event": "start", "role": "responder"}, now=1)          # the next listen window: no second line
    r.next_target = "N1CALL"
    r.on_event({"event": "start", "role": "initiator"}, now=10)
    r.on_event({"event": "listen_before_call", "waited_s": 0.0}, now=10.1)
    r.on_event({"event": "tx", "n": 1, "rung": 7, "info_bps": 56.5, "frames": ["CONNECT"], "airtime_s": 4.16}, now=10.5)
    assert r.current["text"] == "Transmitting CONNECT"
    r.on_event({"event": "turn_timing", "n": 1}, now=15.1)
    assert r.current["text"] == "Waiting for N1CALL's reply"
    r.on_event({"event": "rx", "n": 1, "heard": 1, "rung_used": 3, "snr4k_db": 11.0, "frames": ["CONNECT_ACK"]},
               now=17.7)
    r.on_event({"event": "peer", "peer_callsign": "N1CALL"}, now=17.7)
    r.on_event({"event": "tx", "n": 2, "rung": 12, "info_bps": 1000.0, "frames": ["DATA"], "airtime_s": 1.99,
                "stream_bytes": 15}, now=17.8)
    r.on_event({"event": "session", "done": True, "delivery_complete": True, "stream_crc": True}, now=28.9)
    lines = [a["text"] for a in r.activity]
    assert lines == ["Listening for calls", "Calling N1CALL", "Channel clear",
                     "Transmitting CONNECT · rung 7 (robust) · 56 bps · 4.2 s",
                     "Heard N1CALL: the answer · rung 3 · +11.0 dB", "Connected to N1CALL",
                     "Transmitting 15 B of data · rung 12 · 1,000 bps · 2.0 s", "Delivered to N1CALL ✓"], lines
    assert r.current is None


def test_history_skips_listens_nobody_called(tmp_path):
    """The always-on station's log holds idle listens between contacts; a Send ends one with a session record. They
    are not contacts (bench 2026-12-06: History showed a "failed" responder row before every Send)."""
    log = tmp_path / "session_20261206_150851_station.jsonl"
    recs = [{"event": "start", "role": "responder", "started_at": "2026-12-06T15:08:51"},
            {"event": "listen_ended", "role": "responder", "reason": "the host dialled"},
            {"event": "session", "role": "responder", "done": False, "delivered_bytes": 0},
            {"event": "start", "role": "initiator", "started_at": "2026-12-06T15:09:10"},
            {"event": "peer", "role": "initiator", "peer_callsign": "JA1CALL"},
            {"event": "tx", "role": "initiator", "rung": 10, "stream_acked": 11, "stream_bytes": 11},
            {"event": "session", "role": "initiator", "done": True, "gave_up": False, "delivered_bytes": 0},
            {"event": "start", "role": "responder", "started_at": "2026-12-06T15:09:40"}]
    log.write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    rows = inbox.summarise_log(log)
    assert [(r.role, r.peer, r.outcome, r.delivered_bytes) for r in rows] == [("initiator", "JA1CALL", "delivered", 11)]
    idle = tmp_path / "session_20261206_145155_station.jsonl"
    idle.write_text(json.dumps({"event": "start", "role": "responder"}) + "\n")
    assert inbox.summarise_log(idle) == []
