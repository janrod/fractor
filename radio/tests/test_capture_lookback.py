"""A capture can open a window in the past: ``start(lookback_s)`` (continuous receive, 2026-10-06).

`docs/reference/prd_continuous_receive_2026-10-06.md`. A window-scoped receiver lost robust frames
that straddled the boundary between two idle windows, because each capture started empty. The
contract these tests pin: the lookback window holds exactly the most recent pre-start audio, its
clock starts at the lookback granted, the stitched reads are seamless across the start, and
lookback 0 is the old behaviour.
"""

from __future__ import annotations

import numpy as np
import pytest

from radio.hardware import resample_rational
from radio.streaming import MockStreamingCapture, ScriptedEmission
from radio.tests.test_soundcard_streaming import _make, _push


def test_lookback_seeds_the_window_with_the_most_recent_idle_audio():
    cap, sd = _make(8000.0, 8000.0)
    idle = np.arange(4000, dtype=np.float32)          # 0.5 s heard while no window was open
    _push(cap, sd, idle)
    cap.start(lookback_s=0.25)
    assert cap.lookback_s == pytest.approx(0.25)
    assert cap.elapsed_s() == pytest.approx(0.25)
    first = cap.read_new()
    np.testing.assert_array_equal(first, idle[-2000:])
    new = np.full(800, 7.0, dtype=np.float32)
    _push(cap, sd, new)
    np.testing.assert_array_equal(cap.stop(), np.concatenate([idle[-2000:], new]))


def test_lookback_spans_the_previous_window_and_the_gap_after_it():
    """The history is continuous: the end of the last window and the gap are both in it."""
    cap, sd = _make(8000.0, 8000.0)
    cap.start()
    a = np.full(1600, 1.0, dtype=np.float32)
    _push(cap, sd, a)
    cap.read_new()
    cap.stop()
    gap = np.full(400, 2.0, dtype=np.float32)          # decode time between the windows
    _push(cap, sd, gap)
    cap.start(lookback_s=0.1)                          # 800 samples: 400 of `a`, all of `gap`
    np.testing.assert_array_equal(cap.read_new(), np.concatenate([a[-400:], gap]))


def test_lookback_is_clamped_to_the_history_held():
    cap, sd = _make(8000.0, 8000.0)
    _push(cap, sd, np.ones(800, dtype=np.float32))
    cap.start(lookback_s=5.0)
    assert cap.lookback_s == pytest.approx(0.1)
    assert cap.read_new().size == 800


def test_zero_lookback_is_the_old_behaviour():
    cap, sd = _make(8000.0, 8000.0)
    _push(cap, sd, np.full(300, 9.0, dtype=np.float32))
    cap.start(lookback_s=0.0)
    assert cap.elapsed_s() == 0.0 and cap.lookback_s == 0.0
    assert cap.read_new().size == 0


@pytest.mark.parametrize("device_fs,fs", [(48000.0, 8000.0), (48000.0, 4000.0)])
def test_resampled_lookback_window_stitches_to_one_full_record(device_fs, fs):
    """Reads across a lookback start equal one resample of the same device record (1e-12)."""
    cap, sd = _make(fs, device_fs)
    rng = np.random.default_rng(3)
    pre = rng.standard_normal(int(device_fs)).astype(np.float32)      # 1 s of history
    _push(cap, sd, pre)
    look = 0.5
    cap.start(lookback_s=look)
    chunks = [cap.read_new()]
    post = [rng.standard_normal(n).astype(np.float32) for n in (4800, 9600, 2400)]
    for b in post:
        _push(cap, sd, b)
        chunks.append(cap.read_new())
    chunks.append(cap.stop()[sum(c.size for c in chunks):])
    got = np.concatenate(chunks)
    dev = np.concatenate([pre[-int(look * device_fs):]] + post).astype(float)
    want = resample_rational(dev, int(device_fs), fs)
    np.testing.assert_allclose(got, want[:got.size], atol=1e-12)
    assert got.size == want.size


def test_mock_lookback_starts_the_clock_in_its_own_history():
    fs = 1000.0
    audio = np.arange(3000, dtype=float)
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(0.0, audio)],
                               duration_s=3.0, noise_std=0.0)
    cap.start(lookback_s=1.0)
    assert cap.elapsed_s() == pytest.approx(1.0) and cap.lookback_s == pytest.approx(1.0)
    np.testing.assert_array_equal(cap.read_new(), audio[:1000])
