"""`modem.snr.grown_noise_gap`: the consistency test against its closed forms.

The gap starts in the transmitter's guaranteed lead silence and grows backwards while each window's
in-band power is consistent with the region already accepted. These tests pin the statistic the
threshold is derived from, the false-stop rate on clean noise, and both stop conditions (a tail above,
a quiet stretch below).
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy.signal import butter, sosfilt

from modem.snr import (NOISE_GAP_CONSISTENCY_K, NOISE_GAP_WINDOW_BT, _NOISE_GAP_SETTLE_B,
                       grown_noise_gap, lead_noise_gap)

FS = 48000.0
BAND = (300.0, 2700.0)          # the coherent family's -3 dB band
B = BAND[1] - BAND[0]
LEAD_S = 0.3
GUARD = 40                      # 2 * sps at 2400 baud, fs 48000


def _start_min(band=BAND, fs=FS, guard=GUARD) -> int:
    return guard + int(round(_NOISE_GAP_SETTLE_B / (band[1] - band[0]) * fs))


def _window(band=BAND, fs=FS) -> int:
    return max(int(round(0.05 * fs)), int(round(NOISE_GAP_WINDOW_BT / (band[1] - band[0]) * fs)))


def test_block_power_spread_is_the_closed_form_one_over_bt():
    """var(mean x^2)/P^2 = 1/(B*T) for real Gaussian noise band-limited to B -- the threshold's basis.

    400 independent 50 ms blocks of white noise through the same forward Butterworth-4 bandpass.
    The Butterworth's equivalent noise bandwidth is ~2.6 % wider than B, so the measured relative
    variance sits slightly BELOW 1/(BT); a 25 % band covers that and the variance estimate's own
    sampling spread (sqrt(2/399) ~ 7 %).
    """
    rng = np.random.default_rng(0)
    n = int(0.05 * FS)
    sos = butter(4, [BAND[0] / (FS / 2), BAND[1] / (FS / 2)], btype="band", output="sos")
    x = sosfilt(sos, rng.standard_normal(n * 401))[n:]       # drop the settling block
    q = (x * x).reshape(400, n).mean(axis=1)
    rel_var = float(np.var(q, ddof=1) / np.mean(q) ** 2)
    assert rel_var == pytest.approx(1.0 / (B * n / FS), rel=0.25), rel_var


def test_clean_noise_grows_to_the_recording_start():
    """On noise alone the gap reaches the start; false stops are rare (K = 4, two-sided 6.3e-5/test)."""
    onset = int(4.0 * FS)
    reached = 0
    for seed in range(20):
        audio = np.random.default_rng(seed).standard_normal(onset + int(0.5 * FS))
        s = grown_noise_gap(audio, onset, lead_silence_s=LEAD_S, audio_fs=FS, edge_guard=GUARD,
                            noise_band_hz=BAND)
        assert s.stop == onset - GUARD
        reached += s.start <= _start_min() + _window()
    assert reached >= 19, f"clean noise stopped early on {20 - reached}/20 seeds"


@pytest.mark.parametrize("excess", [0.5, 3.0])
def test_a_prior_tail_above_the_noise_stops_the_growth(excess):
    """A tail whose in-band power exceeds the noise by `excess` never enters the gap.

    Detection needs excess * sqrt(B*T_window) well above K; both levels here are (0.5 * sqrt(100) = 5).
    """
    rng = np.random.default_rng(1)
    tail_end, onset = int(1.0 * FS), int(3.0 * FS)
    audio = rng.standard_normal(onset + int(0.5 * FS))
    t = np.arange(tail_end)
    audio[:tail_end] += np.sqrt(2.0 * excess) * np.cos(2 * np.pi * 1500.0 * t / FS)
    s = grown_noise_gap(audio, onset, lead_silence_s=LEAD_S, audio_fs=FS, edge_guard=GUARD,
                        noise_band_hz=BAND)
    assert s.start >= tail_end, f"gap {s} reaches into the tail ending at {tail_end}"
    assert s.start <= tail_end + _window() + _window() // 4, "and stops within a window of it"


def test_a_quiet_stretch_below_the_noise_stops_the_growth():
    """A receiver-recovery quiet (10 dB below the floor) is not this noise either: symmetric test."""
    rng = np.random.default_rng(2)
    quiet_end, onset = int(1.0 * FS), int(3.0 * FS)
    audio = rng.standard_normal(onset + int(0.5 * FS))
    audio[:quiet_end] *= np.sqrt(0.1)
    s = grown_noise_gap(audio, onset, lead_silence_s=LEAD_S, audio_fs=FS, edge_guard=GUARD,
                        noise_band_hz=BAND)
    assert quiet_end <= s.start <= quiet_end + _window() + _window() // 4, s


def test_no_band_or_no_room_returns_the_guaranteed_reference():
    audio = np.random.default_rng(3).standard_normal(int(2 * FS))
    onset = int(1.5 * FS)
    ref = lead_noise_gap(onset, lead_silence_s=LEAD_S, audio_fs=FS, edge_guard=GUARD)
    assert grown_noise_gap(audio, onset, lead_silence_s=LEAD_S, audio_fs=FS, edge_guard=GUARD,
                           noise_band_hz=None) == ref
    # Reference starts at 500 samples; settling leaves 200 -> 300 samples, under the 500-sample
    # (B*T = 25) minimum window: nothing testable before the lead.
    short = 12500
    assert grown_noise_gap(audio, short, lead_silence_s=LEAD_S, audio_fs=FS, edge_guard=GUARD,
                           noise_band_hz=BAND) == lead_noise_gap(
        short, lead_silence_s=LEAD_S, audio_fs=FS, edge_guard=GUARD)
    assert NOISE_GAP_CONSISTENCY_K == 4.0
