"""Protosim's modelled drive (BACKLOG 2aa): a key-down arrives at its family's keyed power offset from the label, and
a detected ACK's fate comes from the station gate's measured curve at that arrival SNR."""
import numpy as np
import pytest

from arq import protosim as ps
from arq.dack_curve import curve_channel, p_detect
from arq.phy import RungLink


def _channel(drive: str, snr: float = -14.0, snr_ref: str = "anchor", surface: str = "moderate"):
    sc = ps.Scenario.static("t", snr, drive=drive, snr_ref=snr_ref, surface_channel=surface)
    return ps.ReplayChannel(sc, seed=3, fs=48000.0, fer=ps.FerModel(surface))


def _robust(ch):
    real = RungLink(14)
    tok = ps.StatRung(real).transmit_burst([np.zeros(real.k, dtype=int)])
    ch.emit("initiator", 1.0, tok, fs_tx=real.fs)
    return tok


def _dack(ch, chips=8192):
    tok, _ = ps.StatDackPhy().transmit(None, code=3, chips=chips, route_rung=14)
    ch.emit("responder", 1.0, tok, fs_tx=tok.fs)
    return tok


def test_normalised_is_unchanged_every_key_down_at_the_label():
    ch = _channel("normalised")
    assert _robust(ch).snr_db == pytest.approx(-14.0)
    assert _dack(ch).snr_db == pytest.approx(-14.0)


@pytest.mark.parametrize("snr_ref,robust_db,dack_db", [("anchor", 6.63, 0.0), ("robust", 0.0, -6.63)])
def test_keyed_lands_each_family_at_its_offset(snr_ref, robust_db, dack_db):
    ch = _channel("keyed", snr_ref=snr_ref)
    assert _robust(ch).snr_db == pytest.approx(-14.0 + robust_db, abs=0.05)
    assert _dack(ch).snr_db == pytest.approx(-14.0 + dack_db, abs=0.05)


def test_keyed_detected_ack_draws_from_the_station_curve():
    """At the robust label -14 dB the 8192-chip ACK arrives at -20.6 dB on `moderate`: the station's gate hears it
    about 2 in 3 (`arq.dack_curve`), where its route rung 14's FER at -14 dB says nearly always."""
    ch = _channel("keyed", snr_ref="robust")
    assert ch._p_fail(ps.BurstToken(rung=14, k=-1, fs=48000.0, size=1, bits=[[]], is_robust=False, dack_code=1,
                                    dack_chips=8192), -20.63) == pytest.approx(
        1.0 - p_detect(8192, -20.63, "ccir_moderate"))
    assert 0.25 < p_detect(8192, -20.63, curve_channel("moderate")) < 0.75
    assert curve_channel("static") == "awgn"


def test_an_unmeasured_length_or_arrival_raises_rather_than_extrapolates():
    with pytest.raises(KeyError, match="2048"):
        p_detect(2048, -5.0, "awgn")
    with pytest.raises(ValueError, match="below the lowest measured point"):
        p_detect(256, -10.0, "awgn")                        # AWGN rows never reached the short codes' cliff
    assert p_detect(256, 20.0, "awgn") == 1.0               # above a row: held, detection only improves


def test_every_design_point_holds_through_the_station_gate():
    """The sizing rule's premise, measured: at each length's design point the station's gate on `moderate` detects at
    least 0.95 (`run_dack_station_curve.py`'s reading rule)."""
    from modem.detected_ack import DESIGN_POINTS
    for snr, chips in DESIGN_POINTS:
        assert p_detect(chips, snr, "ccir_moderate") >= 0.95, (chips, snr)


def test_unknown_drive_or_reference_is_refused():
    with pytest.raises(ValueError, match="drive"):
        ps.Scenario.static("t", 0.0, drive="loud")
    with pytest.raises(ValueError, match="snr_ref"):
        ps.Scenario.static("t", 0.0, snr_ref="data")
