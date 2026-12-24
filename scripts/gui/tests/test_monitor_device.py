"""6a M4 (bench 2026-12-06): the Monitor's "auto" input is the station's configured device, not the OS default."""
from __future__ import annotations

import sys
import types
from pathlib import Path

GUI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GUI))
sys.path.insert(0, str(GUI.parents[1]))


def _with_config(monkeypatch, audio_device: str):
    import monitor
    fake = types.SimpleNamespace(load=lambda: types.SimpleNamespace(audio_device=audio_device))
    monkeypatch.setitem(sys.modules, "config_store", fake)
    return monitor.configured_input()


def test_auto_uses_the_configured_device_name(monkeypatch):
    assert _with_config(monkeypatch, "USB Audio CODEC") == "USB Audio CODEC"


def test_auto_uses_the_input_half_of_a_split_codec_and_keeps_an_index(monkeypatch):
    assert _with_config(monkeypatch, "3,4") == 3


def test_auto_with_nothing_configured_is_the_os_default(monkeypatch):
    assert _with_config(monkeypatch, "") is None
