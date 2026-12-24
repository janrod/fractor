"""The bench's local measurement receiver: `--receivers airspyhf` records locally, no KiwiSDR.

A1 (2026-09-27) keyed through `run_active_sounding.py` with the AirSpy HF+ as the only
listener. These pin the command it builds and that no roster receiver is contacted.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import scripts.run_active_sounding as ras  # noqa: E402


def test_airspyhf_alone_records_locally_and_touches_no_roster(tmp_path, monkeypatch):
    calls = []

    class P:
        def __init__(self, cmd, **kw):
            calls.append(cmd)

    monkeypatch.setattr(ras.subprocess, "Popen", P)
    monkeypatch.setattr(ras, "pick_receivers",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("roster used")))
    monkeypatch.setenv("FRACTOR_AIRSPYHF_ATT", "2")
    jobs = ras.start_receivers(["airspyhf"], 14_118_000.0, 10.0, tmp_path, 40)
    assert [j["label"] for j in jobs] == ["airspyhf"] and jobs[0]["fs"] == ras.AIRSPYHF_FS
    cmd = calls[0]
    assert cmd[0] == "airspyhf_rx"
    assert cmd[cmd.index("-f") + 1] == "14.118000"
    assert cmd[cmd.index("-n") + 1] == str(10 * ras.AIRSPYHF_FS)
    assert cmd[cmd.index("-g") + 1] == "off" and cmd[cmd.index("-t") + 1] == "2"
