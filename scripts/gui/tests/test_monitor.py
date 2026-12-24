"""Monitor compute-path tests — the DSP the render/analysis timers call, exercised
with synthetic audio so no sound card or browser is needed. The NiceGUI wiring
(timers, widgets) is validated separately by the server-boot smoke.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # repo root for modem/

import monitor as mon_mod  # noqa: E402
import spectro as sp  # noqa: E402


def _feed(mon, hz=1500.0, seconds=1.0, noise=0.02, seed=0):
    rng = np.random.default_rng(seed)
    n = int(mon.fs * seconds)
    t = np.arange(n) / mon.fs
    sig = (0.3 * np.sin(2 * np.pi * hz * t) + noise * rng.standard_normal(n)).astype("float32")
    for i in range(0, n, mon_mod.BLOCK):
        mon.blocks.append(sig[i:i + mon_mod.BLOCK])


def test_drain_produces_columns_and_updates_buffer():
    mon = mon_mod.AudioMonitor()
    _feed(mon)
    cols = mon.drain()
    assert cols > 0
    # the tone lands in its bin in the newest column
    peak_hz = mon.sg.freqs[int(np.argmax(mon.sg.last_column))]
    assert abs(peak_hz - 1500.0) <= 2 * mon.fs / mon.sg.nfft


def test_measured_bw_is_positive_on_signal():
    mon = mon_mod.AudioMonitor()
    _feed(mon)
    mon.drain()
    bw = mon.measured_bw_hz()
    assert bw is not None and bw > 0


def test_symbols_are_finite():
    mon = mon_mod.AudioMonitor()
    _feed(mon)
    mon.drain()
    sym = mon.symbols()
    assert sym.size > 0 and np.all(np.isfinite(sym))


def test_symbols_empty_before_warmup():
    mon = mon_mod.AudioMonitor()
    assert mon.symbols().size == 0            # no audio yet → no scatter, no crash


def test_waterfall_overlay_marks_carrier():
    mon = mon_mod.AudioMonitor()
    svg = mon_mod._waterfall_overlay(mon)
    xc = sp.freq_to_x(mon.pm.carrier_hz, mon.f_lo, mon.f_hi, mon.sg.n_bins)
    assert f'x1="{xc:.1f}"' in svg and "<rect" in svg    # carrier line + occupied band


def test_jpeg_uri_roundtrips():
    mon = mon_mod.AudioMonitor()
    _feed(mon, seconds=0.5)
    mon.drain()
    lut = sp.colormap_lut("turbo")
    ref, span = sp.auto_levels(mon.sg.buf)
    uri = mon_mod._jpeg_uri(sp.waterfall_image(mon.sg.buf, ref, span, lut))
    assert uri.startswith("data:image/jpeg;base64,") and len(uri) > 100
