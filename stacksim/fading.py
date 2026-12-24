"""Watterson fading in the stack-sim medium, streamed block by block.

`docs/reference/prd_stack_sim_2026-11-08.md` §6 step 4. Each directed path (A to B, B to A) gets its own
continuous Watterson realisation (`channel_sim.watterson`, the CCIR two-path profiles of `channel_sim.profiles`),
advanced every block whether or not anyone is keyed, so a fade runs in real time as a path does: a burst and its
retransmission see consecutive stretches of one fade, not one fade twice nor two unrelated ones.

The audio is real passband. The Watterson model is complex baseband, so a path takes the analytic signal, fades
it, and keeps the real part, as `channel_sim.profiles._watterson_real` does offline. Offline that analytic signal is
`scipy.signal.hilbert` over the whole record; on 10 ms blocks it would put an edge artefact in every block. Here it is
a linear-phase FIR Hilbert transformer run with its state carried across blocks, and the real part delayed by the
filter's group delay to match. The path adds that delay (5.3 ms at 48 kHz) to every key-down equally; it is a
propagation delay, which the stations never see as anything else.

Power is preserved on average (the taps are normalised to unit total power), so the schedule's SNR@4k is the mean
SNR of a faded key-down, as in every `channel_sim` sweep. The fade has its own random stream: turning fading on
leaves the medium's noise realisation unchanged.
"""
from __future__ import annotations

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.signal import lfilter

from channel_sim.profiles import get_profile
from channel_sim.watterson import ChannelProfile, _TapFadeReader

#: The Hilbert transformer: odd length, so its group delay is a whole number of samples. 511 taps at 48 kHz hold
#: the analytic signal's envelope flat to under 1% from 300 Hz up (pinned by a test).
HILBERT_TAPS = 511
HILBERT_KAISER_BETA = 8.0
#: How far ahead each tap's fade is synthesised at once (its buffer extends seamlessly past it).
FADE_HINT_S = 600.0


def hilbert_fir(fs: float, numtaps: int = HILBERT_TAPS) -> np.ndarray:
    """The FIR whose output is the Hilbert transform (cos -> sin), as `scipy.signal.hilbert`'s imaginary part: the
    ideal response 2/(pi n) on odd n, Kaiser-windowed. No iterative design, so it exists at every rate (`remez`
    failed to converge at 4 kHz with fixed transition bands); the sign is pinned by a test, since the conjugate
    analytic signal has the same envelope and mirrors every multipath phase. ``fs`` sets nothing but the band edge
    the window resolves (numtaps / fs of impulse response)."""
    m = (numtaps - 1) // 2
    n = np.arange(-m, m + 1)
    h = np.zeros(numtaps)
    odd = n % 2 != 0
    h[odd] = 2.0 / (np.pi * n[odd])
    return h * np.kaiser(numtaps, HILBERT_KAISER_BETA)


class _CachedTapReader(_TapFadeReader):
    """`_TapFadeReader` for a real-time loop: its spline is local and cached, and its buffer is trimmed.

    The parent rebuilds a cubic spline over the whole low-rate buffer on every `take`, and its buffer grows by a span at
    every extension. Both are fine for a frame and too slow for a hundred 10 ms blocks a second: on `flutter` one
    rebuild took 18 ms, and the medium's clock stalled 0.1 s when it built the fades (stack-sim 2026-11-13, 6 late
    blocks). Here the spline covers a window from `_SPLINE_BACK` samples behind the cursor to `_SPLINE_AHEAD` past
    what the next call needs, rebuilt only when the cursor nears its edge. A cubic spline's influence decays by ~0.27 a
    knot, so the values agree with the whole-buffer spline to 1e-12 (pinned by a test). Each extension drops the
    buffer already read, so the work per block stays bounded however long the session runs."""

    _SPLINE_BACK = 64
    _SPLINE_AHEAD = 4096
    _spline = None
    _lo = 0
    _hi = 0

    def take(self, n: int) -> np.ndarray:
        if self.static:
            return np.full(n, self._const, dtype=complex)
        step = self.f_lo / self.fs
        while self._cursor + n * step + self._xf + 2.0 >= self._buf.size:
            self._extend()
        need = self._cursor + n * step + 2.0
        if self._spline is None or self._cursor < self._lo + 32 or need > self._hi - 32:
            lo = max(0, int(self._cursor) - self._SPLINE_BACK)
            hi = min(self._buf.size, int(need) + self._SPLINE_AHEAD)
            self._spline = CubicSpline(np.arange(lo, hi), self._buf[lo:hi])
            self._lo, self._hi = lo, hi
        idx = self._cursor + np.arange(n) * step
        out = self._spline(idx)
        self._cursor += n * step
        return np.asarray(out, dtype=complex)

    def _extend(self) -> None:
        super()._extend()
        cut = int(self._cursor) - 4 * self._SPLINE_BACK
        if cut > 0:
            self._buf = self._buf[cut:]
            self._cursor -= cut
        self._spline = None


class StreamingFade:
    """One directed path's fading: ``process(block) -> faded block``, real in, real out, state carried."""

    def __init__(self, profile: ChannelProfile | str, fs: float, seed: int):
        self.profile = get_profile(profile) if isinstance(profile, str) else profile
        self.fs = float(fs)
        rng = np.random.default_rng(seed)
        self.h = hilbert_fir(self.fs)
        self.group_delay = (self.h.size - 1) // 2
        self._zi = np.zeros(self.h.size - 1)
        self._real_hold = np.zeros(self.group_delay)
        self.delays = [int(round(t.delay_s * self.fs)) for t in self.profile.taps]
        self._hist = np.zeros(max(self.delays), dtype=complex)
        amps = np.array([10.0 ** (t.gain_db / 20.0) for t in self.profile.taps])
        self.amps = amps / np.sqrt(np.sum(amps ** 2))
        hint = int(FADE_HINT_S * self.fs)
        self.readers = [_CachedTapReader(t, self.fs, hint, rng) for t in self.profile.taps]

    def analytic(self, x: np.ndarray) -> np.ndarray:
        """The analytic signal of the stream, ``group_delay`` samples late, continuous across calls."""
        x = np.asarray(x, dtype=np.float64)
        imag, self._zi = lfilter(self.h, 1.0, x, zi=self._zi)
        both = np.concatenate([self._real_hold, x])
        real, self._real_hold = both[:x.size], both[x.size:]
        return real + 1j * imag

    def process(self, x: np.ndarray) -> np.ndarray:
        n = int(np.asarray(x).size)
        xa = self.analytic(x)
        m = self._hist.size
        ext = np.concatenate([self._hist, xa])
        y = np.zeros(n, dtype=complex)
        for amp, d, rd in zip(self.amps, self.delays, self.readers):
            y += amp * rd.take(n) * ext[m - d:m - d + n]
        if m:
            self._hist = ext[-m:]
        return np.real(y)

    def warm(self) -> None:
        """Build every tap's spline now, outside any real-time loop."""
        for rd in self.readers:
            rd.take(0)


def path_seed(seed: int, tx: str, rx: str) -> int:
    """Each directed path's fade seed: distinct per direction, reproducible from the medium's seed."""
    return int(seed) * 7919 + sum(ord(c) for c in tx) * 31 + sum(ord(c) for c in rx) + 1
