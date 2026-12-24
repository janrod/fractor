"""The deployable's defaults that the owner gated, pinned where they are declared.

The station builds its argparse parser inside ``main()``, so these are read from the source with
``ast`` rather than by parsing an argv. Each default here was a recorded owner decision
(`docs/DECISIONS.md`); flipping one back is a design change and must turn the suite red.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

STATION = Path(__file__).resolve().parents[2] / "scripts/stations/station_v0_03.py"


def _defaults() -> dict[str, object]:
    out = {}
    for node in ast.walk(ast.parse(STATION.read_text())):
        if (isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "add_argument"
                and node.args and isinstance(node.args[0], ast.Constant)):
            for kw in node.keywords:
                if kw.arg == "default" and isinstance(kw.value, ast.Constant):
                    out[node.args[0].value] = kw.value.value
    return out


@pytest.mark.parametrize("flag,expected,decision", [
    ("--allow-cross-fs", True, "N1, 2026-10-06: the default session includes the robust rungs"),
    ("--robust-establish", True, "N1, 2026-10-06: open on the robust mode when coherent CONNECT fails"),
    ("--ceiling-upshift", 5.0, "A4, 2026-10-06: upshift on clean delivery (VARA ACK2, PACTOR CS4/CS5)"),
    ("--detected-ack", True, "2026-09-30: the detected ACK ships default on"),
    ("--t2", True, "2026-09-13: T/2 receive default on"),
    ("--continuous-rx", True, "2026-10-06: continuous receive, an idle window reaches back one preamble"),
    ("--crawl-detector", True, "2026-10-06: the crawl burst detector on, scoped to idle windows"),
    ("--crawl-detector-scope", "all", "2026-10-10 (G12-r): every window finishes sessions 22-25% sooner at less total CPU from -12 dB@4k down"),
])
def test_owner_gated_station_default(flag, expected, decision):
    got = _defaults().get(flag)
    assert got == expected, f"{flag} defaults to {got!r}, but {decision} set it to {expected!r}"


def test_protosim_scenarios_advertise_robust_control_as_the_station_does():
    """N1, 2026-10-06: the station advertises robust control by default, so a protosim scenario that does not name the
    setting must too. Until 2026-11-12 it did not, and every fade cell modelled an opt-out station
    (`docs/reference/prd_deep_fade_control_2026-11-12.md` §3)."""
    from arq.protosim import Scenario
    assert Scenario.static("probe", 0.0).robust_control is _defaults()["--robust-establish"] is True


def test_the_receiver_ends_a_window_at_the_announced_end_by_default():
    """A3, 2026-10-06: `--scheduled-end` defers to the receiver, whose default is on (unconditional since 2026-11-25:
    the environment arm is deleted, `prd_station_ops_2026-11-25.md` §7)."""
    from arq import streaming_rx
    src = Path(streaming_rx.__file__).read_text()
    assert "self.scheduled_end = True if scheduled_end is None else bool(scheduled_end)" in src


def test_protosim_models_the_announced_end_reply_the_receiver_defaults_to():
    """The scheduled end (A3) makes a coherent window with a lost handoff an announced-end reply on the station; protosim's
    token windows model it (`WallClockStation.station_scheduled_end`). Off until 2026-11-12, when a responder sat 130 s
    silent at a 0 dB fade where the station answers (`docs/reference/prd_deep_fade_control_2026-11-12.md` §8)."""
    from arq.wallclock_sim import WallClockStation
    assert WallClockStation.station_scheduled_end is True


def test_the_receiver_runs_the_crawl_detector_on_every_window_by_default():
    """Continuous receive, 2026-10-06; every window since the 2026-10-10 owner gate (G12-r): the
    library default matches the station's, so every sim that builds a `StreamingReceiver`
    without naming the setting models the deployable."""
    import inspect

    from arq.streaming_rx import StreamingReceiver
    from scripts.stations.station_v0_03 import RxTurn
    assert inspect.signature(StreamingReceiver).parameters["crawl_detector"].default is True
    assert inspect.signature(RxTurn).parameters["crawl_detector"].default is True


def test_protosim_stations_are_calibrated_as_the_station_is_by_default():
    """A13 (owner 2026-12-11): drive calibration is on by default (`--calibrate-drive`), so a default station keys a
    calibrated drive and family: CONNECT bits 6 and 3, rungs 0 and 15 eligible where their rows allow. A protosim
    scenario that names neither must model that station. Until 2026-12-24 it modelled an uncalibrated drive with a
    calibrated family (rung 15 never flew), a mix no station ships; limp mode is ``calibrated_family=(False, ...)``."""
    from arq.protosim import Scenario
    s = Scenario.static("probe", 0.0)
    assert _defaults()["--calibrate-drive"] is True
    assert s.calibrated_drive == (True, True) and s.calibrated_family == (True, True)
