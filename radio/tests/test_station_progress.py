"""The `tx` record's byte progress (O10 S3, `docs/reference/prd_alpha_operator_ui_and_installer.md` §4.2).

Run end to end on the station's own dry run (the whole stack on a mock loopback): the initiator's
acknowledged frontier must climb to its stream length, never pass it, and never fall; the responder's
received frontier must end at the same length. Those are the closed-form limits a progress bar
relies on.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"


def _station():
    sys.path.insert(0, str(REPO))
    spec = importlib.util.spec_from_file_location("station_v0_03_progress", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_progress_is_monotone_and_ends_at_the_stream_length(tmp_path, monkeypatch, capsys):
    st = _station()
    log = tmp_path / "s.jsonl"
    msg = "progress " * 40
    rc = st.main(["--dry-run", "--dry-run-snr", "25", "--vox", "--session-id", "9", "--callsign",
                  "DR1RUN", "--log", str(log), "--message", msg])
    assert rc in (0, None) and "WIRING OK" in capsys.readouterr().out
    tx = [json.loads(line) for line in log.read_text().splitlines()]
    tx = [r for r in tx if r["event"] == "tx"]
    assert tx and all({"stream_acked", "stream_bytes", "rx_frontier"} <= r.keys() for r in tx)
    total = max(r["stream_bytes"] for r in tx)
    assert total > 0
    acked = [r["stream_acked"] for r in tx if r["stream_bytes"] == total]
    assert all(0 <= a <= total for a in acked)
    assert acked == sorted(acked), "the acknowledged frontier fell"
    assert acked[-1] == total
    assert max(r["rx_frontier"] for r in tx) == total


def test_progress_fields_never_raise_on_a_session_without_them():
    assert _station()._progress_fields(object()) == {}
