"""The energy tracker measures carrier presence IN THE WAVEFORM'S BAND (`RF-bench` defect, 2026-09-30).

FTX-1F at ATT 12 / RF gain 0.26: only ~20% of its floor energy lay in the signal band, so a rung-3
burst read 1.25x the floor full-band -- under ``on_mult`` = 1.35 -- and the tracker never latched:
every window ran to its ceiling and direction A desynchronised, 0 B in 10/10 runs. In-band the same
burst reads ~2x. Reproduced here with a real rung-3 burst in broadband noise of that shape.
"""
import numpy as np
import pytest

import arq.streaming_rx as srx
from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink

FS = 48000.0


def _capture(seed: int = 3):
    link = AdaptiveLink()
    frames = [Frame(type=FrameType.DATA, session_id=7, seq=i, payload=bytes([i + 1]) * 100,
                    burst_len=8, end_of_turn=(i == 7)) for i in range(8)]
    sig, _ = link.transmit(frames, built_k=link.link(3).k)
    rng = np.random.default_rng(seed)
    lead, tail = int(3.0 * FS), int(3.0 * FS)
    x = np.concatenate([np.zeros(lead), sig, np.zeros(tail)])
    # White (full-band 0-24 kHz) floor: ~12% of it falls in the 2.8 kHz signal band. Scaled so the
    # burst is ~1.2x the floor full-band and well above it in-band -- the bench's measured shape.
    noise = rng.standard_normal(x.size)
    s_rms = np.sqrt(np.mean(sig ** 2))
    noise *= s_rms / 0.66
    return x + noise, lead / FS, (lead + sig.size) / FS


def _fullband_rms(self, buf):
    """The tracker before 2026-09-30: the trailing window's full-band RMS (its switch was deleted 2026-11-21)."""
    trail = buf[-self.rms_samples:]
    return float(np.sqrt(np.mean(trail ** 2))) if trail.size else 0.0


def _track(a, monkeypatch, fullband: bool):
    if fullband:
        monkeypatch.setattr(srx._CarrierTracker, "trailing_rms", _fullband_rms)
    c = srx._CarrierTracker(fs=FS, poll_s=0.1, frame_airtime_s=1.58)
    ups, drops = [], []
    for k in range(1, int(a.size / FS / 0.1)):
        t = k * 0.1
        was = c.on
        c.update(c.trailing_rms(a[:int(t * FS)]), t)
        if c.on and not was:
            ups.append(t)
        if c.dropped:
            drops.append(t)
            c.rearm()
    return ups, drops


def test_full_band_tracker_is_blind_to_a_burst_in_a_wide_floor(monkeypatch):
    a, _, _ = _capture()
    ups, _ = _track(a, monkeypatch, fullband=True)
    assert ups == []


def test_in_band_tracker_latches_at_the_burst_and_drops_at_its_end(monkeypatch):
    a, start, end = _capture()
    ups, drops = _track(a, monkeypatch, fullband=False)
    # The key-down opens with the keying bracket's lead silence (~0.3 s) before any carrier.
    assert ups and start <= ups[0] <= start + 0.6
    assert drops and drops[0] == pytest.approx(end, abs=0.6)


def test_a_capture_that_opens_on_dead_samples_is_not_a_carrier_and_still_latches_on_a_burst(monkeypatch):
    """Stack-sim 2026-11-11 (-6 dB@4k): a CONNECTING capture began with 80-150 ms of exact zeros, the floor seeded at
    half the band's noise, the noise after it read as a carrier that never dropped, and a 3.1 s ceiling ran to 18 s."""
    rng = np.random.default_rng(5)
    noise = rng.standard_normal(int(12.0 * FS)) * 0.077
    dead = noise.copy()
    dead[:3840] = 0.0                                    # the dump's 80 ms: the first poll part zeros, part noise
    ups, _ = _track(dead, monkeypatch, fullband=False)
    assert ups == []                                      # noise after the dead samples is not a carrier
    a, start, end = _capture()
    a[:3840] = 0.0
    ups, drops = _track(a, monkeypatch, fullband=False)
    assert ups and start <= ups[0] <= start + 0.6         # a real burst still latches where it starts
    assert srx._has_dead_run(np.zeros(48)) and not srx._has_dead_run(np.round(rng.standard_normal(48000) * 2.0))
