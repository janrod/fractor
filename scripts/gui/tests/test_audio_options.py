"""6a M4 (bench 2026-12-06): the Station tab's sound-card menu always offers the configured device, so binding the
`.env` value cannot reset it to auto and write that back."""
from __future__ import annotations

import sys
import types
from pathlib import Path

GUI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GUI))
sys.path.insert(0, str(GUI.parents[1]))

import operator_views as ov  # noqa: E402


def test_the_configured_device_is_an_option_before_any_scan():
    opts = ov.audio_options(None, "USB Audio CODEC")
    assert list(opts) == ["", "USB Audio CODEC"]


def test_a_scan_adds_inputs_and_keeps_the_configured_name():
    dev = lambda i, n, k: types.SimpleNamespace(index=i, name=n, inputs=k)
    scan = types.SimpleNamespace(audio=[dev(0, "MacBook Mic", 1), dev(2, "USB Audio CODEC", 2), dev(3, "Speakers", 0)],
                                 suggested_audio_in=2)
    opts = ov.audio_options(scan, "USB Audio CODEC")
    assert opts["2"].startswith("★ 2:") and "3" not in opts and "USB Audio CODEC" in opts


def test_nothing_configured_is_auto_alone():
    assert list(ov.audio_options(None, "")) == [""]
