"""The CW identifier and its timer (`radio/station_id.py`, A8 ID half, owner gate 2026-09-24).

Numerical, not "does it run": element timing is checked against the PARIS standard to a
sample, the occupied bandwidth against the band plan the ID must pass through, and the
interval under a fake clock so ten minutes costs nothing.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pytest
from scipy.signal import hilbert

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from modem.spectrum import occupied_bandwidth
from radio.band_plan import check_transmit
from radio.station_env import load_dotenv
from radio.station_id import (
    ID_INTERVAL_S,
    MORSE,
    IdTimer,
    NoCallsignError,
    cw_duration_s,
    id_text,
    morse_units,
    normalise_callsign,
    render_cw,
    resolve_callsign,
)

FS = 48000.0
TONE = 1500.0


def _keyed_runs(audio: np.ndarray, fs: float) -> list[tuple[int, int]]:
    """``(start, stop)`` sample indices where the envelope is above half amplitude."""
    env = np.abs(hilbert(audio))
    on = env >= 0.5 * env.max()
    edges = np.flatnonzero(np.diff(on.astype(int)))
    starts = list(edges[::2] + 1)
    stops = list(edges[1::2] + 1)
    return list(zip(starts, stops))


# --- timing: PARIS, to the sample ------------------------------------------------------ #


def test_paris_is_43_units_key_down_to_key_up():
    """PARIS is the 50-unit standard word; 43 of those are the word itself, 7 its gap."""
    assert morse_units("PARIS") == 43


@pytest.mark.parametrize("wpm", [15.0, 20.0, 25.0])
def test_element_lengths_and_spacing_follow_paris_at_every_speed(wpm):
    """A dot is 1.2/wpm s, a dash three dots, and every element sits where PARIS puts it.

    Measured at the half-amplitude points of the rendered audio's envelope, which the
    raised-cosine shaping leaves exactly on the ideal transitions.
    """
    unit = 1.2 / wpm
    audio = render_cw("PARIS", FS, TONE, wpm=wpm)
    runs = _keyed_runs(audio, FS)
    # P .--.  A .-  R .-.  I ..  S ...  -> 14 elements
    expected = [1, 3, 3, 1, 1, 3, 1, 3, 1, 1, 1, 1, 1, 1]
    assert len(runs) == len(expected)
    widths = [(b - a) / FS / unit for a, b in runs]
    assert np.allclose(widths, expected, atol=0.02), widths
    span = (runs[-1][1] - runs[0][0]) / FS
    assert span == pytest.approx(43 * unit, abs=2e-3)


def test_duration_helper_matches_the_rendered_audio():
    for text in ("DE JA1CALL", "DE JA1CALL/1", "DE W1AW"):
        audio = render_cw(text, FS, TONE)
        assert audio.size / FS == pytest.approx(cw_duration_s(text), abs=1e-3)


def test_every_character_a_callsign_can_need_has_a_distinct_code():
    codes = list(MORSE.values())
    assert len(codes) == len(set(codes))
    assert set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/") <= set(MORSE)


# --- spectrum: inside the band plan, and no key clicks --------------------------------- #


def test_the_id_is_narrow_and_centred_on_its_tone():
    """~100 Hz at 99% power, centred on the tone — a tiny fraction of the 3 kHz segment."""
    audio = render_cw(id_text("JA1CALL"), FS, TONE)
    bw = occupied_bandwidth(audio, FS)
    assert bw["bw99_hz"] < 150.0
    f = np.fft.rfftfreq(audio.size, 1 / FS)
    p = np.abs(np.fft.rfft(audio)) ** 2
    assert np.sum(f * p) / np.sum(p) == pytest.approx(TONE, abs=5.0)


def test_shaped_keying_is_materially_narrower_than_hard_keying():
    """The raised-cosine edges are what hold the width: hard keying splatters (key clicks)."""
    text = id_text("JA1CALL")
    shaped = occupied_bandwidth(render_cw(text, FS, TONE), FS)["bw99_hz"]
    hard = occupied_bandwidth(render_cw(text, FS, TONE, rise_s=1 / FS), FS)["bw99_hz"]
    assert shaped < 0.7 * hard, (shaped, hard)


def test_the_id_passes_the_band_plan_where_the_data_does_and_fails_where_it_fails():
    """Same interlock, own width: legal in the 14 MHz 全電波型式 segment, refused in the FT8
    watering hole and on the Maritime Mobile net exactly as the data would be."""
    audio = render_cw(id_text("JA1CALL"), FS, TONE)
    obw = occupied_bandwidth(audio, FS)["bw99_hz"]
    span = TONE + obw / 2
    assert check_transmit(14_105_000.0, obw, emission_span_hz=span) == []
    assert check_transmit(14_074_000.0, obw, emission_span_hz=span)
    assert check_transmit(14_299_000.0, obw, emission_span_hz=span)


# --- callsign: refused unless it is a real, sendable one -------------------------------- #


@pytest.mark.parametrize("raw,want", [("ja1call", "JA1CALL"), (" JA1CALL/1 ", "JA1CALL/1"),
                                      ("W1AW", "W1AW")])
def test_real_callsigns_are_accepted_and_normalised(raw, want):
    assert normalise_callsign(raw) == want


@pytest.mark.parametrize("raw", [None, "", "  ", "N0CALL", "n0call", "NOCALL", "HELLO",
                                 "12345", "JA1 CALL", "JA1CALL!", "A1"])
def test_no_callsign_or_a_placeholder_is_refused(raw):
    with pytest.raises(NoCallsignError):
        normalise_callsign(raw)


def test_flag_beats_environment_beats_dotenv(tmp_path, monkeypatch):
    """The documented precedence (`radio/station_env.py`) holds for the callsign."""
    monkeypatch.delenv("FRACTOR_CALLSIGN", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("FRACTOR_CALLSIGN=JA1AAA\n")

    # .env only
    load_dotenv(env_file)
    assert resolve_callsign(None) == "JA1AAA"
    # a real environment variable is not overwritten by .env
    monkeypatch.setenv("FRACTOR_CALLSIGN", "JA1CALL")
    load_dotenv(env_file)
    assert resolve_callsign(None) == "JA1CALL"
    # and the flag beats both
    assert resolve_callsign("W1AW") == "W1AW"


def test_nothing_configured_is_refused(monkeypatch):
    monkeypatch.delenv("FRACTOR_CALLSIGN", raising=False)
    with pytest.raises(NoCallsignError):
        resolve_callsign(None)


# --- the interval, under a fake clock --------------------------------------------------- #


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_the_timer_is_due_first_then_at_the_interval():
    clk = _Clock()
    timer = IdTimer(clock=clk)
    assert timer.interval_s == ID_INTERVAL_S == 600.0
    assert timer.due()
    timer.mark()
    clk.t = 599.0
    assert not timer.due()
    clk.t = 600.0
    assert timer.due()


def test_anchor_starts_the_interval_without_counting_an_id():
    """The deployable's opening key-down identifies on the wire, so it anchors, not marks."""
    clk = _Clock()
    timer = IdTimer(clock=clk)
    clk.t = 10.0
    assert timer.anchor() == 10.0 and timer.count == 0
    assert not timer.due()
    clk.t = 610.0
    assert timer.due()


def test_the_timer_is_due_BEFORE_an_emission_that_would_overrun():
    """It looks ahead: at 550 s a 60 s key-down would end at 610, so identify now."""
    clk = _Clock()
    timer = IdTimer(clock=clk)
    timer.mark()
    clk.t = 550.0
    assert not timer.due(upcoming_s=40.0)
    assert timer.due(upcoming_s=60.0)
    with pytest.raises(ValueError):
        timer.due(upcoming_s=601.0)


def test_a_simulated_half_hour_is_never_unidentified_for_longer_than_the_interval():
    """Blocks of 45 s with 12 s gaps for 30 minutes: every block must END within 600 s of
    the last ID's start, and IDs must not be sent more often than the schedule needs."""
    clk = _Clock()
    timer = IdTimer(clock=clk)
    id_times, block_s, gap_s, id_s = [], 45.0, 12.0, 5.0
    while clk.t < 1800.0:
        if timer.due(upcoming_s=block_s):
            id_times.append(timer.mark())
            clk.t += id_s
        start = clk.t
        clk.t += block_s
        assert clk.t - id_times[-1] <= 600.0 + 1e-9, (start, id_times[-1])
        clk.t += gap_s
    spacing = np.diff(id_times)
    assert np.all(spacing <= 600.0)
    # and not needlessly often: each ID covers at least 600 - (one block + gap + id) s
    assert np.all(spacing >= 600.0 - (block_s + gap_s + id_s))
    assert len(id_times) == 4
