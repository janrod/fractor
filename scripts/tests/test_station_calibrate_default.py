"""Drive calibration ships DEFAULT ON in the deployable (owner A1, 2026-10-21; landed 2026-10-22).

Every P-drive leg flew first (`docs/bench_results/ftx1f_10w_ramp_2026-10-22.md`, `RF-bench`): the IC-7300 uncapped
at 9 and 35 W, the FTX-1F capped at 0.22 at 5 and 10 W, and 0.22 measured 2640 Hz at -26 dB at 10 W. Pinned
against the station's own parser: on unless disabled, `--no-calibrate-drive` the way off.
"""
from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path

import pytest

STATION = Path(__file__).resolve().parents[1] / "stations" / "station_v0_03.py"


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("station_v0_03_cal_default", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parser(st, monkeypatch) -> argparse.ArgumentParser:
    seen = {}

    def capture(self, argv=None, namespace=None):
        seen["ap"] = self
        raise SystemExit(0)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", capture)
    with pytest.raises(SystemExit):
        st.main([])
    monkeypatch.undo()
    return seen["ap"]


def test_calibration_is_on_by_default_and_can_be_turned_off(st, monkeypatch):
    ap = _parser(st, monkeypatch)
    assert ap.parse_args([]).calibrate_drive is True
    assert ap.parse_args(["--no-calibrate-drive"]).calibrate_drive is False


def test_a_hand_built_namespace_does_not_calibrate():
    """The deliberate exception to "the fallback matches the parser default"
    (`test_station_detected_ack_default.py`): calibration keys a ramp and reads the rig's ALC over CAT,
    which the test and simulation rigs cannot do, so a Namespace built by hand stays uncalibrated.
    Only the station's parser turns it on, or the API's on-demand `calibrate` (`force_ramp`, owner 2026-12-06)."""
    src = STATION.read_text()
    assert 'force_ramp or getattr(args, "calibrate_drive", False)) and not getattr(args, "tx_peak", None)' in src
