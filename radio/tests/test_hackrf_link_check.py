"""Tests for the HackRF radiated link-check script (scripts/run_hackrf_link_check)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "run_hackrf_link_check",
    Path(__file__).resolve().parent.parent.parent / "scripts" / "run_hackrf_link_check.py",
)
lc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lc)


def test_dry_run_reports_a_good_link():
    assert lc.main(["--dry-run", "--rate", "2000000"]) == 0


def test_make_tone_then_analyze_roundtrip(tmp_path):
    f = tmp_path / "tone.iq"
    assert lc.main(["--make-tone", str(f), "--rate", "2000000",
                    "--seconds", "0.02", "--freq-offset", "50000"]) == 0
    assert f.exists() and f.stat().st_size > 0
    # A pure tone file analyzed straight back reads as a clean, non-clipping link.
    assert lc.main(["--analyze", str(f), "--rate", "2000000"]) == 0


def test_commands_mention_min_gain_and_amp_off(capsys):
    lc.main(["--commands", "--freq", "2450", "--rate", "2000000"])
    out = capsys.readouterr().out
    assert "-x 0 -a 0" in out          # minimum TX gain, amp off
    assert "hackrf_transfer -t" in out  # TX line
    assert "hackrf_transfer -r" in out  # RX line


def test_report_flags_clipping():
    from radio.hackrf_iq import CaptureStats
    st = CaptureStats(n_samples=1000, power_dbfs=-1.0, peak_dbfs=0.0, clipping=True,
                      tone_offset_hz=50000.0, tone_snr_db=40.0)
    lines, ok = lc.report_capture(st, 2_000_000)
    assert not ok
    assert any("CLIPPING" in ln for ln in lines)


def test_report_flags_dead_link():
    from radio.hackrf_iq import CaptureStats
    st = CaptureStats(n_samples=1000, power_dbfs=-30.0, peak_dbfs=-20.0, clipping=False,
                      tone_offset_hz=0.0, tone_snr_db=3.0)  # no tone
    lines, ok = lc.report_capture(st, 2_000_000)
    assert not ok
    assert any("no clear tone" in ln for ln in lines)
