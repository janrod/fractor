"""The band display follows the station's capture over its local API (PRD ui_design_system §2.10a step 4)."""
from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "gui"))

import monitor  # noqa: E402


def _station_api():
    spec = importlib.util.spec_from_file_location("station_api_mon", ROOT / "scripts/stations/station_api.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Cap:
    rate, closed = 48000, False

    def __init__(self) -> None:
        self.x = np.zeros(0, dtype=np.float32)

    def history_since(self, cursor, max_n):
        new = min(self.x.size - cursor, max_n)
        return self.x[self.x.size - new:].copy(), self.x.size


def test_the_monitor_receives_the_stations_audio_over_the_api():
    sa = _station_api()
    cap = _Cap()
    api = sa.StationApi(port=0).start()
    tap = sa.AudioTap(api, capture=lambda: cap)
    mon = monitor.AudioMonitor()
    try:
        mon.start_remote(api.port)
        assert mon.running and mon.stream is None          # no sound card opened
        t0 = time.monotonic()
        while api.watchers() == 0 and time.monotonic() - t0 < 5:
            time.sleep(0.05)
        tap.tick()                                          # the first read starts from now
        tone = (0.5 * np.sin(2 * np.pi * 1500 * np.arange(9600) / 48000)).astype(np.float32)
        for _ in range(3):
            cap.x = np.concatenate([cap.x, tone])
            assert tap.tick()
        t0 = time.monotonic()
        while mon.remote_events < 3 and time.monotonic() - t0 < 5:
            time.sleep(0.05)
        assert mon.remote_events == 3
        assert abs(mon.rms - 0.5 / np.sqrt(2)) < 0.01      # the tone's RMS, through 16-bit PCM
        assert mon.drain() > 0                              # spectrogram columns from the station's audio
        col = mon.sg.last_column
        assert abs(mon.sg.freqs[int(np.argmax(col))] - 1500) < 25
    finally:
        mon.stop()
        tap.close()
        api.close()
    assert not mon.running
