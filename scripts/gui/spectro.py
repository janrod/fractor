"""Pure DSP for the Monitor view's waterfall + constellation — no NiceGUI here.

Everything is a plain function or a small stateful buffer over numpy, so the
signal path is unit-testable without a browser or a sound card (a synthesized
tone must land in the right frequency bin; the colour map must be monotonic).
The NiceGUI plumbing that pushes these frames lives in ``monitor.py``.

The waterfall is a WSJT-X-style scrolling spectrogram: frequency on X, time on Y,
newest row at the top. Magnitudes are held in dB; the colour mapping is a
reference-level ("zero") + span ("gain") transform, auto-seeded from recent
percentiles the way WSJT-X's sliders work.
"""

from __future__ import annotations

import numpy as np

try:                                    # PIL only needed for the image render helpers
    from PIL import Image
except ImportError:                     # pragma: no cover - tests that need it will skip
    Image = None


# --------------------------------------------------------------------------- #
# Rolling spectrogram
# --------------------------------------------------------------------------- #
class RollingSpectrogram:
    """Accumulates mono audio and maintains a scrolling dB spectrogram buffer.

    ``buf`` is ``(history, n_bins)`` in dB, newest row at index 0. ``push`` tiles
    the input into ``nfft`` Hann-windowed frames advanced by ``hop`` and appends
    one column per frame, so a steady tone paints a horizontal line at its bin.
    Only the ``[f_lo, f_hi]`` slice is kept — the SSB passband plus a margin,
    not the whole Nyquist span.
    """

    def __init__(self, fs: float = 48000.0, nfft: int = 2048, hop: int | None = None,
                 f_lo: float = 0.0, f_hi: float = 4000.0, history: int = 300):
        self.fs = float(fs)
        self.nfft = int(nfft)
        self.hop = int(hop) if hop else int(nfft)     # default: contiguous frames
        freqs = np.fft.rfftfreq(self.nfft, 1.0 / self.fs)
        self.bin_lo = int(np.searchsorted(freqs, f_lo))
        self.bin_hi = int(np.searchsorted(freqs, f_hi))
        self.freqs = freqs[self.bin_lo:self.bin_hi]
        self.n_bins = int(self.freqs.size)
        self.f_lo, self.f_hi = float(f_lo), float(f_hi)
        self.history = int(history)
        self.floor_db = -120.0
        self.buf = np.full((self.history, self.n_bins), self.floor_db, dtype=np.float32)
        self.last_column = np.full(self.n_bins, self.floor_db, dtype=np.float32)
        self._win = np.hanning(self.nfft).astype(np.float32)
        self._acc = np.zeros(0, dtype=np.float32)

    def push(self, block: np.ndarray) -> int:
        """Add a mono audio block; return the number of new columns produced."""
        b = np.asarray(block, dtype=np.float32).ravel()
        self._acc = np.concatenate([self._acc, b])
        n_new = 0
        while self._acc.size >= self.nfft:
            frame = self._acc[:self.nfft] * self._win
            mag = np.abs(np.fft.rfft(frame))[self.bin_lo:self.bin_hi]
            col = (20.0 * np.log10(mag + 1e-9)).astype(np.float32)
            self.buf[1:] = self.buf[:-1]                # scroll down, newest on top
            self.buf[0] = col
            self.last_column = col
            self._acc = self._acc[self.hop:]
            n_new += 1
        return n_new


# --------------------------------------------------------------------------- #
# Colour mapping (reference-level + span, like WSJT-X's Zero/Gain)
# --------------------------------------------------------------------------- #
def auto_levels(mag_db: np.ndarray, p_low: float = 5.0,
                p_high: float = 99.5) -> tuple[float, float]:
    """Seed (ref_db, span_db) from recent-magnitude percentiles: ``p_low`` is the
    noise floor → colour 0, ``p_high`` → colour 1. Span is clamped positive."""
    lo = float(np.percentile(mag_db, p_low))
    hi = float(np.percentile(mag_db, p_high))
    return lo, max(hi - lo, 1.0)


def normalize(mag_db: np.ndarray, ref_db: float, span_db: float) -> np.ndarray:
    """Map dB → [0, 1] with a floor (``ref_db``) and range (``span_db``)."""
    span = span_db if span_db > 0 else 1.0
    return np.clip((mag_db - ref_db) / span, 0.0, 1.0)


#: evo2's waterfall ramps (owner 2026-12-06): noise sits in the card's own surface, signal climbs to the UV
#: yellow-green accent -- graphite to chartreuse in dark, paper to olive in light.
_EVO2_RAMPS = {
    "uv-dark": ((0.0, (22, 27, 33)), (0.35, (44, 54, 64)), (0.65, (120, 150, 40)), (0.85, (208, 245, 49)),
                (1.0, (244, 255, 200))),
    "uv-light": ((0.0, (249, 251, 252)), (0.35, (214, 222, 230)), (0.65, (160, 200, 40)), (0.85, (106, 144, 0)),
                 (1.0, (60, 84, 0))),
}


def colormap_lut(name: str = "turbo") -> np.ndarray:
    """A 256×3 uint8 colour LUT: evo2's own ramps (``uv-dark``, ``uv-light``), else matplotlib's
    (turbo/viridis/gray/…)."""
    if name in _EVO2_RAMPS:
        stops = _EVO2_RAMPS[name]
        x = np.linspace(0.0, 1.0, 256)
        xs = [p for p, _ in stops]
        return np.stack([np.interp(x, xs, [c[i] for _, c in stops]) for i in range(3)], axis=1).astype(np.uint8)
    import matplotlib as mpl                                # lazy: heavy import
    try:
        cmap = mpl.colormaps[name]
    except (KeyError, AttributeError):                      # older mpl / bad name
        cmap = mpl.cm.get_cmap(name)
    return (np.asarray(cmap(np.linspace(0.0, 1.0, 256)))[:, :3] * 255).astype(np.uint8)


def to_rgb(norm: np.ndarray, lut: np.ndarray) -> np.ndarray:
    """Index a colour LUT with a normalized [0,1] array → (..., 3) uint8."""
    idx = np.clip((norm * 255.0).astype(np.int32), 0, 255)
    return lut[idx]


def waterfall_image(buf_db: np.ndarray, ref_db: float, span_db: float,
                    lut: np.ndarray):
    """Colour-map a dB spectrogram buffer to a PIL RGB image (H=time, W=freq)."""
    rgb = to_rgb(normalize(buf_db, ref_db, span_db), lut)
    return Image.fromarray(rgb, "RGB")


# --------------------------------------------------------------------------- #
# Frequency axis (shared by the SVG overlay and click-to-tune)
# --------------------------------------------------------------------------- #
def freq_to_x(hz: float, f_lo: float, f_hi: float, width: float) -> float:
    return (hz - f_lo) / (f_hi - f_lo) * width


def x_to_freq(x: float, f_lo: float, f_hi: float, width: float) -> float:
    return f_lo + (x / width) * (f_hi - f_lo)


# --------------------------------------------------------------------------- #
# Constellation / I/Q scatter (VARA's "quad" display)
# --------------------------------------------------------------------------- #
def constellation_image(iq: np.ndarray, size: int = 200, lut: np.ndarray | None = None,
                        span: float = 1.6):
    """2-D histogram of received symbols → a PIL image (the eye-diagram scatter).

    ``span`` sets the axis half-range in constellation units (unit-energy points
    sit near ±1). Density is log-scaled so a tight cluster and its sparse skirt
    are both visible. ``lut`` colours it (grayscale if None)."""
    z = np.asarray(iq).ravel()
    img = np.zeros((size, size), dtype=np.float64)
    if z.size:
        xs = np.clip(((z.real + span) / (2 * span) * (size - 1)), 0, size - 1).astype(int)
        ys = np.clip(((span - z.imag) / (2 * span) * (size - 1)), 0, size - 1).astype(int)
        np.add.at(img, (ys, xs), 1.0)
    norm = np.log1p(img)
    norm = norm / norm.max() if norm.max() > 0 else norm
    if lut is None:
        rgb = np.repeat((norm * 255).astype(np.uint8)[:, :, None], 3, axis=2)
    else:
        rgb = to_rgb(norm, lut)
    return Image.fromarray(rgb, "RGB")
