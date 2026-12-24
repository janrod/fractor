"""Numerical tests for scripts/ft8_probe.py -- the footprint probe's waveform.

The probe exists to tell us where *our own* antenna reaches, and every answer it
gives is downstream of one thing: that the audio we key is really FT8. A renderer
that is subtly wrong does not fail loudly -- it transmits something nobody decodes,
PSKReporter stays empty, and we conclude the path is shut. That is the
plausible-but-wrong outcome this project treats as the worst one, and it would
send us looking for propagation that was never the problem.

So the load-bearing test here is the round trip through WSJT-X's **own** decoder
(`test_wsjtx_decodes_our_own_rendering`). It is the standing rule -- never trust a
harness that has not decoded a known-good input -- applied with the incumbent as
the judge: if `jt9` reads our audio, every FT8 receiver on the band will.

The rest pin the defining constants of the FT8 specification (79 symbols, 6.25 Bd,
6.25 Hz spacing, the Costas array) and the one measured property that makes this a
fair proxy for the ladder: a PAPR within ~0.1 dB of it, so the same drive delivers
the same average power.

Run (from repo root):
    .venv/bin/python -m pytest scripts/tests/test_ft8_probe.py -o addopts=
"""
import math
import os
import subprocess
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import ft8_probe  # noqa: E402


def _have(candidates):
    try:
        ft8_probe._tool(candidates, "tool")
        return True
    except RuntimeError:
        return False


needs_ft8code = pytest.mark.skipif(
    not _have(ft8_probe.FT8CODE_CANDIDATES), reason="WSJT-X ft8code not installed")
needs_jt9 = pytest.mark.skipif(
    not _have(ft8_probe.JT9_CANDIDATES), reason="WSJT-X jt9 not installed")


# ----------------------------------------------------------------- the specification

def test_the_ft8_constants_are_the_published_ones():
    """79 symbols at 6.25 Bd is 12.64 s, and h=1 puts the tones 6.25 Hz apart.

    These four numbers define the waveform. They are asserted against each other
    rather than restated, so a change to one that does not follow through shows up.
    """
    assert ft8_probe.NSYM == 79
    assert ft8_probe.NSYM_DATA + 3 * 7 == ft8_probe.NSYM  # 58 data + 3x7 Costas
    assert ft8_probe.BAUD == pytest.approx(6.25)
    assert ft8_probe.TONE_SPACING_HZ == pytest.approx(ft8_probe.BAUD)  # modulation index 1
    assert ft8_probe.transmission_s() == pytest.approx(12.64, abs=1e-9)
    # Eight tones 6.25 Hz apart occupy 43.75 Hz; the declared emission covers it
    # with room for the GFSK skirts and is still ~50x inside any data segment.
    assert 7 * ft8_probe.TONE_SPACING_HZ < ft8_probe.FT8_EMISSION_HZ < 100.0


def test_the_slot_grid_divides_utc_evenly():
    """15 s slots must tile the minute, or the probe drifts out of the cycle."""
    assert 60.0 % ft8_probe.SLOT_S == 0
    assert ft8_probe.transmission_s() < ft8_probe.SLOT_S - ft8_probe.TX_OFFSET_S


@needs_ft8code
def test_channel_symbols_carry_the_costas_sync_arrays():
    """FT8 interleaves 3x7 Costas 3,1,4,0,6,5,2 at symbols 0, 36 and 72."""
    tones = ft8_probe.channel_symbols("CQ JA1CALL PM95")
    assert tones.shape == (79,)
    assert tones.min() >= 0 and tones.max() <= 7
    for off in ft8_probe.SYNC_AT:
        assert np.array_equal(tones[off:off + 7], ft8_probe.COSTAS)


@needs_ft8code
def test_different_messages_differ_only_outside_the_sync():
    """The sync is fixed; the payload is not. Catches a parse that returns a constant."""
    a = ft8_probe.channel_symbols("CQ JA1CALL PM95")
    b = ft8_probe.channel_symbols("CQ JA1ZZZ QM06")
    for off in ft8_probe.SYNC_AT:
        assert np.array_equal(a[off:off + 7], b[off:off + 7])
    assert not np.array_equal(a, b)


# --------------------------------------------------------------------- the waveform

@needs_ft8code
def test_the_rendering_is_constant_envelope_at_the_ladders_papr():
    """PAPR 3.02 dB -- within 0.1 dB of the ladder's measured 3.05-3.09 dB.

    This is what makes the probe a fair proxy. A footprint measured at a different
    average power would not transfer to a Fractor flight at the same ``--tx-peak``,
    and the whole protocol (probe -> scrape -> select -> fly) rests on it doing so.
    A sine wave is 3.01 dB; GFSK's envelope dips only where the phase path turns.
    """
    wave = ft8_probe.render(ft8_probe.channel_symbols("CQ JA1CALL PM95"))
    papr_db = 10 * np.log10((wave ** 2).max() / (wave ** 2).mean())
    assert 2.9 < papr_db < 3.2, papr_db
    assert abs(papr_db - 3.05) < 0.15      # rung 7, measured 2026-09-23


@needs_ft8code
@pytest.mark.parametrize("fs", [12000.0, 48000.0])
def test_the_rendering_has_the_right_length_and_no_clipping(fs):
    wave = ft8_probe.render(ft8_probe.channel_symbols("CQ JA1CALL PM95"), fs=fs)
    assert wave.size == int(round(fs / ft8_probe.BAUD)) * ft8_probe.NSYM
    assert wave.size / fs == pytest.approx(ft8_probe.transmission_s())
    assert abs(wave).max() <= 1.0
    # Ramped ends: the first and last samples must not start at full swing, or the
    # keyed edge splatters across the band.
    assert abs(wave[0]) < 1e-6 and abs(wave[-1]) < 0.05


@needs_ft8code
def test_the_occupied_bandwidth_is_the_ft8_one():
    """Measured from the waveform, the emission sits inside the declared 50 Hz.

    A hard-keyed 8-FSK would be far wider; this asserts the Gaussian shaping is
    actually applied, which no amount of "does it run" would catch.
    """
    fs = 12000.0
    wave = ft8_probe.render(ft8_probe.channel_symbols("CQ JA1CALL PM95"), fs=fs)
    spec = np.abs(np.fft.rfft(wave * np.hanning(wave.size))) ** 2
    freqs = np.fft.rfftfreq(wave.size, 1 / fs)
    power = np.cumsum(spec) / spec.sum()
    lo = freqs[np.searchsorted(power, 0.005)]
    hi = freqs[np.searchsorted(power, 0.995)]
    assert 20.0 < hi - lo < ft8_probe.FT8_EMISSION_HZ, (lo, hi)
    assert abs((lo + hi) / 2 - ft8_probe.AUDIO_TONE_HZ) < 30.0


# ------------------------------------------------------------------ the gate itself

@needs_ft8code
@needs_jt9
def test_wsjtx_decodes_our_own_rendering(tmp_path):
    """The gate: WSJT-X's decoder reads back what we rendered, bit for bit.

    Nothing may be keyed with a renderer that fails this. `self_test` raises rather
    than returning a verdict for exactly that reason, and `main` calls it before
    opening the radio.
    """
    result = ft8_probe.self_test("CQ JA1CALL PM95", tmp_path)
    assert result["decoded"] is not None
    assert "CQ JA1CALL PM95" in result["decoded"]
    # DT is the decoder's estimate of our start time relative to the slot. Our
    # TX_OFFSET_S must put it at zero; -0.5 would mean we key half a second early
    # on air, which costs margin against every receiver's window.
    dt = float(result["decoded"].split()[2])
    assert abs(dt) < 0.15, result["decoded"]


@needs_ft8code
@needs_jt9
def test_a_corrupted_rendering_does_not_decode(tmp_path, monkeypatch):
    """The control. Without it, a decoder that reports success on anything passes.

    The corruption is applied to the 58 **data** symbols and leaves all three
    Costas arrays intact, so the decoder still synchronises and still measures a
    signal -- and must then reject it on the 14-bit CRC. That is a sharper control
    than scrambling everything: it proves the decode we rely on is reading our
    payload, not merely detecting that something FT8-shaped was transmitted.

    (Corrupting one Costas array is NOT enough, measured 2026-09-23: FT8 carries
    three and syncs happily on the surviving two.)
    """
    real = ft8_probe.render
    data = np.r_[7:36, 43:72]

    def scrambled(tones, **kw):
        tones = np.asarray(tones).copy()
        tones[data] = tones[data][::-1]
        return real(tones, **kw)

    monkeypatch.setattr(ft8_probe, "render", scrambled)
    with pytest.raises(RuntimeError, match="did not decode"):
        ft8_probe.self_test("CQ JA1CALL PM95", tmp_path)


# ------------------------------------------------------------------------- geodesy

def test_grid_to_latlon_matches_the_stations_configured_locator():
    """PM95tq is JA1CALL's grid; radio/station_env.py documents it as such."""
    lat, lon = ft8_probe.grid_to_latlon("PM95tq")
    assert lat == pytest.approx(35.69, abs=0.02)
    assert lon == pytest.approx(139.62, abs=0.02)


def test_grid_to_latlon_is_consistent_with_the_directory_helper():
    """Two implementations of the same system must agree, or a distance is wrong.

    `kiwi_directory` resolves receiver positions and this module resolves reporter
    positions; the probe feeds one into the other, so a disagreement would put a
    Kiwi at the wrong distance from a path we proved open.
    """
    from scripts.kiwi_directory import grid_to_latlon as kd_grid
    for grid in ("PM95tq", "FN42me", "EM70tf", "CN87", "JO32fx", "RE78"):
        a, b = ft8_probe.grid_to_latlon(grid), kd_grid(grid)
        assert a[0] == pytest.approx(b[0], abs=0.03), grid
        assert a[1] == pytest.approx(b[1], abs=0.05), grid


def test_great_circle_against_closed_forms():
    quarter = math.pi / 2 * 6371.0
    assert ft8_probe.great_circle_km((0.0, 0.0), (0.0, 90.0)) == pytest.approx(quarter, rel=1e-9)
    assert ft8_probe.great_circle_km((0.0, 0.0), (90.0, 0.0)) == pytest.approx(quarter, rel=1e-9)
    assert ft8_probe.great_circle_km((35.69, 139.62), (35.69, 139.62)) == pytest.approx(0.0, abs=1e-6)


def test_the_known_paths_come_out_at_their_published_distances():
    """Against the distances the 2026-09-21 first-ionospheric record publishes."""
    home = ft8_probe.grid_to_latlon("PM95tq")
    for grid, km in (("CN88", 7836), ("CM87", 8294), ("PM35", 1100)):
        got = ft8_probe.great_circle_km(home, ft8_probe.grid_to_latlon(grid))
        assert abs(got - km) < 350, (grid, got, km)


# ----------------------------------------------- the message grid vs the home grid

def test_the_cq_carries_four_characters_and_distances_use_the_full_locator():
    """An FT8 standard message holds 4 grid characters. Distances must not.

    These were the same value until 2026-09-23, and the error was invisible where
    it did not matter and gross where it did. PM95's field centre is (35.50,
    139.00) against PM95tq's (35.69, 139.62) -- **60.2 km apart**. On the 8828 km
    path that is 0.6%; on the short paths this probe exists to find it printed
    64 km and 75 km for receivers 15-24 km away, and those were the spots used to
    argue a local path could carry a coherent rung.

    The regression is cheap and the failure mode was not, so both halves are
    asserted: the message truncates, the geometry does not.
    """
    full, four = "PM95tq", "PM95"
    assert ft8_probe.great_circle_km(
        ft8_probe.grid_to_latlon(full), ft8_probe.grid_to_latlon(four)) > 50.0

    # what a 4-character home does to a short path, against the true one
    near = ft8_probe.grid_to_latlon("PM95UM")            # 7M3CFM, ~20 km away
    true_km = ft8_probe.great_circle_km(ft8_probe.grid_to_latlon(full), near)
    coarse_km = ft8_probe.great_circle_km(ft8_probe.grid_to_latlon(four), near)
    assert true_km < 25.0, true_km
    assert coarse_km > 3 * true_km, (coarse_km, true_km)


def test_a_six_character_grid_resolves_inside_its_own_square():
    """Sanity on the subsquare maths, which is what the fix depends on."""
    centre = ft8_probe.grid_to_latlon("PM95")
    for sub in ("PM95aa", "PM95tq", "PM95xx"):
        pos = ft8_probe.grid_to_latlon(sub)
        assert abs(pos[0] - centre[0]) <= 0.55, sub    # 1 deg tall
        assert abs(pos[1] - centre[1]) <= 1.05, sub    # 2 deg wide
