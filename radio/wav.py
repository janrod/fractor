"""Real audio ↔ 16-bit PCM WAV — the sound-card interchange format.

A radio's sound-card interface plays a WAV to transmit and records a WAV to
receive, so a WAV file is the exact hand-off point between the modem and the
hardware. This module is the file end of that: write the modem's float audio to a
mono 16-bit PCM WAV the operating system / a rig-control daemon can play, and read
a recorded WAV back to float audio for the receiver.

Amplitude convention. The modem works in unit-ish-RMS float audio; a WAV is signed
16-bit samples in [-32768, 32767]. ``write_wav`` scales so the **peak** sits at a
configurable fraction of full scale (``peak``, default 0.5 = −6 dBFS) to leave
headroom against clipping in the sound card and SSB modulator, and returns the
scale it used. ``read_wav`` returns float samples in [-1, 1). Absolute amplitude
carries no information — the receiver never knows the transmitter's level, and both
SNR and the soft-decision metrics are scale-invariant to a common gain — so the
normalization is lossless for the link; only the *relative* signal/noise scale,
which the channel sets, matters.

Pure Python stdlib (``wave``): no third-party dependency, so this layer is always
importable even where the DSP stack's optional extras are not.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

__all__ = ["write_wav", "read_wav"]

_FULL_SCALE = 32767.0


def write_wav(path: str | Path, audio: np.ndarray, fs: float, peak: float = 0.5) -> float:
    """Write float ``audio`` to a mono 16-bit PCM WAV at ``fs`` Hz.

    Scales the signal so its peak magnitude maps to ``peak`` of full scale
    (headroom against clipping), clips defensively, and returns the linear scale
    factor applied (float→int16), for callers that want to relate the two.
    """
    audio = np.asarray(audio, dtype=float).ravel()
    if not 0.0 < peak <= 1.0:
        raise ValueError("peak must be in (0, 1]")
    amax = float(np.max(np.abs(audio))) if audio.size else 0.0
    scale = (peak * _FULL_SCALE / amax) if amax > 0.0 else 1.0
    pcm = np.clip(np.round(audio * scale), -_FULL_SCALE - 1, _FULL_SCALE).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(round(fs)))
        w.writeframes(pcm.tobytes())
    return scale


def read_wav(path: str | Path) -> tuple[np.ndarray, float]:
    """Read a mono (or first-channel) 16-bit PCM WAV -> (float audio in [-1,1), fs).

    Raises ``ValueError`` for non-16-bit files (the only width the writer emits and
    the only one a typical rig-control capture uses here).
    """
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("only 16-bit PCM WAV is supported")
        n_ch = w.getnchannels()
        fs = float(w.getframerate())
        raw = w.readframes(w.getnframes())
    samples = np.frombuffer(raw, dtype="<i2").astype(float) / _FULL_SCALE
    if n_ch > 1:  # take the first channel
        samples = samples[::n_ch]
    return samples, fs
