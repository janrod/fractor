"""S-agc preflight half (owner 2026-10-19): a rig on slow AGC is NOTED at bring-up, never blocked.

`docs/bench_results/s_agc_2026-10-19.md`: with the IC-7300's AGC on SLOW the coherent SNR report ran 4-10 dB high
after a loud burst; on FAST it was right to within 0.4 dB.
"""
import argparse

import pytest

from radio.hardware import HAMLIB_AGC_SLOW, PreflightReport, _agc_note

station = pytest.importorskip("scripts.stations.station_v0_03")


def _report():
    return PreflightReport(freq_hz=28_580_000, mode="PKTUSB", ptt_on=False)


def test_slow_agc_is_noted():
    out = _agc_note(_report(), float(HAMLIB_AGC_SLOW))
    assert "agc-slow" in out.notes and out.problems == ()


@pytest.mark.parametrize("agc", [None, 0.0, 2.0, 5.0, 6.0])
def test_other_settings_and_an_unreadable_level_leave_the_report_alone(agc):
    assert _agc_note(_report(), agc) == _report()


def test_the_note_does_not_block_transmitting():
    args = argparse.Namespace(jurisdiction="JA", licence_class=None)
    assert station._preflight_block(args, _agc_note(_report(), float(HAMLIB_AGC_SLOW))) is None
