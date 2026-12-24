"""Tests for the HackRF safety preflight report (scripts/run_hackrf_preflight)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from radio.hackrf import HackRFInfo

_spec = importlib.util.spec_from_file_location(
    "run_hackrf_preflight",
    Path(__file__).resolve().parent.parent.parent / "scripts" / "run_hackrf_preflight.py",
)
pf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pf)


def _two_units():
    return [
        HackRFInfo("aaaa1111", "2 (HackRF One)", "2021.03.1", "0xa"),
        HackRFInfo("bbbb2222", "2 (HackRF One)", "2021.03.1", "0xb"),
    ]


def test_clears_with_two_units_and_good_pad():
    lines, ok = pf.build_report(_two_units(), 40.0, tools_present=True)
    assert ok
    text = "\n".join(lines)
    assert "CLEARED TO ARM TX" in text
    assert "-25 dBm" in text  # the guarantee number


def test_blocks_when_only_one_unit():
    lines, ok = pf.build_report(_two_units()[:1], 40.0, tools_present=True)
    assert not ok
    assert "need 2" in "\n".join(lines)


def test_blocks_on_insufficient_pad_even_with_two_units():
    lines, ok = pf.build_report(_two_units(), 20.0, tools_present=True)
    assert not ok
    assert "NOT CLEARED" in "\n".join(lines)


def test_blocks_when_serials_not_distinct():
    dup = [HackRFInfo("same", "2", "fw", "p"), HackRFInfo("same", "2", "fw", "p")]
    lines, ok = pf.build_report(dup, 40.0, tools_present=True)
    assert not ok
    assert "not distinct" in "\n".join(lines)


def test_warns_when_tools_missing_but_pad_math_still_shown():
    lines, ok = pf.build_report([], 40.0, tools_present=False)
    assert not ok  # no units enumerated
    text = "\n".join(lines)
    assert "not on PATH" in text
    assert "worst-case RX = -25 dBm" in text  # guarantee still computed/printed


def test_dry_run_main_exits_zero_on_good_pad():
    assert pf.main(["--pad", "40", "--dry-run"]) == 0


def test_dry_run_main_exits_one_on_bad_pad():
    assert pf.main(["--pad", "25", "--dry-run"]) == 1


def test_stacked_pads_sum():
    assert pf.main(["--pad", "30", "--pad", "20", "--dry-run"]) == 0  # 50 dB clears


# --- radiated mode ---------------------------------------------------------- #
def test_radiated_clears_at_2400mhz_2m():
    lines, ok = pf.build_report(_two_units(), tools_present=True, radiated=(2.45e9, 2.0))
    assert ok
    text = "\n".join(lines)
    assert "CLEARED TO TRANSMIT" in text
    assert "whip-to-whip" in text
    assert "-25 dBm" in text


def test_radiated_blocks_close_low_band():
    lines, ok = pf.build_report(_two_units(), tools_present=True, radiated=(144e6, 1.0))
    assert not ok
    assert "NOT CLEARED" in "\n".join(lines)


def test_radiated_main_exits_zero_for_users_setup():
    assert pf.main(["--radiated", "2450", "2", "--dry-run"]) == 0


def test_radiated_main_blocks_vhf_close():
    assert pf.main(["--radiated", "144", "1", "--dry-run"]) == 1
