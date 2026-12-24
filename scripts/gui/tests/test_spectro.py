"""Numerical tests for the waterfall/constellation DSP — a plausible-but-wrong
spectrogram is worse than an obvious failure, so these assert against known
values: a synthesized tone must land in its own frequency bin, the colour map
must be monotonic, the level transform must hit its endpoints exactly.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import spectro as sp  # noqa: E402


def _tone(hz, fs=48000.0, n=48000):
    t = np.arange(n) / fs
    return np.sin(2 * np.pi * hz * t).astype(np.float32)


def test_tone_lands_in_its_bin():
    sg = sp.RollingSpectrogram(fs=48000.0, nfft=2048, f_hi=4000.0)
    sg.push(_tone(1500.0))
    peak_hz = sg.freqs[int(np.argmax(sg.last_column))]
    bin_hz = sg.fs / sg.nfft
    assert abs(peak_hz - 1500.0) <= bin_hz          # within one FFT bin


def test_two_tones_resolve_separately():
    sg = sp.RollingSpectrogram(fs=48000.0, nfft=4096, f_hi=4000.0)
    sg.push(_tone(1000.0) + _tone(2500.0))
    col = sg.last_column
    # the two strongest local peaks must sit at ~1000 and ~2500 Hz
    order = np.argsort(col)[::-1]
    top_freqs = sorted(sg.freqs[order[:2]])
    assert abs(top_freqs[0] - 1000.0) <= 2 * sg.fs / sg.nfft
    assert abs(top_freqs[1] - 2500.0) <= 2 * sg.fs / sg.nfft


def test_scroll_newest_on_top():
    sg = sp.RollingSpectrogram(fs=48000.0, nfft=2048, history=8, f_hi=4000.0)
    sg.push(_tone(1500.0, n=2048))                  # one column
    assert np.array_equal(sg.buf[0], sg.last_column)     # row 0 is newest


def test_normalize_hits_endpoints_and_clamps():
    db = np.array([-100.0, -50.0, 0.0])
    out = sp.normalize(db, ref_db=-100.0, span_db=100.0)
    assert out[0] == 0.0 and out[2] == 1.0              # ref→0, ref+span→1
    assert np.all((out >= 0.0) & (out <= 1.0))
    # below ref and above ref+span clamp
    assert sp.normalize(np.array([-200.0]), -100.0, 50.0)[0] == 0.0
    assert sp.normalize(np.array([50.0]), -100.0, 50.0)[0] == 1.0


def test_auto_levels_track_percentiles():
    db = np.linspace(-120.0, -20.0, 1000)
    ref, span = sp.auto_levels(db, p_low=5.0, p_high=99.5)
    assert abs(ref - np.percentile(db, 5.0)) < 1e-6
    assert span > 0


def test_colormap_lut_is_monotonic_luminance():
    lut = sp.colormap_lut("gray")
    lum = lut.astype(float) @ np.array([0.299, 0.587, 0.114])
    assert np.all(np.diff(lum) >= 0)                    # gray ramps up monotonically
    assert lut.shape == (256, 3)


def test_freq_axis_round_trips():
    for hz in (0.0, 1500.0, 3120.0):
        x = sp.freq_to_x(hz, 0.0, 4000.0, 600.0)
        assert abs(sp.x_to_freq(x, 0.0, 4000.0, 600.0) - hz) < 1e-6
    # carrier at 1500 Hz sits at the expected fraction of a 0–4 kHz axis
    assert abs(sp.freq_to_x(1500.0, 0.0, 4000.0, 600.0) - 225.0) < 1e-6


def test_waterfall_image_shape():
    sg = sp.RollingSpectrogram(fs=48000.0, nfft=2048, history=64, f_hi=4000.0)
    sg.push(_tone(1500.0))
    lut = sp.colormap_lut("turbo")
    ref, span = sp.auto_levels(sg.buf)
    img = sp.waterfall_image(sg.buf, ref, span, lut)
    assert img.size == (sg.n_bins, sg.history)         # (width=freq, height=time)


def test_constellation_image_places_points():
    # QPSK: four unit-energy points, one per quadrant → four bright pixels
    pts = np.array([1 + 1j, -1 + 1j, -1 - 1j, 1 - 1j]) / np.sqrt(2)
    img = sp.constellation_image(np.repeat(pts, 50), size=200)
    arr = np.asarray(img).sum(axis=2)
    ys, xs = np.where(arr > arr.max() * 0.5)
    # the bright pixels fall into four distinct quadrants of the square
    quads = {(x < 100, y < 100) for x, y in zip(xs, ys)}
    assert len(quads) == 4
