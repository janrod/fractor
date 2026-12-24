"""The closing ID listens before it keys (`docs/reference/prd_closing_id_listen_2026-11-28.md`, owner 2026-11-29).

Against the busy detector's own behaviour on closed-form audio (band noise, an in-band tone ~20 dB over it), with the
streaming capture's mock: the listen hears the capture's history, a busy channel defers, the one-shot wait ends when
the channel clears or at its bound, and a sensor fault keys the ID as before (fail open)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from modem.channel_busy import ChannelBusyDetector
from radio.streaming import MockStreamingCapture, ScriptedEmission

STATION = Path(__file__).resolve().parents[1] / "stations" / "station_v0_03.py"
FS = 8000.0
BAND = (300.0, 2700.0)


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("station_v0_03_cid", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _noise(seconds: float, seed: int, std: float = 0.01) -> np.ndarray:
    return np.random.default_rng(seed).normal(0.0, std, int(round(seconds * FS)))


def _tone(seconds: float, amp: float = 0.1, f: float = 1500.0) -> np.ndarray:
    t = np.arange(int(round(seconds * FS))) / FS
    return amp * np.sin(2 * np.pi * f * t)


def _warm_detector(seed: int = 1) -> ChannelBusyDetector:
    det = ChannelBusyDetector(fs=FS, band_hz=BAND)
    det.update(_noise(2.0, seed=seed))
    assert det.warm and not det.busy
    return det


def _capture(audio: np.ndarray) -> MockStreamingCapture:
    """The mock's lookback is its timeline's first seconds: ``audio`` begins with the history the listen hears."""
    return MockStreamingCapture(fs=FS, emissions=[ScriptedEmission(0.0, audio)], duration_s=audio.size / FS)


def test_the_settings_are_the_owner_s(st):
    """At most 60 s of deferral (owner 2026-11-29), the call's own 1.5 s of history heard first."""
    assert st.CLOSING_ID_DEFER_MAX_S == 60.0 and st.CLOSING_ID_LISTEN_S == 1.5


def test_a_quiet_channel_keys_the_id_at_once(st):
    det = _warm_detector()
    assert st._closing_id_busy(_capture(_noise(6.0, seed=2)), det, lambda *a, **k: None) is False


def test_a_caller_keying_in_the_capture_s_last_seconds_reads_busy(st):
    """The next caller's CONNECT began 1.2 s before the session ended (F4: the responder keyed ~1.9 s in)."""
    x = _noise(6.0, seed=3)
    x[int(0.3 * FS):] += _tone(6.0 - 0.3)            # 1.2 s of the 1.5 s history the listen hears
    det = _warm_detector()
    assert st._closing_id_busy(_capture(x), det, lambda *a, **k: None) is True


def test_the_one_shot_wait_ends_when_the_channel_clears(st):
    """A 3 s occupant from the session's end: the wait re-listens and ends within the detector's hang of it."""
    x = _noise(20.0, seed=4)
    x[: int(3.0 * FS)] += _tone(3.0)
    det = _warm_detector()
    cap = MockStreamingCapture(fs=FS, emissions=[ScriptedEmission(0.0, x)], duration_s=20.0)
    det.update(x[: int(1.0 * FS)])
    assert det.busy
    waited = st._wait_until_clear(cap, det, lambda *a, **k: None, max_s=60.0, poll_s=0.5)
    assert 2.0 <= waited <= 6.0 and not det.busy


def test_the_one_shot_wait_stops_at_its_bound(st):
    x = _noise(20.0, seed=5) + _tone(20.0)
    det = _warm_detector()
    det.update(x[: int(1.0 * FS)])
    cap = MockStreamingCapture(fs=FS, emissions=[ScriptedEmission(0.0, x)], duration_s=20.0)
    waited = st._wait_until_clear(cap, det, lambda *a, **k: None, max_s=4.0, poll_s=0.5)
    assert waited == pytest.approx(4.0)


def test_a_sensor_fault_keys_the_id_as_before(st):
    class Broken:
        def start(self, **_):
            raise OSError("capture gone")
    logs = []
    assert st._closing_id_busy(Broken(), _warm_detector(), lambda ev, **kw: logs.append(ev)) is False
    assert logs == ["closing_id_listen"]
    assert st._closing_id_busy(None, None, lambda *a, **k: None) is False


def test_the_owed_id_keys_while_idle_once_clear_or_at_its_bound_and_drops_on_a_connect(st):
    from types import SimpleNamespace as NS
    quiet, busy = NS(busy=False), NS(busy=True)
    listen, reply = NS(frames=[]), NS(frames=["CONNECT_ACK"])
    idle = lambda det: NS(is_idle=True, busy_detector=det)
    assert st._owed_id_due(None, idle(quiet), listen, 0.0) is None              # nothing owed
    assert st._owed_id_due(100.0, idle(quiet), listen, 50.0) == "key"           # clear: key it
    assert st._owed_id_due(100.0, idle(busy), listen, 50.0) is None             # busy: wait
    assert st._owed_id_due(100.0, idle(busy), listen, 100.0) == "key"           # the 60 s bound passed
    assert st._owed_id_due(100.0, NS(is_idle=False, busy_detector=quiet), reply, 50.0) == "drop"  # a CONNECT first
    assert st._owed_id_due(100.0, idle(quiet), reply, 50.0) is None             # never in front of a reply
