"""Two-node sound-card loopback helpers (radio.soundcard)."""

from __future__ import annotations

import numpy as np
import pytest

from arq.rate_control import DEFAULT_LADDER
from modem.fsk_floor import REF_BW
from radio.hardware import SoundDeviceAudio
from radio.soundcard import (
    NullRig, analyze_tone, clock_offset_ppm, estimate_burst_power, inject_snr4k,
    make_tone, measure_tone_freq,
)


def test_null_rig_is_noop():
    rig = NullRig()
    rig.ptt(True)
    rig.ptt(False)  # must not raise; a cable needs no keying


def test_estimate_burst_power_ignores_silence():
    """Burst power is estimated from the active blocks, not dragged down by gaps."""
    sps = 200
    rng = np.random.default_rng(0)
    burst = rng.standard_normal(10 * sps)  # power ~1
    audio = np.concatenate([np.zeros(8 * sps), burst, np.zeros(8 * sps)])
    est = estimate_burst_power(audio, sps)
    assert 0.7 < est < 1.4  # ~1, not the gap-diluted ~0.38 a plain mean-square gives
    assert est > 2 * np.mean(audio**2)  # much larger than the gap-diluted mean


def test_inject_snr4k_matches_convention():
    """The injected noise variance follows the fs/2 real-audio dB@4kHz convention."""
    fs = 8000.0
    sig = np.ones(4000)  # unit power
    _, nv = inject_snr4k(sig, fs, -10.0, signal_power=1.0, seed=1)
    expected = 1.0 * (fs / 2.0) / (REF_BW * 10 ** (-10.0 / 10))
    assert nv == expected
    # the returned audio actually carries that much noise in a silent tail
    tail, nv2 = inject_snr4k(np.zeros(20000), fs, -10.0, signal_power=1.0, seed=2)
    assert abs(np.var(tail) - nv2) / nv2 < 0.1


def test_analyze_tone_detects_frequency_and_level():
    """A clean tone reads back its frequency, level in dBFS, and a high tone SNR."""
    fs = 8000.0
    tone = make_tone(1200.0, 0.5, fs, amplitude=0.25)  # -12 dBFS
    r = analyze_tone(tone, fs)
    assert abs(r.peak_hz - 1200.0) < 5.0
    assert abs(r.level_dbfs - 20 * np.log10(0.25)) < 1.0
    assert r.tone_snr_db > 30
    assert not r.clipping


def test_analyze_tone_flags_clipping_and_dc():
    """A full-scale tone with a DC offset is flagged clipping; DC doesn't fool it."""
    fs = 8000.0
    tone = make_tone(1000.0, 0.3, fs, amplitude=1.0) + 0.2  # clips, and a DC bias
    r = analyze_tone(tone, fs)
    assert r.clipping
    assert abs(r.peak_hz - 1000.0) < 5.0  # DC removed, tone still found


def test_resample_roundtrip_is_clean():
    """8k -> 48k -> 8k round-trips with only resampling ripple (card-rate handling)."""
    fs = 8000.0
    x = np.sin(2 * np.pi * 300 * np.arange(int(fs)) / fs)
    up = SoundDeviceAudio._resample(x, fs, 48000.0)
    assert up.size == 48000
    down = SoundDeviceAudio._resample(up, 48000.0, fs)
    assert np.max(np.abs(down[500:-500] - x[500:-500])) < 0.01


def test_loopback_decodes_at_deep_snr():
    """End to end: transmit a robust-rung frame (rung 4, floor -11.9 dB@4k), inject channel
    noise at a negative SNR in its regime, decode over the (mock) real-audio path -> bit-exact."""
    from arq.phy import RungLink
    phy = RungLink(4)
    rng = np.random.default_rng(3)
    msg = rng.integers(0, 2, phy.k)
    tx = phy.transmit_burst([msg])
    noisy, _ = inject_snr4k(tx, phy.fs, -6.0, seed=7)
    results, info = phy.receive_burst(noisy, 1)
    assert np.array_equal(results[0].bits, msg)
    assert abs(info.cfo_hz) < 3.0  # acquisition locked


def test_measure_tone_freq_subppm_accuracy():
    # Recover a tone's frequency to << 1 ppm via complex-demod phase slope, so the
    # two-card sample-clock offset (tens of ppm) is measurable on the bench.
    fs = 8000.0
    for true_ppm in (0.0, 50.0, -300.0, 1500.0):
        f = 1500.0 * (1 + true_ppm / 1e6)
        t = np.arange(int(5 * fs)) / fs
        rec = 0.3 * np.sin(2 * np.pi * f * t)
        est = measure_tone_freq(rec, fs, approx_hz=1500.0)
        assert abs(clock_offset_ppm(1500.0, est) - true_ppm) < 1.0


def test_measure_tone_freq_parabolic_fallback():
    # With no approx frequency, the FFT-peak parabolic interpolation still beats bin
    # resolution on a clean tone.
    fs = 8000.0
    t = np.arange(int(2 * fs)) / fs
    rec = 0.3 * np.sin(2 * np.pi * 1234.5 * t)
    assert abs(measure_tone_freq(rec, fs) - 1234.5) < 1.0


def test_clock_offset_ppm_sign_and_zero():
    assert clock_offset_ppm(1500.0, 1500.0) == 0.0
    assert clock_offset_ppm(1000.0, 1000.5) == pytest.approx(500.0)  # +0.5 Hz -> +500 ppm
    assert clock_offset_ppm(0.0, 1000.0) == 0.0  # guard: no divide-by-zero
