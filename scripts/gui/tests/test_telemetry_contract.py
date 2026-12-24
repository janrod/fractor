"""The station → operator-UI telemetry contract (`docs/reference/station_v0_03.md` "The session log").

The operator UI is a second consumer of the station's JSONL. These tests read the station's source (no
import, no run) and fail the moment a field the UI reads is renamed or dropped, or the keying order the
TX indicator relies on changes (`prd_alpha_operator_ui_and_installer.md` §4.2, S1–S3). Ported from
revision 1 (2026-10-03) onto schema v1; the `received: b'…'` parse is gone, the inbox reads the
station's own sidecars.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"
DOC = REPO / "docs" / "reference" / "station_v0_03.md"

#: event -> fields the UI reads (contact.py). Every one must be emitted and documented.
CONSUMED: dict[str, set[str]] = {
    "start": set(),
    "antenna": {"blocked", "reason", "dial_hz"},
    "preflight": {"freq_hz", "mode", "blocked", "problems"},
    "peer": {"peer_callsign"},
    "tx": {"n", "rung", "info_bps", "frames", "airtime_s"},
    "turn_timing": {"n"},
    "ptt": {"on", "airtime_s"},
    "rx": {"heard", "snr4k_db", "rung_used"},
    "drive_calibration": set(),
    "ptt_watchdog_trip": set(),
    "ptt_unverified": set(),
    "session": {"done", "keydowns", "retransmits", "delivered_bytes", "goodput_bps",
                "peer_snr_final"},
}
#: S3: the byte progress the `tx` record carries through `_progress_fields`.
PROGRESS = {"stream_acked", "stream_bytes", "rx_frontier"}


def _log_calls() -> dict[str, set[str]]:
    """{event: keyword names over every `log("event", ...)` call in the station, and every `blog(...)` (the
    bring-up's log, `bring_up`, since the long-lived station of 2026-11-25)}."""
    tree = ast.parse(STATION.read_text(encoding="utf-8"))
    out: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in ("log", "blog") and node.args
                and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            out.setdefault(node.args[0].value, set()).update(k.arg for k in node.keywords if k.arg)
    return out


def test_every_consumed_event_and_field_is_still_emitted():
    emitted = _log_calls()
    missing = {ev: sorted(f - emitted.get(ev, set())) for ev, f in CONSUMED.items()
               if ev not in emitted or f - emitted[ev]}
    assert not missing, f"the station no longer emits what the operator UI reads: {missing}"


def test_every_consumed_event_is_documented():
    doc = DOC.read_text(encoding="utf-8")
    for ev in CONSUMED:
        assert f"| `{ev}` |" in doc, ev


def test_progress_fields_ride_every_live_tx_record():
    src = STATION.read_text(encoding="utf-8")
    body = src.split("def _progress_fields", 1)[1].split("\ndef ", 1)[0]
    assert PROGRESS <= set(re.findall(r'"([a-z_]+)":', body))
    live = src.split("\ndef live(", 1)[1]
    tx = live.split('log("tx",', 1)[1].split("rig.expect_key", 1)[0]
    assert "**_progress_fields(sess)" in tx
    for f in PROGRESS:
        assert f in DOC.read_text(encoding="utf-8"), f


def test_tx_record_precedes_the_key_down_and_turn_timing_follows_it():
    """The TX indicator turns on at `tx` and off at `turn_timing` (contact.py). That holds only while
    the station logs `tx` BEFORE run_transaction() keys the rig and `turn_timing` AFTER it."""
    src = STATION.read_text(encoding="utf-8").splitlines()

    def first(pattern, start=0):
        for i in range(start, len(src)):
            if re.search(pattern, src[i]):
                return i
        raise AssertionError(f"{pattern!r} not found after line {start}")
    live = first(r"^def run_session\(")              # the key-down loop since 2026-11-25 (`bring_up` + `run_session`)
    tx = first(r'log\("tx",', live)
    key = first(r"_tx\(audio", tx)
    tt = first(r'log\("turn_timing"', key)
    assert tx < key < tt
    assert not any(re.search(r"\b(_tx|run_transaction)\(", ln) for ln in src[tx:key])


def test_a_key_down_outside_the_data_loop_is_bracketed_by_ptt_records():
    """The CW ID keyed on its own and each drive-ramp step (UI review A2, 2026-12-11): `ptt` on=True is logged before
    `run_transaction` keys, and on=False after it returns, at the `try`'s own indent: after a verified release, never
    inside the `finally` (an unverified release raises, and the alarm records hold the indicator amber)."""
    src = STATION.read_text(encoding="utf-8")
    for start, end in (("\ndef _key_closing_id(", "\ndef "), ("def _cal_transact(", "from radio.drive_calibration")):
        lines = src.split(start, 1)[1].split(end, 1)[0].splitlines()

        def at(needle):
            return next(i for i, ln in enumerate(lines) if needle in ln)
        on, key, off = at('"ptt", on=True'), at("run_transaction(audio"), at('"ptt", on=False')
        try_ = max(i for i in range(key) if lines[i].strip() == "try:")          # the try around the key-down
        fin = next(i for i in range(key, len(lines)) if lines[i].strip() == "finally:")
        assert on < try_ < key < fin < off, start

        def indent(i):
            return len(lines[i]) - len(lines[i].lstrip())
        assert indent(off) == indent(try_), f"{start}: the off record sits inside the try/finally"


def test_records_carry_the_schema_version_the_ui_expects():
    src = STATION.read_text(encoding="utf-8")
    assert re.search(r"^LOG_SCHEMA_VERSION = 1$", src, re.M), \
        "the schema moved: re-read the session-log table and update contact.py before bumping this"
    assert '"schema": LOG_SCHEMA_VERSION' in src
