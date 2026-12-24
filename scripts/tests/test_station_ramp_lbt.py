"""The drive ramp's listen-before-talk (`station_v0_03._ramp_listen_before_talk`): waits through a busy window,
keys on a clear one, fails open at the bound, and is skipped without the A8 sensor."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

from radio.streaming import SoundCardDead

_ST = Path(__file__).resolve().parents[1] / "stations" / "station_v0_03.py"


def _station():
    spec = importlib.util.spec_from_file_location("station_v0_03_ramp_lbt", _ST)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class _Busy:
    band_hz = (300.0, 2700.0)


class _Dev:
    """Plays back a script of windows: a peer's bursty ramp, then quiet."""

    def __init__(self, windows):
        self.windows, self.calls = list(windows), 0

    def record(self, seconds, fs):
        self.calls += 1
        return self.windows.pop(0) if self.windows else self._quiet(seconds, fs)

    @staticmethod
    def _quiet(seconds, fs, seed=3):
        return np.random.default_rng(seed).standard_normal(int(seconds * fs)) * 0.01


def _ramp(seconds=6.0, fs=48000.0, seed=4):
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * fs)) / fs
    on = (t % 2.8) < 1.6
    return rng.standard_normal(t.size) * 0.01 + on * 0.1 * np.sin(2 * np.pi * 1500.0 * t)


def test_it_waits_out_a_peers_ramp_then_keys_on_the_first_clear_window():
    st, logs = _station(), []
    dev = _Dev([_ramp(seed=1), _ramp(seed=2)])
    clock = iter(range(0, 1000, 6)).__next__
    assert st._ramp_listen_before_talk(dev, _Busy(), 48000.0, lambda ev, **k: logs.append((ev, k)), clock=clock)
    assert dev.calls == 3 and logs[-1][0] == "ramp_lbt" and logs[-1][1]["clear"]


def test_it_fails_open_at_the_bound_and_is_skipped_without_the_sensor():
    st, logs = _station(), []
    dev = _Dev([_ramp(seed=s) for s in range(100)])
    clock = iter(range(0, 10000, 60)).__next__
    assert not st._ramp_listen_before_talk(dev, _Busy(), 48000.0, lambda ev, **k: logs.append((ev, k)),
                                           clock=clock, max_wait_s=120.0)
    assert logs[-1][1]["clear"] is False
    assert st._ramp_listen_before_talk(_Dev([]), None, 48000.0, lambda *a, **k: None)


class _DeadDev:
    """A card that raises on every record (s450: PortAudioError, AUHAL err 35), or only the first ``fails`` times."""

    def __init__(self, fails=10**9):
        self.fails, self.calls = fails, 0

    def record(self, seconds, fs):
        self.calls += 1
        if self.calls <= self.fails:
            raise RuntimeError("Error opening InputStream: Internal PortAudio error [PaErrorCode -9986]")
        return _Dev._quiet(seconds, fs)


def test_a_record_failure_is_not_a_clear_channel():
    """2af (`prd_output_stall_2026-12-11.md` S3): s450 logged `clear=True reason="record failed"` and keyed into a
    dead card. A sensor that raised re-tries once, then ends the station; it never reads as clear."""
    st, logs, naps = _station(), [], []
    dev = _DeadDev()
    with pytest.raises(SoundCardDead, match="would not record"):
        st._ramp_listen_before_talk(dev, _Busy(), 48000.0, lambda ev, **k: logs.append((ev, k)), sleep=naps.append)
    assert dev.calls == 2 and naps == [2.0]
    assert not any(k.get("clear") for _, k in logs)


def test_one_record_failure_then_a_clear_window_keys():
    st, logs = _station(), []
    dev = _DeadDev(fails=1)
    assert st._ramp_listen_before_talk(dev, _Busy(), 48000.0, lambda ev, **k: logs.append((ev, k)),
                                       sleep=lambda s: None)
    assert dev.calls == 2 and logs[-1][1]["clear"] is True
