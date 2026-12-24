"""A one-shot station (`live()`, the operator UI's) whose PTT watchdog tripped and latched mid-session exits with
`EXIT_WATCHDOG` and a STOPPING line, as `serve()` does, not a TxArmError traceback (bench 2026-12-06, 6a M4 F4)."""
from __future__ import annotations

import importlib.util
import types
from pathlib import Path

import pytest

from radio.hardware import TxArmError

STATION = Path(__file__).resolve().parents[1] / "stations" / "station_v0_03.py"


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("station_v0_03_wdexit", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_latched_watchdog_ends_a_one_shot_station_with_exit_4(st, monkeypatch, capsys):
    monkeypatch.setattr(st, "_station_id", lambda args: object())
    monkeypatch.setattr(st, "build", lambda args: (object(), object()))
    monkeypatch.setattr(st, "_session_log", lambda args: (None, lambda *a, **k: None))
    monkeypatch.setattr(st, "bring_up", lambda *a, **k: types.SimpleNamespace())

    def run_session(*a, **k):
        raise TxArmError("PTT watchdog tripped (a key-down exceeded its 8.0 s bound); refusing to key.")
    monkeypatch.setattr(st, "run_session", run_session)
    with pytest.raises(SystemExit) as e:
        st.live(types.SimpleNamespace())
    assert e.value.code == st.EXIT_WATCHDOG
    assert "STOPPING" in capsys.readouterr().err
