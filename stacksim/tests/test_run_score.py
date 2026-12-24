"""The runner's transfer-time score (`scripts/stacksim/run.py` `delivery_s`): from the initiator's first key-down to
the end of its last DATA key-down, so a responder's linger and the closing CW IDs do not count against goodput."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "stacksim"))
import run  # noqa: E402


def _write(out: Path, rows: list[dict]) -> None:
    (out / "A.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_delivery_runs_from_the_first_key_down_to_the_end_of_the_last_data_burst(tmp_path):
    _write(tmp_path, [
        {"t": 0.5, "event": "tx", "frames": ["CONNECT"], "airtime_s": 1.99},
        {"t": 23.6, "event": "tx", "frames": ["DATA", "DATA"], "airtime_s": 13.6},
        {"t": 30.0, "event": "rx", "frames": ["KEEPALIVE"]},
        {"t": 115.3, "event": "tx", "frames": ["DATA"], "airtime_s": 14.66},
        {"t": 136.2, "event": "tx", "frames": ["DISCONNECT"], "airtime_s": 4.16},
    ])
    assert run.delivery_s(tmp_path) == 115.3 - 0.5 + 14.66


def test_no_data_burst_or_no_log_is_no_delivery_time(tmp_path):
    assert run.delivery_s(tmp_path) is None
    _write(tmp_path, [{"t": 0.5, "event": "tx", "frames": ["CONNECT"], "airtime_s": 1.99}])
    assert run.delivery_s(tmp_path) is None


def test_scored_on_a_recorded_run_the_linger_no_longer_counts():
    """The 2026-11-14 0 dB `moderate` 5 kB cell, if its record is present: 133.5 bps over the span, ~309 to delivery."""
    out = Path(__file__).resolve().parents[2] / "results" / "stacksim" / "rr_2026-11-14" / "R_s0m_s1"
    if not (out / "A.jsonl").exists():
        import pytest
        pytest.skip("the recorded run is not in this checkout")
    d = run.delivery_s(out)
    assert 125.0 < d < 135.0


class _Proc:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


def test_the_initiator_waits_for_the_responder_to_join_the_medium(tmp_path):
    """2026-12-07: a responder on the CM5 joined the medium 14 s after the initiator's first CONNECT had keyed."""
    log = tmp_path / "medium.jsonl"
    log.write_text(json.dumps({"event": "serve", "t": 0.0}) + "\n" + json.dumps({"event": "connect", "station": "A"}) + "\n")
    assert run._await_connect(log, "B", _Proc(), timeout_s=0.3, poll_s=0.05) is False
    with log.open("a") as f:
        f.write(json.dumps({"event": "connect", "t": 31.68, "station": "B"}) + "\n")
    assert run._await_connect(log, "B", _Proc(), timeout_s=0.3, poll_s=0.05) is True


def test_a_responder_that_exits_or_never_logs_does_not_hold_the_run(tmp_path):
    assert run._await_connect(tmp_path / "medium.jsonl", "B", _Proc(code=2), timeout_s=5.0) is False
    assert run._await_connect(tmp_path / "absent.jsonl", "B", _Proc(), timeout_s=0.2, poll_s=0.05) is False
