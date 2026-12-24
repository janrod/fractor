"""The frequency selector's dial ranges (owner 2026-12-06): `usable_dial_ranges` offers only dials the keying check
passes, in every jurisdiction and licence class, and leaves out the ones it refuses."""
from __future__ import annotations

import pytest

from radio.antenna import band_of
from radio.band_plan import (DIAL_STEP_HZ, KEEP_OUT, STATION_EMISSION_SPAN_HZ, STATION_OBW_HZ, check_transmit,
                             suggest_dial, usable_dial_ranges)
from radio.jurisdictions import JURISDICTIONS

PLANS = [(None, None), ("JA", None)] + [(code, cls) for code, j in JURISDICTIONS.items() for cls in j.classes]


def _ok(hz, code, cls):
    return not check_transmit(hz, STATION_OBW_HZ, emission_span_hz=STATION_EMISSION_SPAN_HZ,
                              jurisdiction=code, licence_class=cls)


@pytest.mark.parametrize("code,cls", PLANS)
def test_every_offered_dial_passes_the_keying_check_and_the_grid_neighbours_outside_do_not(code, cls):
    """Falsifier F2: every grid dial inside an offered range passes `check_transmit` for this plan; the grid dial just
    past each end is either refused or belongs to the next offered range (a band change splits ranges)."""
    ranges = usable_dial_ranges(code, cls)
    assert ranges, f"{code}/{cls}: no usable dial at all"
    offered = set()
    for r in ranges:
        assert r.lo_hz <= r.hi_hz and band_of(r.lo_hz) == band_of(r.hi_hz) == r.band
        for hz in range(r.lo_hz, r.hi_hz + 1, DIAL_STEP_HZ):
            assert _ok(hz, code, cls), (code, cls, hz)
            offered.add(hz)
    for r in ranges:
        for hz in (r.lo_hz - DIAL_STEP_HZ, r.hi_hz + DIAL_STEP_HZ):
            assert hz in offered or not _ok(hz, code, cls) or band_of(hz) is None, (code, cls, hz)


def test_no_offered_dial_reaches_into_a_keep_out_range_or_a_cw_segment():
    for r in usable_dial_ranges("JA", None):
        for lo, hi, why, _ in KEEP_OUT:
            assert not (r.lo_hz < hi and r.hi_hz + STATION_EMISSION_SPAN_HZ > lo), (r, why)
    assert not any(r.lo_hz < 28_070_000 and r.band == "10m" for r in usable_dial_ranges("JA", None))


def test_the_country_decides_the_bands():
    """A US Technician has data on 10 m and 6 m only; Japan offers 160 m; the 20 m phone band is data in Japan and not
    in the USA (14.150-14.350)."""
    assert {r.band for r in usable_dial_ranges("US", "technician")} == {"10m", "6m"}
    assert "160m" in {r.band for r in usable_dial_ranges("JA", None)}
    assert any(r.lo_hz <= 14_200_000 + 10_000 <= r.hi_hz for r in usable_dial_ranges("JA", None))
    assert not any(r.lo_hz <= 14_210_000 <= r.hi_hz for r in usable_dial_ranges("US", "extra"))


def test_suggest_dial_sits_inside_the_band_or_is_none():
    rs = usable_dial_ranges("JA", None)
    hz = suggest_dial(rs, "10m")
    assert hz is not None and _ok(hz, "JA", None) and band_of(hz) == "10m"
    assert suggest_dial(usable_dial_ranges("US", "technician"), "20m") is None
