"""Tests for the WAV interchange layer."""

from __future__ import annotations

import numpy as np
import pytest

from radio.wav import read_wav, write_wav


def test_roundtrip_preserves_shape_within_quantization(tmp_path):
    rng = np.random.default_rng(0)
    audio = 0.3 * rng.standard_normal(4000)
    p = tmp_path / "x.wav"
    write_wav(p, audio, 48000.0, peak=0.5)
    back, fs = read_wav(p)
    assert fs == 48000.0
    assert back.size == audio.size
    # Waveform recovers up to a common scale (write normalizes) + 16-bit quant.
    scale = np.linalg.norm(back) / np.linalg.norm(audio)
    assert np.max(np.abs(back - scale * audio)) < 1e-3


def test_peak_headroom_respected(tmp_path):
    p = tmp_path / "y.wav"
    audio = np.array([0.0, 2.0, -1.5, 0.7])  # arbitrary scale
    write_wav(p, audio, 8000.0, peak=0.5)
    back, _ = read_wav(p)
    assert np.max(np.abs(back)) == pytest.approx(0.5, abs=1.0 / 32767)


def test_scale_return_maps_float_to_int16(tmp_path):
    p = tmp_path / "z.wav"
    audio = np.array([0.0, 1.0, -1.0, 0.25])
    scale = write_wav(p, audio, 8000.0, peak=0.5)
    # peak 1.0 -> 0.5*32767; the returned scale reproduces that mapping.
    assert scale == pytest.approx(0.5 * 32767, rel=1e-6)


def test_rejects_non_16bit(tmp_path):
    import wave

    p = tmp_path / "w32.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(4)  # 32-bit
        w.setframerate(8000)
        w.writeframes(b"\x00\x00\x00\x00")
    with pytest.raises(ValueError):
        read_wav(p)
