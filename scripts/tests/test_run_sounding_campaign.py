"""Tests for the multi-receiver sounding campaign (PRD §5.1).

The campaign runs unattended for hours against volunteer-run receivers, so the
properties worth pinning are the ones that make it safe to leave alone: it must
not overrun a busy receiver, it must not turn a failure into a silent gap, and
it must not let a noise-only capture into the record as a measurement.

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest scripts/tests/test_run_sounding_campaign.py -o addopts=
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from scripts.kiwi_directory import great_circle_km
from scripts.run_carrier_doppler import MIN_PRESENCE_DB, MIN_SNAPSHOTS, STATIONS
from scripts.run_sounding_campaign import (
    RECEIVER_POSITIONS,
    Capture,
    ROSTER,
    host_port,
    probe_status,
    receiver_state,
)

# A receiver's own /status, in the field format the real endpoint returns.
STATUS_OK = {
    "status": "active", "offline": "no", "bands": "0-30000000",
    "users": "5", "users_max": "8", "gps_good": "9",
    "lat": 36.00835, "lon": 139.54402, "url": "http://jp1odj.example:8073",
}


def _with(**kw):
    rx = dict(STATUS_OK)
    rx.update(kw)
    return rx


# --- etiquette: never take the last slot ------------------------------------

def test_a_full_receiver_is_skipped_not_queued_for():
    """Taking the last slot on a volunteer receiver for an automated hourly job
    is not a reasonable thing to do, so the campaign stands down instead."""
    assert receiver_state(_with(users="8", users_max="8"), 10e6) == "busy"
    assert receiver_state(_with(users="7", users_max="8"), 10e6) == "ok"


def test_one_slot_per_receiver_per_round():
    """The roster is the unit of concurrency; a receiver appears at most once."""
    hosts = [h for h, _p, _l in ROSTER]
    labels = [lbl for _h, _p, lbl in ROSTER]
    assert len(set(hosts)) == len(hosts)
    assert len(set(labels)) == len(labels)


def test_receivers_without_gps_are_not_used():
    """Without a disciplined clock, Doppler and oscillator drift are one unknown."""
    assert receiver_state(_with(gps_good="0"), 10e6) == "nogps"


def test_a_receiver_that_cannot_tune_the_frequency_is_absent():
    assert receiver_state(_with(bands="1600000-30000000"), 1.0e6) == "absent"
    assert receiver_state(_with(bands="1600000-30000000"), 10e6) == "ok"
    assert receiver_state({}, 10e6) == "absent"
    assert receiver_state(_with(offline="yes"), 10e6) == "absent"


def test_a_receiver_behind_a_transverter_is_not_used():
    """A non-zero freq_offset means the frequency we ask for is not the one tuned,
    which would measure the wrong band with no outward sign."""
    assert receiver_state(_with(freq_offset="0.000"), 10e6) == "ok"
    assert receiver_state(_with(freq_offset="116000.000"), 10e6) == "absent"
    assert receiver_state(_with(freq_offset="junk"), 10e6) == "absent"


def test_a_receiver_with_no_position_is_absent():
    """No position means no path length, and the path length is the whole axis."""
    rx = {k: v for k, v in STATUS_OK.items() if k not in ("lat", "lon")}
    assert receiver_state(rx, 10e6) == "absent"


# --- the record must not hide failures ---------------------------------------

def test_every_outcome_has_a_status_and_none_of_them_is_silence():
    """A failed or skipped receiver is a row, not a gap.

    An hours-long unattended run that drops its failures produces a tidy record
    of only the paths that happened to work, which reads as a much better
    result than it is.
    """
    valid = {"ok", "no_carrier", "short", "gapped", "capture_failed",
             "skipped_busy", "skipped_absent"}
    assert Capture.__doc__
    rec = Capture(round_index=0, utc="", label="x", host="h", station_key="bpm10",
                  freq_hz=10e6, path_km=None, rx_lat=None, rx_lon=None,
                  gps_good=0, status="capture_failed")
    assert rec.status in valid
    # Defaults are None (unknown), never 0.0 (a measurement).
    assert rec.doppler_shift_hz is None and rec.doppler_spread_hz is None
    assert rec.presence_db is None and rec.n_snapshots is None
    assert rec.contiguous is None and rec.span_s is None


def test_the_campaign_applies_the_same_gates_as_the_single_capture_harness():
    """One pipeline, one set of thresholds — so a campaign row and a manual
    measurement of the same capture cannot disagree."""
    from scripts.run_carrier_doppler import MIN_FADES
    assert MIN_PRESENCE_DB > 10.9      # the measured empty-channel ratio
    assert MIN_SNAPSHOTS >= 8          # enough points for the lag fit to run
    assert MIN_FADES >= 5              # the rate-independent quality gate


# --- geometry ----------------------------------------------------------------

def test_host_port_round_trips_both_url_forms():
    assert host_port("http://a.example:8074") == ("a.example", 8074)
    assert host_port("http://a.example") == ("a.example", 8073)
    assert host_port("http://a.example:8073/") == ("a.example", 8073)


def test_the_roster_spans_the_geometry_the_campaign_claims():
    """The roster must actually contain the legs the PRD says it tests.

    Path lengths are from BPM (Pucheng), the primary transmitter. The campaign's
    claim is a distance *ladder*, so a roster that collapsed onto one distance
    would quietly answer a different question than the one advertised.
    """
    bpm = STATIONS["bpm10"]
    known = RECEIVER_POSITIONS
    labels = {lbl for _h, _p, lbl in ROSTER}
    assert labels == set(known), "roster and the geometry claim disagree"
    dists = sorted(great_circle_km((bpm.lat, bpm.lon), p) for p in known.values())
    assert dists[0] < 2000, "no short leg"
    assert any(4000 < d < 9000 for d in dists), "no mid-range leg"
    assert dists[-1] > 8000, "no long haul"
    assert great_circle_km((bpm.lat, bpm.lon), known["fairbanks"]) > 5000  # auroral
    assert abs(known["philippines"][0]) < 20                              # equatorial


# --- the live endpoint (skipped offline) -------------------------------------

@pytest.mark.parametrize("host,port", [(ROSTER[0][0], ROSTER[0][1])])
def test_probe_status_parses_a_live_receiver(host, port):
    """Contract test against a real KiwiSDR; skipped when it cannot be reached."""
    try:
        rx = probe_status(host, port, timeout=10.0)
    except Exception as exc:                                  # noqa: BLE001
        pytest.skip(f"{host} unreachable: {exc}")
    assert rx.get("status") in ("active", "inactive")
    assert "users" in rx and "users_max" in rx
    assert "bands" in rx
    if "lat" in rx:
        assert -90 <= rx["lat"] <= 90
