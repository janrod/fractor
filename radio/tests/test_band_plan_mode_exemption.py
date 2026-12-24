"""The mode exemption in `check_transmit` — owner gate, 2026-09-23.

`KEEP_OUT` reserves narrow shared frequencies because Fractor's emission is
2648 Hz wide and would wipe out a 50 Hz calling frequency. The table models
**position and width only**, so it could not distinguish two very different
things on 14.074: the ladder landing there (which is the 2026-09-21 defect
`tune_and_verify` exists to prevent) and a conforming FT8 signal, which is what
that sub-band is for and which this station sends deliberately to measure its own
footprint (`scripts/ft8_probe.py`).

The exemption is therefore the dangerous kind of change — it makes a safety
interlock permit something it used to refuse — so the tests below are written as
the falsifier list the gate was granted against, and the first of them is the one
that matters:

**A wide emission may never declare its way in.** The first draft of this change
required only that the emission "fit inside the reserved range", and that was a
bypass: the FT8 guard band is 8 kHz wide, so Fractor's 2648 Hz waveform fits
inside it and was PERMITTED. `MODE_MAX_HZ` is the fix, and
`test_a_wide_emission_cannot_declare_its_way_into_a_watering_hole` is the
regression that keeps it.
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from radio.band_plan import KEEP_OUT, MODE_MAX_HZ, check_transmit

#: The ladder's real emission, as `run_active_sounding` declares it.
FRACTOR_OBW_HZ = 2336.0
FRACTOR_SPAN_HZ = 2648.0
#: An FT8 signal: 8 tones 6.25 Hz apart, plus GFSK skirts.
FT8_HZ = 50.0


# ------------------------------------------------------- the exemption is not a bypass

@pytest.mark.parametrize("dial,why", [
    (14_074_000, "20 m FT8"),
    (7_074_000, "40 m FT8"),
    (21_074_000, "15 m FT8"),
    (28_074_000, "10 m FT8"),
])
def test_a_wide_emission_cannot_declare_its_way_into_a_watering_hole(dial, why):
    """THE regression. A 2648 Hz emission declaring "FT8" must still be refused.

    It fits geometrically inside the 6-8 kHz guard band, so the "must fit inside
    the range" condition alone permitted it. Fitting the guard band is not being
    the mode.
    """
    problems = check_transmit(dial, FRACTOR_OBW_HZ, FRACTOR_SPAN_HZ,
                              emission_mode="FT8")
    assert problems, f"{why}: a 2648 Hz emission was permitted by declaring FT8"
    assert any("wide" in p for p in problems), problems


def test_the_declaration_is_case_insensitive_but_not_fuzzy():
    assert check_transmit(14_074_000, FT8_HZ, FT8_HZ, emission_mode="ft8") == []
    assert check_transmit(14_074_000, FT8_HZ, FT8_HZ, emission_mode=" FT8 ") == []
    # A different mode's name does not open someone else's sub-band.
    assert check_transmit(14_074_000, FT8_HZ, FT8_HZ, emission_mode="FT4")
    assert check_transmit(14_074_000, FT8_HZ, FT8_HZ, emission_mode="FT")


def test_every_reserved_mode_has_a_width_bound():
    """A reserved range whose mode has no bound must refuse, not wave through.

    Otherwise adding a `reserved_for` to the table would silently create an
    unchecked exemption — the failure mode this whole file is about.
    """
    reserved = {m for _, _, _, m in KEEP_OUT if m is not None}
    assert reserved <= set(MODE_MAX_HZ), reserved - set(MODE_MAX_HZ)
    for mode, hz in MODE_MAX_HZ.items():
        assert 0 < hz < FRACTOR_SPAN_HZ, (mode, hz)


# --------------------------------------------------- nothing that worked before broke

def test_the_undeclared_cases_are_exactly_as_they_were():
    """With no mode declared, every prior verdict stands unchanged."""
    assert check_transmit(14_118_000, 2798.0, jurisdiction="JA") == []          # our actual dial
    assert check_transmit(29_100_000, 2798.0, jurisdiction="JA") == []          # 全電波型式
    assert check_transmit(14_050_000, 2798.0, jurisdiction="JA")                # CW only
    assert check_transmit(14_300_000, 2798.0, jurisdiction="JA")                # emergency net
    assert check_transmit(7_100_000, 2798.0, jurisdiction="JA")                 # IARU R3 emergency
    assert check_transmit(14_074_000, 2798.0, jurisdiction="JA")                # FT8 watering hole
    assert check_transmit(10_125_000, 2798.0, jurisdiction="JA")                # 30 m caps OBW at 2 kHz
    assert check_transmit(10_125_000, 1500.0, jurisdiction="JA") == []          # ...and 1.5 kHz fits


def test_a_narrow_emission_is_still_refused_without_a_declaration():
    """Narrowness alone is not permission — the caller must say what it is.

    A 50 Hz emission that does not declare itself could be anything, including a
    Fractor carrier or a tuning tone, and neither belongs on a calling frequency.
    """
    assert check_transmit(14_074_000, FT8_HZ, FT8_HZ)
    assert check_transmit(14_074_000, FT8_HZ, FT8_HZ, emission_mode=None)
    assert check_transmit(14_074_000, FT8_HZ, FT8_HZ, emission_mode="")


@pytest.mark.parametrize("dial,why", [
    (14_300_000, "14.300 Maritime Mobile / emergency"),
    (14_200_000, "14.200 DX calling"),
    (14_100_000, "14.100 NCDXF beacon chain"),
    (7_100_000, "7.100 IARU R3 emergency"),
    (28_200_000, "28.200 IBP beacons"),
    (50_110_000, "50.110 international DX calling"),
])
def test_unconditional_ranges_admit_no_declaration_at_all(dial, why):
    """`reserved_for=None` means no claim opens it. Emergency traffic especially.

    This is the half of the change that must never soften: the 2026-09-19 incident
    keyed 14.300 and 7.100, and no mode declaration may ever make that reachable.
    """
    for mode in (None, "FT8", "FT4", "MSK144", "SSB", "CW"):
        assert check_transmit(dial, FT8_HZ, FT8_HZ, emission_mode=mode), (why, mode)


# ------------------------------------------------------------- the probe's own bands

@pytest.mark.parametrize("dial", [
    1_840_000, 3_573_000, 7_074_000, 10_136_000, 14_074_000,
    18_100_000, 21_074_000, 28_074_000, 50_313_000,
])
def test_a_conforming_ft8_signal_is_permitted_on_every_band_we_probe(dial):
    """The probe must work on each band it may use, each having its own footprint.

    The antenna is changed by hand between them, so a run covers one band — but
    every band this licence permits needs to be probe-able. 12 m is absent on
    purpose; see the test below.
    """
    assert check_transmit(dial, FT8_HZ, FT8_HZ, emission_mode="FT8", jurisdiction="JA") == [], dial


def test_twelve_metres_ft8_is_not_available_to_this_station():
    """24.915 is the world FT8 frequency and JARL makes it CW-exclusive.

    JARL's 24 MHz CW segment runs to 24.920, so the frequency every other
    country's FT8 stations use is one this licence cannot key. Found 2026-09-23
    by the band table asserting against the band plan rather than restating it.

    Pinned because it is the kind of fact that gets "fixed" by someone widening a
    segment to make a test pass.
    """
    problems = check_transmit(24_915_000, FT8_HZ, FT8_HZ, emission_mode="FT8")
    assert problems
    assert any("CW" in p for p in problems), problems


def test_the_probe_offers_exactly_the_bands_the_band_plan_permits():
    """`ft8_probe`'s choices are DERIVED from the guard, never restated.

    Two tables describing the same frequencies is how a dial ends up legal in one
    and refused in the other, at the radio, at night. `available_bands()` asks the
    guard, so this test checks the derivation rather than a copy.
    """
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))
    import ft8_probe

    usable = ft8_probe.available_bands()
    refused = ft8_probe.band_refusals()
    assert set(usable) | set(refused) == set(ft8_probe.FT8_BANDS)
    assert not (set(usable) & set(refused))
    assert "12m" in refused and "12m" not in usable
    assert "20m" in usable and "40m" in usable

    # The guard is asked under the jurisdiction the probe used (`declared_jurisdiction`, the environment's): checked
    # without it, a run whose environment declared JA (a station `.env` loaded into `os.environ` by an earlier test in
    # the same worker) offered 160 m and refused it here (blast radius 2026-11-30, the Mac mini, order-dependent).
    from radio.band_plan import declared_jurisdiction
    for band, dial in usable.items():
        assert check_transmit(dial, ft8_probe.FT8_EMISSION_HZ,
                              ft8_probe.FT8_EMISSION_HZ,
                              emission_mode="FT8", jurisdiction=declared_jurisdiction()) == [], band
    assert ft8_probe.FT8_EMISSION_HZ <= MODE_MAX_HZ["FT8"]
