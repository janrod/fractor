"""Tests for the HackRF IQ helpers (radio.hackrf_iq)."""

from __future__ import annotations

import numpy as np
import pytest

from radio.hackrf_iq import (
    FULL_SCALE,
    analyze_capture,
    complex_to_iq_bytes,
    iq_bytes_to_complex,
    make_cw_iq,
)


def test_iq_roundtrip_quantizes_but_preserves():
    rng = np.random.default_rng(0)
    z = 0.5 * (rng.standard_normal(1000) + 1j * rng.standard_normal(1000))
    z /= np.max(np.abs(z)) + 1e-9  # into the unit disk
    back = iq_bytes_to_complex(complex_to_iq_bytes(z))
    assert back.size == z.size
    assert np.max(np.abs(back - z)) < 1.5 / FULL_SCALE  # within one quantization step


def test_iq_bytes_are_int8_interleaved():
    raw = complex_to_iq_bytes(np.array([1.0 + 0j, -1.0j]))
    a = np.frombuffer(raw, dtype=np.int8)
    assert a.tolist() == [127, 0, 0, -127]  # I0,Q0,I1,Q1


def test_odd_length_capture_drops_dangling_byte():
    raw = bytes([10, 20, 30])  # 1.5 samples
    z = iq_bytes_to_complex(raw)
    assert z.size == 1


def test_clipping_is_bounded_not_wrapped():
    z = np.array([3.0 + 0j])  # way outside the unit disk
    a = np.frombuffer(complex_to_iq_bytes(z), dtype=np.int8)
    assert a[0] == 127  # clipped to full scale, never wrapped to a small value


def test_make_cw_iq_length_and_range():
    raw = make_cw_iq(1000.0, 0.01, 2_000_000, amplitude=0.25)
    a = np.frombuffer(raw, dtype=np.int8)
    assert a.size == 2 * int(0.01 * 2_000_000)
    assert np.max(np.abs(a)) <= int(round(0.25 * FULL_SCALE)) + 1  # ~quarter scale


def test_analyze_finds_the_tone_offset_and_high_snr():
    fs = 2_000_000
    raw = make_cw_iq(50_000.0, 0.02, fs, amplitude=0.3)
    st = analyze_capture(raw, fs)
    assert st.tone_offset_hz == pytest.approx(50_000.0, abs=fs / (0.02 * fs))  # ~1 bin
    assert st.tone_snr_db > 30.0     # a clean tone stands far above the rest
    assert not st.clipping


def test_analyze_noise_only_has_no_tone():
    rng = np.random.default_rng(1)
    z = 0.1 * (rng.standard_normal(20000) + 1j * rng.standard_normal(20000))
    st = analyze_capture(complex_to_iq_bytes(z), 2_000_000)
    assert st.tone_snr_db < 20.0     # broadband noise: no dominant peak
    assert st.power_dbfs < 0.0       # below full scale


def test_analyze_flags_clipping():
    z = np.ones(1000, dtype=complex)  # full-scale everywhere
    st = analyze_capture(complex_to_iq_bytes(z), 2_000_000)
    assert st.clipping
    assert st.peak_dbfs == pytest.approx(0.0, abs=0.2)


def test_short_capture_is_handled():
    st = analyze_capture(bytes([1, 2]), 2_000_000)  # 1 sample
    assert st.n_samples == 1
