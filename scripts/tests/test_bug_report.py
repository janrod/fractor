"""The bug-report bundle (BACKLOG O-bug): what it collects, and what it must never collect."""
from __future__ import annotations

import json
import zipfile

from scripts import bug_report


def test_the_bundle_holds_versions_station_settings_and_the_named_log(tmp_path):
    (tmp_path / ".env").write_text("FRACTOR_CALLSIGN=N0TEST\nFRACTOR_RIG_MODEL=3073\nOTHER_SECRET=x\n")
    log = tmp_path / "field_N0TEST_s1.jsonl"
    log.write_text('{"t": 0.0, "event": "start", "schema": 1}\n')
    path = bug_report.build(tmp_path / "out", [log], root=tmp_path,
                            environ={"FRACTOR_AUDIO_DEVICE": "USB Audio CODEC", "HOME": "/x",
                                     "AWS_SECRET_ACCESS_KEY": "nope"})
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        assert names == {"about.json", "station_env.json", "logs/field_N0TEST_s1.jsonl"}
        about = json.loads(z.read("about.json"))
        env = json.loads(z.read("station_env.json"))
    assert about["python"] and about["numpy"]
    assert env == {"FRACTOR_CALLSIGN": "N0TEST", "FRACTOR_RIG_MODEL": "3073",
                   "FRACTOR_AUDIO_DEVICE": "USB Audio CODEC"}


def test_only_fractor_settings_are_read_from_the_environment(tmp_path):
    env = bug_report.station_env(tmp_path, {"FRACTOR_CALLSIGN": "N0TEST", "PATH": "/bin",
                                            "GITHUB_TOKEN": "nope"})
    assert env == {"FRACTOR_CALLSIGN": "N0TEST"}


def test_newest_logs_picks_the_station_logs_by_time(tmp_path):
    import os
    (tmp_path / "results").mkdir()
    for i, name in enumerate(("field_A_s1.jsonl", "field_A_s2.jsonl", "other.jsonl")):
        p = tmp_path / "results" / name
        p.write_text("{}\n")
        os.utime(p, (1000 + i, 1000 + i))
    got = bug_report.newest_logs(tmp_path, n=1)
    assert [p.name for p in got] == ["field_A_s2.jsonl"]


def test_a_worked_session_is_named_as_one(tmp_path):
    """A8 (prd_tester_protocol_2026-12-06.md §2): a tester returns sessions that delivered too, and the zip's name says
    so, so a worked session is never filed as a bug; the contents are the same allow-list."""
    log = tmp_path / "field_N0TEST_s1.jsonl"
    log.write_text('{"t": 0.0, "event": "start", "schema": 1}\n')
    worked = bug_report.build(tmp_path / "out", [log], root=tmp_path, environ={}, worked=True)
    bug = bug_report.build(tmp_path / "out2", [log], root=tmp_path, environ={})
    assert worked.name.startswith("fractor_session_worked_") and bug.name.startswith("fractor_report_")
    with zipfile.ZipFile(worked) as z:
        assert set(z.namelist()) == {"about.json", "station_env.json", "logs/field_N0TEST_s1.jsonl"}
