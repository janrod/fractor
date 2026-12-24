"""Numerical tests for scripts/kiwi_directory.py.

Each assertion is tied to a closed form or to a published defining value, not to
"does it run" (CLAUDE.md test conventions). The geodesy is checked against exact
spherical results (quarter meridian, equatorial quadrant, antipode) and against
the Maidenhead system's own definition; the parser is checked against a verbatim
record from the live directory, whose ``gps=`` and ``grid=`` fields are an
independent cross-check of each other.

A plausible-but-wrong distance is the dangerous failure here: it would put a
receiver in the wrong bin, and the bins *are* the experiment (PRD §5).

Run (from repo root):
    .venv/bin/python -m pytest scripts/tests/test_kiwi_directory.py -o addopts=
"""
import math
import os
import sys

# Ensure the repo root is on the path so the scripts package is importable.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from scripts.kiwi_directory import (
    EARTH_RADIUS_KM,
    candidates,
    covers,
    great_circle_km,
    grid_to_latlon,
    gps_locked,
    hf_noise_db,
    parse,
)

# One entry copied verbatim from http://kiwisdr.com/public/ (2026-09-17). Two
# receivers: the first offline and positionless, the second live. Keeping it
# verbatim is the point — the parser's contract is with the real page.
LIVE_PAGE = """
<div class='cl-entry seq_286 snr_all_44 snr_hf_42'>
 <a href='http://pb8w.proxy.kiwisdr.com' target='_blank'> <img class='cl-avatar' src='/kiwi/kiwi-avatar.png'> </a>
 <div class='cl-info'>
  <!-- status=active -->
  <!-- offline=no -->
  <!-- sdr_hw=KiwiSDR 2 v1.902 &#8291; GPS &#8291; Limits -->
  <!-- bands=0-30000000 -->
  <!-- users=1 -->
  <!-- users_max=8 -->
  <!-- gps=(52.98, 6.49) -->
  <!-- grid=JO32fx -->
  <!-- gps_good=8 -->
  <!-- loc=Assen | Netherlands -->
  <!-- snr=44,42 -->
  <!-- adc_ov=5 -->
  <div class='cl-name'>PB8W | ASSEN | NETHERLANDS</div>
  <a href='http://pb8w.proxy.kiwisdr.com' target='_blank'>http://pb8w.proxy.kiwisdr.com</a> <br>
 </div>
</div>
<div class='cl-entry seq_999 snr_all_0 snr_hf_0'>
 <a href='http://example.invalid:8073' target='_blank'> <img class='cl-avatar' src='/kiwi/kiwi-avatar.png'> </a>
 <div class='cl-info'>
  <!-- offline=yes -->
  <!-- bands=0-30000000 -->
  <!-- gps_good=0 -->
  <div class='cl-name'>OFFLINE</div>
 </div>
</div>
"""

TOKYO = grid_to_latlon("PM95tq")


# --- geodesy against closed forms -------------------------------------------

def test_quarter_meridian_is_a_quarter_of_the_great_circle():
    """Equator to pole is exactly pi/2 radians of arc."""
    assert great_circle_km((0.0, 0.0), (90.0, 0.0)) == pytest.approx(
        EARTH_RADIUS_KM * math.pi / 2, rel=1e-12
    )


def test_equatorial_quadrant_matches_the_meridian_quadrant():
    """A quarter turn along the equator is the same arc as a quarter meridian."""
    assert great_circle_km((0.0, 0.0), (0.0, 90.0)) == pytest.approx(
        EARTH_RADIUS_KM * math.pi / 2, rel=1e-12
    )


def test_antipode_is_half_the_circumference():
    """Conditioning at the far end, where the Argentina leg (17 753 km) sits.

    The law-of-cosines form lands ~10 cm short here because acos loses
    precision as its argument approaches -1; the atan2 form is exact.
    """
    assert great_circle_km((35.0, 139.0), (-35.0, -41.0)) == pytest.approx(
        EARTH_RADIUS_KM * math.pi, rel=1e-12
    )


def test_identical_points_are_zero_not_nan():
    """Conditioning at the near end: a null path must be 0.0, never NaN.

    The 22 km control leg (PRD §5) lives near this limit, and a NaN there would
    silently drop the one receiver that validates the whole pipeline.
    """
    d = great_circle_km((35.69, 139.62), (35.69, 139.62))
    assert not math.isnan(d)
    assert d == pytest.approx(0.0, abs=1e-6)


def test_haversine_agreement_on_a_campaign_leg():
    """Cross-check the atan2 form against haversine on Tokyo->Fairbanks.

    Haversine is well-conditioned at mid range, where this leg sits, so the two
    forms differ only in floating point there; agreement to a millimetre says
    the implementation is the intended formula and not merely self-consistent.
    """
    a, b = TOKYO, (64.9, -147.6)
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    haversine = 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))
    assert great_circle_km(a, b) == pytest.approx(haversine, abs=1e-3)


# --- Maidenhead against its own definition ----------------------------------

def test_field_square_subsquare_sizes_are_the_defined_ones():
    """A field is 20 deg x 10 deg, a square 2 deg x 1 deg, a subsquare 5' x 2.5'."""
    aa, ab = grid_to_latlon("AA00aa"), grid_to_latlon("BA00aa")
    assert ab[1] - aa[1] == pytest.approx(20.0, abs=1e-9)   # one field east
    assert grid_to_latlon("AB00aa")[0] - aa[0] == pytest.approx(10.0, abs=1e-9)
    assert grid_to_latlon("AA10aa")[1] - aa[1] == pytest.approx(2.0, abs=1e-9)
    assert grid_to_latlon("AA01aa")[0] - aa[0] == pytest.approx(1.0, abs=1e-9)
    assert grid_to_latlon("AA00ba")[1] - aa[1] == pytest.approx(5.0 / 60.0, abs=1e-9)
    assert grid_to_latlon("AA00ab")[0] - aa[0] == pytest.approx(2.5 / 60.0, abs=1e-9)


def test_locator_origin_is_the_south_pole_antimeridian_corner():
    """AA00aa's centre sits half a subsquare in from (-90, -180)."""
    lat, lon = grid_to_latlon("AA00aa")
    assert lat == pytest.approx(-90.0 + 1.25 / 60.0, abs=1e-9)
    assert lon == pytest.approx(-180.0 + 2.5 / 60.0, abs=1e-9)


def test_four_character_locator_centres_in_its_square():
    """Without a subsquare the centre offset is half of 1 deg x 2 deg."""
    lat4, lon4 = grid_to_latlon("PM95")
    assert (lat4, lon4) == pytest.approx((35.5, 139.0), abs=1e-9)


def test_station_locator_lands_in_tokyo():
    """PM95tq is JA1CALL's locator (PRD header); it must resolve to the Kanto coast."""
    lat, lon = TOKYO
    assert lat == pytest.approx(35.69, abs=0.05)
    assert lon == pytest.approx(139.62, abs=0.09)


def test_grid_and_reported_position_agree_for_a_real_receiver():
    """The directory reports gps= and grid= independently; they must agree.

    PB8W reports (52.98, 6.49) and JO32fx. A subsquare is 2.5' x 5', so the
    locator's centre must sit within half a subsquare of the reported fix in
    latitude, and within a subsquare in longitude.
    """
    lat, lon = grid_to_latlon("JO32fx")
    assert lat == pytest.approx(52.98, abs=2.5 / 60.0)
    assert lon == pytest.approx(6.49, abs=5.0 / 60.0)


def test_malformed_locator_raises():
    for bad in ("", "PM", "95tq", "PMtqtq"):
        with pytest.raises(ValueError):
            grid_to_latlon(bad)


# --- the parser's contract with the real page -------------------------------

def test_parses_every_entry_including_the_offline_one():
    assert len(parse(LIVE_PAGE)) == 2


def test_extracts_the_selection_fields_verbatim():
    rx = parse(LIVE_PAGE)[0]
    assert rx["grid"] == "JO32fx"
    assert rx["gps_good"] == "8"
    assert rx["snr"] == "44,42"
    assert rx["users"] == "1" and rx["users_max"] == "8"
    assert rx["url"] == "http://pb8w.proxy.kiwisdr.com"
    assert (rx["lat"], rx["lon"]) == (52.98, 6.49)


def test_band_coverage_is_inclusive_of_the_stated_range():
    rx = parse(LIVE_PAGE)[0]
    assert covers(rx, 14.1e6) and covers(rx, 0.0) and covers(rx, 30e6)
    assert not covers(rx, 30e6 + 1)
    assert not covers({"bands": ""}, 14.1e6)      # unreported range is not coverage


def test_gps_lock_and_noise_survive_missing_or_junk_fields():
    assert gps_locked({"gps_good": "8"}) and not gps_locked({"gps_good": "0"})
    assert not gps_locked({}) and not gps_locked({"gps_good": "?"})
    assert hf_noise_db({"snr": "44,42"}) == 42
    assert hf_noise_db({}) == 0 and hf_noise_db({"snr": "junk"}) == 0


def test_candidates_drops_offline_and_stamps_distance():
    got = candidates(parse(LIVE_PAGE), TOKYO, 14.1e6)
    assert [r["url"] for r in got] == ["http://pb8w.proxy.kiwisdr.com"]
    # Tokyo -> Assen is the PRD's 9168 km leg; a wrong formula lands in another bin.
    assert got[0]["km"] == pytest.approx(9168.0, abs=25.0)


def test_gps_only_filter_is_the_selection_criterion():
    """PRD §4: without a disciplined clock, Doppler and oscillator drift are one
    unknown, so a non-GPS receiver cannot serve the measurement that matters."""
    page = LIVE_PAGE.replace("<!-- gps_good=8 -->", "<!-- gps_good=0 -->")
    assert candidates(parse(page), TOKYO, 14.1e6) != []
    assert candidates(parse(page), TOKYO, 14.1e6, gps_only=True) == []
