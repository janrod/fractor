"""Protosim models the station's calibration as shipped (A13, owner 2026-12-11).

A default station calibrates its drive (`--calibrate-drive` on), so it advertises CONNECT bits 6 and 3 and its
transmissions may fly rungs 0 and 15 where their measured rows allow. A station with no calibration on its band runs
in limp mode: bit 3 cleared, bit 6 never set, rungs 0 and 15 withheld. One static calm path at +30 dB@4k with a known
0.1 Hz Doppler (inside every coherent rung's gate) separates the three cases by the rungs the initiator keys.
"""

from __future__ import annotations

import pytest

from arq.protosim import Scenario, run_one


def _used(**kw) -> set[int]:
    """The rungs the initiator keyed (rung numbers are not ordered by speed: rung 15 is the top, rung 0 the next)."""
    r = run_one(Scenario.static("cal", 30.0, doppler=0.1, **kw), 1)
    assert r["bit_exact"], r
    return set(r["rungs_used"])


@pytest.mark.slow
def test_a_default_station_is_calibrated_and_flies_rung_15_on_a_calm_strong_path():
    assert 15 in _used()


@pytest.mark.slow
def test_a_limp_station_flies_neither_rung_0_nor_rung_15():
    used = _used(calibrated_family=(False, False))
    assert not {0, 15} & used, used


@pytest.mark.slow
def test_an_uncalibrated_drive_with_a_calibrated_family_stops_at_rung_0():
    """The pre-2026-12-24 protosim default: rung 15 needs bit 6, rung 0 only bit 3."""
    used = _used(calibrated_drive=(False, False))
    assert 0 in used and 15 not in used, used
