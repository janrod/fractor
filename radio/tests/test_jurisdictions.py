"""Region-parameterized band plans (O-jur option C; `docs/reference/jurisdiction_survey_2026-10-17.md`)."""
from __future__ import annotations

import pytest

from radio.band_plan import check_transmit
from radio.jurisdictions import JURISDICTIONS, MASK26_OVER_OBW99, width_in_convention

OBW = 2336.0          # the shipped waveform's 99% width (`STATION_OBW_HZ`)
SPAN = 3000.0         # the station's emission span above the dial


def ok(dial_mhz, code, cls):
    return check_transmit(dial_mhz * 1e6, OBW, emission_span_hz=SPAN, jurisdiction=code,
                          licence_class=cls)


def test_undeclared_keys_only_where_every_plan_allows():
    """Release checklist 7a, option A (owner 2026-10-24): no silent Japan default."""
    from radio.band_plan import COMMON, COMMON_CLASSES

    def everyone(mhz):
        return not check_transmit(mhz * 1e6, OBW, emission_span_hz=SPAN, jurisdiction="JA") and all(
            not check_transmit(mhz * 1e6, OBW, emission_span_hz=SPAN, jurisdiction=c, licence_class=k)
            for c, k in COMMON_CLASSES.items())

    for mhz in (7.040, 14.110, 10.125, 14.050, 28.100, 14.200, 7.150, 28.580, 50.300, 3.700):
        for undeclared in (None, "", COMMON, "common"):
            verdict = not check_transmit(mhz * 1e6, OBW, emission_span_hz=SPAN, jurisdiction=undeclared)
            assert verdict == everyone(mhz), (mhz, undeclared)
    # Japan allows data where the USA allows only phone; undeclared must not (the reason for 7a).
    assert check_transmit(14.250e6, OBW, emission_span_hz=SPAN)
    assert not check_transmit(14.250e6, OBW, emission_span_hz=SPAN, jurisdiction="JA")
    assert not check_transmit(14.110e6, OBW, emission_span_hz=SPAN)


@pytest.mark.parametrize("code,cls,mhz,allowed", [
    # USA: class privileges inside the RTTY/data segments (§97.301, §97.305)
    ("US", "extra", 14.010, True), ("US", "general", 14.010, False), ("US", "general", 14.110, True),
    ("US", "technician", 14.110, False), ("US", "technician", 28.100, True),
    ("US", "novice", 50.300, False), ("US", "technician", 50.300, True),
    ("US", "extra", 10.120, True), ("US", "extra", 14.180, False),       # 14.15-14.35 is phone
    ("US", "extra", 18.105, False),                                       # the emission runs past 18.110
    ("US", "general", 5.355, True), ("US", "technician", 5.355, False),  # the 60 m band, not the channels
    ("US", "extra", 5.3305, False), ("CA", "advanced", 5.355, True), ("DE", "a", 5.355, True),
    # Canada: no mode sub-bands; 30 m's 1 kHz refuses; Basic alone is 6 m and up
    ("CA", "advanced", 14.230, True), ("CA", "advanced", 10.120, False),
    ("CA", "basic", 14.230, False), ("CA", "basic", 50.300, True),
    # Australia: class bands
    ("AU", "foundation", 14.110, False), ("AU", "standard", 14.110, True),
    ("AU", "advanced", 10.120, True), ("AU", "foundation", 7.150, True),
    # Germany: 2.7 kHz occupied, 800 Hz on 30 m, class E's bands
    ("DE", "a", 14.110, True), ("DE", "a", 10.120, False), ("DE", "e", 14.110, False),
    ("DE", "e", 21.200, True), ("DE", "n", 28.300, True), ("DE", "n", 21.200, False),
])
def test_the_tables_follow_the_survey(code, cls, mhz, allowed):
    problems = ok(mhz, code, cls)
    assert (problems == []) is allowed, problems


def test_the_keep_out_ranges_apply_everywhere():
    # 14.074 (FT8) is inside the US Extra data segment and every Canadian 20 m frequency
    assert any("overlaps" in p for p in ok(14.073, "US", "extra"))
    assert any("overlaps" in p for p in ok(14.073, "CA", "advanced"))


def test_an_unknown_jurisdiction_or_class_refuses():
    assert ok(14.110, "GB", "full") and "not in this station's tables" in ok(14.110, "GB", "full")[0]
    assert ok(14.110, "US", None) and "licence class" in ok(14.110, "US", None)[0]
    assert ok(14.110, "US", "amateur") and "licence class" in ok(14.110, "US", "amateur")[0]


def test_widths_are_compared_in_each_regulators_convention():
    assert width_in_convention(OBW, "obw99") == OBW
    for conv in ("mask26", "ratio26", "necessary"):
        assert width_in_convention(OBW, conv) == pytest.approx(OBW * MASK26_OVER_OBW99)
    # the factor covers the measured mask / 99% ratio of the shipped geometry (2648 / 2342 Hz)
    assert MASK26_OVER_OBW99 >= 2648 / 2342
    # a waveform 2.5 kHz wide at 99% is fine in Germany (2.7 kHz occupied) but not in the USA's
    # 2.8 kHz once scaled to the conservative mask width
    assert check_transmit(14.110e6, 2500.0, emission_span_hz=SPAN, jurisdiction="DE", licence_class="a") == []
    assert check_transmit(14.110e6, 2500.0, emission_span_hz=SPAN, jurisdiction="US", licence_class="extra")


def test_every_segment_is_well_formed():
    for j in JURISDICTIONS.values():
        assert j.convention in ("obw99", "mask26", "ratio26", "necessary")
        for cls, segs in j.classes.items():
            assert segs, (j.code, cls)
            for s in segs:
                assert 1.8e6 <= s.lo_hz < s.hi_hz <= 54e6 and s.data_ok, (j.code, cls, s)


def test_the_station_checks_its_dial_against_the_declared_jurisdiction():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[2] / "scripts" / "stations" / "station_v0_03.py"
    spec = importlib.util.spec_from_file_location("station_v0_03_jur", path)
    st = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(st)
    # 10.125 MHz: legal for data in the USA, refused in Japan (2 kHz) and Germany (800 Hz)
    assert st._band_plan_problem(10.125e6, "US", "extra") is None
    assert st._band_plan_problem(10.125e6) is not None
    assert "800 Hz" in st._band_plan_problem(10.125e6, "DE", "a")
    assert "licence class" in st._band_plan_problem(14.110e6, "US", None)
    sid = st.StationId("JA1ABC")
    sid.jurisdiction, sid.licence_class = "US", "extra"
    assert sid.emission_problems(14.110e6) == []
    sid.licence_class = "technician"
    assert sid.emission_problems(14.110e6)


def test_the_declared_jurisdiction_reads_the_environment_and_changes_nothing(monkeypatch):
    """A safety check must not load `.env` behind its caller: it once re-imported a developer's
    callsign into a test that had gone without one (2026-10-24)."""
    import os

    from radio.band_plan import declared_jurisdiction

    for key in ("FRACTOR_JURISDICTION", "FRACTOR_CALLSIGN"):
        monkeypatch.delenv(key, raising=False)
    before = dict(os.environ)
    assert declared_jurisdiction() is None
    assert dict(os.environ) == before
    monkeypatch.setenv("FRACTOR_JURISDICTION", " us ")
    assert declared_jurisdiction() == "us"
    monkeypatch.setenv("FRACTOR_JURISDICTION", "")
    assert declared_jurisdiction() is None
