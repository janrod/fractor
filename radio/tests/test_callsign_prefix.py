"""Whose band plan a callsign answers to: its ITU call-sign series (Appendix 42), for the administrations this
station has a band plan for, and unknown for any other."""
from __future__ import annotations

import pytest

from radio.callsign_prefix import ITU_SERIES, jurisdiction_of, location_prefix
from radio.jurisdictions import JURISDICTIONS


@pytest.mark.parametrize("call,code", [
    ("JA1XYZ", "JA"), ("JL1ABC", "JA"), ("JS3ABC", "JA"), ("7K1ABC", "JA"), ("8J1RL", "JA"),
    ("N1CALL", "US"), ("W1AW", "US"), ("N0AX", "US"), ("AA1A", "US"), ("AL7X", "US"), ("KH6ABC", "US"),
    ("VE3ABC", "CA"), ("VA3X", "CA"), ("VO1A", "CA"), ("VY2Z", "CA"), ("CY0A", "CA"), ("XK1A", "CA"),
    ("VK2ABC", "AU"), ("AX9A", "AU"), ("VZ1A", "AU"),
    ("DL1ABC", "DE"), ("DA0A", "DE"), ("DR1A", "DE"), ("Y21AB", "DE"),
    ("HL1ABC", None), ("G4ABC", None), ("AM1A", None), ("JT1A", None), ("DS1A", None), ("VR2A", None),
])
def test_the_series_names_the_administration(call, code):
    assert jurisdiction_of(call) == code


@pytest.mark.parametrize("call,where,code", [
    ("VE3/W1ABC", "VE3", "CA"), ("W1ABC/VE3", "VE3", "CA"), ("JA/N1CALL", "JA", "JA"),
    ("W1ABC/P", "W1ABC", "US"), ("W1ABC/7", "W1ABC", "US"), ("JA1XYZ/QRP", "JA1XYZ", "JA"),
    ("W1ABC/MM", None, None), ("JA1XYZ/AM", None, None),
])
def test_a_portable_designator_decides_the_location(call, where, code):
    assert location_prefix(call) == where and jurisdiction_of(call) == code


def test_every_listed_administration_has_a_band_plan():
    assert set(ITU_SERIES) == set(JURISDICTIONS) | {"JA"}
