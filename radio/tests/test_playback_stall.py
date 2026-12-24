"""A sound card that stops calling back during a key-down (BACKLOG 2af, `prd_output_stall_2026-12-11.md` S1).

On the bench (s450) a screen lock broke the bench-b's coreaudiod stream (AUHAL err 35) under the CW ID's
``sd.play``; sounddevice's ``wait()`` waits on the finished callback with no timeout, so the station blocked for ever.
The play must raise :class:`PlaybackStalled` within its bound instead, and the transaction must still release PTT."""
from __future__ import annotations

import inspect
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from radio import hardware
from radio.hardware import SoundDeviceAudio, run_transaction
from radio.streaming import PlaybackStalled, SoundCardDead


class _Stream:
    def __init__(self):
        self.aborted = 0

    def abort(self, ignore_errors=True):
        self.aborted += 1

    def close(self, ignore_errors=True):
        pass


class _DeadSd:
    """sounddevice's shape (0.5.6): ``play`` leaves a callback context whose ``event`` the finished callback sets and
    ``wait`` waits on with no timeout. A dead card never sets it; the test's ``release`` ends the stub's wait."""

    def __init__(self):
        self.release = threading.Event()
        self.stopped = 0
        self._last_callback = SimpleNamespace(event=threading.Event(), stream=_Stream())

    def play(self, data, rate):
        self.played = (np.asarray(data), rate)

    def rec(self, n, samplerate, channels, dtype):
        return np.zeros((n, 1), dtype="float32")

    def wait(self):
        if not self._last_callback.event.is_set():
            self.release.wait(30.0)
        return None

    def stop(self):
        self.stopped += 1


def _dead_device(monkeypatch, margin_s=0.3):
    monkeypatch.setattr(hardware, "PLAY_STALL_MARGIN_S", margin_s)
    sd = _DeadSd()
    dev = SoundDeviceAudio(device_fs=8000.0)
    dev._sd = lambda: sd                       # type: ignore[method-assign]
    return dev, sd


def _run_bounded(fn, limit_s=8.0):
    """Run ``fn`` in a thread and return (finished, exception); a hang fails fast instead of hanging the suite."""
    box: dict = {}

    def go():
        try:
            fn()
        except BaseException as e:            # noqa: BLE001 -- the test reads it
            box["exc"] = e

    t = threading.Thread(target=go, daemon=True)
    t0 = time.monotonic()
    t.start()
    t.join(limit_s)
    return (not t.is_alive()), box.get("exc"), time.monotonic() - t0


def test_a_play_whose_card_stops_calling_back_raises_within_its_bound(monkeypatch):
    dev, sd = _dead_device(monkeypatch)
    audio = np.zeros(1600)                     # 0.2 s at 8 kHz
    done, exc, took = _run_bounded(lambda: dev.play(audio, 8000.0))
    sd.release.set()
    assert done, "play() blocked past its bound (the s450 hang)"
    assert isinstance(exc, PlaybackStalled) and isinstance(exc, SoundCardDead)
    assert took < 0.2 + 0.3 + 1.0
    assert "stopped calling back" in str(exc)
    time.sleep(0.1)
    assert sd._last_callback.stream.aborted == 1


def test_a_record_whose_card_stops_calling_back_raises_within_its_bound(monkeypatch):
    dev, sd = _dead_device(monkeypatch)
    done, exc, _ = _run_bounded(lambda: dev.record(0.2, 8000.0))
    sd.release.set()
    assert done and isinstance(exc, SoundCardDead)


class _Rig:
    """Records keying; reads back un-keyed, so the release is CONFIRMED."""

    def __init__(self):
        self.keyed = False
        self.calls = []

    def ptt(self, on):
        self.calls.append(bool(on))
        self.keyed = bool(on)

    def get_ptt(self):
        return self.keyed


def test_the_transaction_releases_ptt_when_its_play_stalls(monkeypatch):
    dev, sd = _dead_device(monkeypatch)
    rig = _Rig()
    done, exc, _ = _run_bounded(lambda: run_transaction(np.zeros(1600), 8000.0, rig, dev))
    sd.release.set()
    assert done and isinstance(exc, PlaybackStalled)
    assert rig.calls[0] is True and rig.calls[-1] is False and not rig.keyed


def test_a_clean_play_is_unchanged(monkeypatch):
    monkeypatch.setattr(hardware, "PLAY_STALL_MARGIN_S", 0.3)
    sd = _DeadSd()
    sd._last_callback.event.set()              # the finished callback fired: wait returns at once
    dev = SoundDeviceAudio(device_fs=8000.0)
    dev._sd = lambda: sd                       # type: ignore[method-assign]
    dev.play(np.zeros(80), 8000.0)
    assert sd._last_callback.stream.aborted == 0 and dev.last_play["path"] == "sd.play"


def test_a_stand_in_without_portaudios_callback_keeps_its_own_wait():
    """stack-sim's netsd (and lockstep's virtual clock) never reach the bound: no callback context, no card to die."""
    calls = []
    sd = SimpleNamespace(wait=lambda: calls.append(1))
    hardware._bounded_sd_wait(sd, 0.2, "sd.play", PlaybackStalled)
    assert calls == [1]


def test_the_bound_rests_on_sounddevices_callback_event():
    """A pin: the bound polls ``_last_callback.event``, private to sounddevice. If a release renames it, the bound
    silently becomes the unbounded wait again; this fails first."""
    sounddevice = pytest.importorskip("sounddevice")
    assert hasattr(sounddevice, "_last_callback")
    assert "self.event" in inspect.getsource(sounddevice._CallbackContext.__init__)
    assert "self.event.wait()" in inspect.getsource(sounddevice._CallbackContext.wait)
