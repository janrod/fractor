"""A transmitter's carrier drift during a key-down, for the medium (`stack-sim`).

Why (BACKLOG 2p, `docs/reference/prd_doppler_drift_2026-11-21.md`): on the bench the two rigs' carrier moved about
0.05 Hz/s while keyed (`RF-bench` 2026-11-21: +0.04 -> +0.41 Hz across one 7 s burst; 0.085 Hz/s inside a 2 s tone),
and the live Doppler tracker read that as fading. Stack-sim's medium had no carrier offset at all, so the estimator
change's falsifier 3 could not be run on it. This adds one: at each key-on the transmitter starts at ``cfo_hz`` and
moves at ``rate_hz_s`` until key-off.

Method: the real audio's analytic signal from a streaming FIR Hilbert transformer (Parks-McClellan, type III, odd
length, its ``(N - 1) / 2`` delay matched on the real branch), times a unit phasor whose frequency follows the ramp,
real part out. The analytic signal matters: mixing the real signal directly leaves an image that cancels it at 0 Hz
offset (the project's "real mix leaves an image" lesson). The phase is continuous across blocks; a key-on restarts the
ramp and the filter history (the key-down opens on the station's lead silence, so the start transient is silence).
"""
from __future__ import annotations

import numpy as np
from scipy.signal import remez

__all__ = ["KeydownDrift"]


class KeydownDrift:
    """One transmitter's carrier offset and drift, applied block by block to its radiated audio."""

    def __init__(self, fs: float, rate_hz_s: float, cfo_hz: float = 0.0, ntaps: int = 255, edge_hz: float = 150.0):
        if ntaps % 2 == 0:
            raise ValueError("ntaps must be odd (a type III Hilbert transformer)")
        self.fs = float(fs)
        self.rate = float(rate_hz_s)
        self.cfo = float(cfo_hz)
        self.h = remez(ntaps, [edge_hz, self.fs / 2 - edge_hz], [1.0], type="hilbert", fs=self.fs)
        self.delay = (ntaps - 1) // 2
        self._hist = np.zeros(ntaps - 1)
        self._phase = 0.0
        self._t = 0.0           # seconds since this key-on
        self._keyed = False

    def key_on(self) -> None:
        """Restart the ramp and the filter history: a new key-down starts at ``cfo_hz``."""
        self._hist[:] = 0.0
        self._phase = 0.0
        self._t = 0.0
        self._keyed = True

    def key_off(self) -> None:
        self._keyed = False

    def process(self, x: np.ndarray) -> np.ndarray:
        """Shift one block of keyed audio; the output is delayed by ``self.delay`` samples."""
        x = np.asarray(x, dtype=np.float64)
        n = x.size
        xx = np.concatenate([self._hist, x])
        imag = -np.convolve(xx, self.h, mode="valid")           # n samples, delayed; remez's taps convolve to -H{x}
        real = xx[self.h.size - 1 - self.delay: self.h.size - 1 - self.delay + n]
        self._hist = xx[-(self.h.size - 1):]
        t = self._t + np.arange(n) / self.fs
        f = self.cfo + self.rate * t
        ph = self._phase + 2.0 * np.pi * np.cumsum(f) / self.fs
        self._phase = float(ph[-1] % (2.0 * np.pi)) if n else self._phase
        self._t += n / self.fs
        return np.real((real + 1j * imag) * np.exp(1j * ph))
