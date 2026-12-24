"""Tests for the floor-mode (timing, CFO) spectrogram acquisition."""

from __future__ import annotations

import numpy as np
import pytest
from scipy.signal import hilbert

from modem.fsk_acquisition import FSKAcquirer, make_preamble_pattern
from modem.fsk_floor import NoncoherentFSK


def _setup(m=8):
    fsk = NoncoherentFSK(baud=12.0, fs=2000.0, f0=300.0, tone_spacing=48.0, m=m)
    pattern = make_preamble_pattern(m, 24, seed=1)
    return fsk, pattern, FSKAcquirer(fsk, pattern, cfo_range_hz=60.0, cfo_step_hz=2.5)


def _build(fsk, pattern, lead, cfo, snr4k_db, seed):
    rng = np.random.default_rng(seed)
    pre = fsk._tones[pattern].reshape(-1)
    data = fsk.modulate(rng.integers(0, 2, 300))
    audio = np.sqrt(2.0) * np.real(np.concatenate([pre, data]))
    a = audio if cfo == 0.0 else np.real(
        hilbert(audio) * np.exp(2j * np.pi * cfo * np.arange(audio.size) / fsk.fs))
    a = np.concatenate([np.zeros(lead), a])
    s = float(np.mean(a[np.abs(a) > 1e-9] ** 2))
    nv = s * (fsk.fs / 2.0) / (4000.0 * 10 ** (snr4k_db / 10))
    return a + np.sqrt(nv) * rng.standard_normal(a.size)


def test_pattern_is_valid_indices():
    p = make_preamble_pattern(8, 24)
    assert p.shape == (24,)
    assert p.min() >= 0 and p.max() < 8


def test_recovers_timing_and_cfo_clean():
    fsk, pattern, acq = _setup()
    lead = 1500
    rx = _build(fsk, pattern, lead, cfo=0.0, snr4k_db=+10.0, seed=2)
    r = acq.acquire(hilbert(rx))
    assert abs(r.timing - lead) < fsk.sps  # within a symbol
    assert r.cfo_hz == pytest.approx(0.0, abs=2.0)


@pytest.mark.parametrize("cfo", [23.0, -40.0, 55.0])
def test_recovers_cfo_at_floor_snr(cfo):
    fsk, pattern, acq = _setup()
    rx = _build(fsk, pattern, 1500, cfo=cfo, snr4k_db=-16.0, seed=3)
    r = acq.acquire(hilbert(rx))
    assert r.cfo_hz == pytest.approx(cfo, abs=4.0)
    assert abs(r.timing - 1500) < fsk.sps


# --------------------------------------------------------------------------- #
# Grid-phase invariance (defect fix 2026-09-15, docs/devlog.md). The coarse search
# hops `sps // hop_div` samples, so a real onset sits at an arbitrary phase of that
# grid. Both shipped geometries below must deliver the preamble start to a small
# fraction of a symbol and the CFO to ~1 Hz (the module docstring's own budget) at
# EVERY phase, not only at the phases the old tests' fixed 1500-sample lead hit.
# Truth is constructed: the preamble starts at sample `lead`, the CFO is injected.
# --------------------------------------------------------------------------- #
def _crawl_geometry():
    """Split-baud crawl preamble (rungs 4-6): BFSK f0 300 / 120 Hz, sps 168 at fs 4000,
    L192 -- a drift-free grid (168 = 4*42) whose coarse argmax traded CFO for timing."""
    fsk = NoncoherentFSK(baud=4000.0 / 168, fs=4000.0, f0=300.0, tone_spacing=120.0, m=2)
    pattern = make_preamble_pattern(2, 192, seed=0xF10012)
    return fsk, pattern, FSKAcquirer(fsk, pattern, cfo_range_hz=60.0, cfo_step_hz=2.5)


def _floor_geometry():
    """Floor preamble (rungs v4-9-v4-15): 16-FSK f0 400 / 48 Hz, sps 333 at fs 4000, L96 -- a
    drifting grid (333 != 4*83: one sample per symbol, 96 over the preamble)."""
    fsk = NoncoherentFSK(baud=12.0, fs=4000.0, f0=400.0, tone_spacing=48.0, m=16)
    pattern = make_preamble_pattern(16, 96, seed=0xF10012)
    return fsk, pattern, FSKAcquirer(fsk, pattern, cfo_range_hz=60.0, cfo_step_hz=2.5)


@pytest.mark.parametrize("geometry", [_crawl_geometry, _floor_geometry],
                         ids=["crawl_sps168", "floor_sps333"])
@pytest.mark.parametrize("cfo", [0.0, 8.0, -30.0])
def test_timing_and_cfo_hold_at_every_grid_phase(geometry, cfo):
    """Noise-free: |timing error| <= sps/16 and |CFO error| <= 1 Hz at 8 phases of the hop grid.

    Fails on ca480b5: the crawl geometry read CFO +5..+9 Hz at phases -7..-17 samples (the
    fraction metric buys back straddle energy by shifting CFO), the floor geometry read timing
    +15..+88 samples late (the drifting grid centres the best start ~L/2 samples late)."""
    fsk, pattern, acq = geometry()
    hop = acq.hop
    worst_dt, worst_df = 0, 0.0
    for ph in np.linspace(0, hop - 1, 8).astype(int):
        lead = 20 * hop + int(ph)
        rx = _build(fsk, pattern, lead, cfo=cfo, snr4k_db=200.0, seed=5)
        r = acq.acquire(hilbert(rx))
        worst_dt = max(worst_dt, abs(r.timing - lead))
        worst_df = max(worst_df, abs(r.cfo_hz - cfo))
    assert worst_dt <= fsk.sps // 16, f"timing error {worst_dt} > sps/16 = {fsk.sps // 16}"
    assert worst_df <= 1.0, f"CFO error {worst_df:.2f} Hz > 1 Hz"


def test_crawl_cfo_unbiased_across_phase_at_moderate_snr():
    """0 dB@4k, 12 random grid phases x seeds: the CFO error has |mean| <= 1 Hz.

    Fails on ca480b5: +7..+8 Hz mean at 0 dB@4k (the bias the in-burst N0 work first saw)."""
    fsk, pattern, acq = _crawl_geometry()
    rng = np.random.default_rng(7)
    errs = []
    for seed in range(12):
        lead = 20 * acq.hop + int(rng.integers(0, acq.hop))
        rx = _build(fsk, pattern, lead, cfo=8.0, snr4k_db=0.0, seed=100 + seed)
        errs.append(acq.acquire(hilbert(rx)).cfo_hz - 8.0)
    assert abs(float(np.mean(errs))) <= 1.0, f"mean CFO error {np.mean(errs):+.2f} Hz"


def test_energy_normalization_rejects_a_loud_nonmatching_region():
    # A loud burst of a single (wrong) tone must not out-score the real preamble:
    # the normalized metric scores a *fraction* of energy in the pattern tones.
    fsk, pattern, acq = _setup()
    rx = _build(fsk, pattern, 1500, cfo=0.0, snr4k_db=+6.0, seed=4)
    loud = 5.0 * np.real(np.tile(fsk._tones[0], 30))  # 30 symbols of tone 0, loud
    rx = np.concatenate([rx, loud])
    r = acq.acquire(hilbert(rx))
    assert abs(r.timing - 1500) < fsk.sps  # still locks the preamble, not the loud tone


# =========================================================================== #
# The coherent, coherence-bounded fine-CFO stage (defect fix 2026-09-22).
# =========================================================================== #
def test_fine_cfo_is_opt_in():
    """Default off: the split-baud crawl family arms the stage explicitly."""
    fsk, pattern, acq = _setup()
    assert acq.fine_cfo_baseline_s is None
    assert acq._fine_ref is None


def test_fine_cfo_segments_split_the_preamble_by_the_bound():
    """The bound is a duration, and the geometry it implies is readable, not implicit.

    A 0.75 s bound over a 24-symbol, 12-baud preamble is 9 symbols a segment; a bound
    past the whole preamble is one segment, which is the plain coherent periodogram
    (``a49e119``'s property, carried over from ``OTALink._refine_cfo``).
    """
    fsk, pattern, _ = _setup()
    short = FSKAcquirer(fsk, pattern, fine_cfo_baseline_s=0.75)
    assert short.fine_segments == 3 and short.fine_segment_symbols == 8
    assert short.fine_segment_s == pytest.approx(8 * fsk.sps / fsk.fs, rel=1e-9)
    assert short.fine_resolution_hz == pytest.approx(1.0 / short.fine_segment_s, rel=1e-9)
    whole = FSKAcquirer(fsk, pattern, fine_cfo_baseline_s=99.0)
    assert whole.fine_segments == 1
    assert whole.fine_segment_symbols == pattern.size


@pytest.mark.parametrize("cfo", [0.0, 1.0, -4.0, 11.0, -55.0])
def test_fine_cfo_tracks_where_the_coarse_grid_cannot(cfo):
    """The estimate lands inside half a segment's resolution cell, at every offset.

    The coarse metric integrates one symbol, so its frequency resolution is ~1/T_sym
    (12 Hz here) however fine ``cfo_step_hz`` is made; the fine stage integrates a
    whole segment coherently and is bounded by that segment instead.
    """
    fsk, pattern = _setup()[:2]
    acq = FSKAcquirer(fsk, pattern, cfo_range_hz=60.0, cfo_step_hz=2.5,
                      fine_cfo_baseline_s=0.75)
    audio = _build(fsk, pattern, lead=137, cfo=cfo, snr4k_db=10.0, seed=5)
    res = acq.acquire(hilbert(audio))
    assert abs(res.cfo_hz - cfo) < 0.5 * acq.fine_resolution_hz


def test_fine_cfo_does_not_move_timing_or_the_detection_metric():
    """Same audio, armed and unarmed: timing and ``metric`` are bit-identical.

    Detection is the coarse stage's job and the fix must not trade it for frequency
    accuracy; the fine stage reads the coarse timing and writes only ``cfo_hz``.
    """
    fsk, pattern, plain = _setup()
    armed = FSKAcquirer(fsk, pattern, cfo_range_hz=60.0, cfo_step_hz=2.5,
                        fine_cfo_baseline_s=0.75)
    for seed, cfo in ((7, 0.0), (8, 6.0), (9, -30.0)):
        audio = hilbert(_build(fsk, pattern, lead=201, cfo=cfo, snr4k_db=6.0, seed=seed))
        a, b = armed.acquire(audio), plain.acquire(audio)
        assert a.timing == b.timing
        assert a.metric == b.metric


def test_fine_cfo_refuses_a_frequency_hopped_preamble():
    """Hopping moves the whole tone set per symbol, so the single-bank dechirp
    reference would not be the transmitted preamble. Refuse, do not silently
    estimate against the wrong table."""
    fsk = NoncoherentFSK(baud=12.0, fs=2000.0, f0=300.0, tone_spacing=48.0, m=2,
                         n_hops=4)
    pattern = make_preamble_pattern(2, 24, seed=1)
    with pytest.raises(ValueError, match="frequency-hopped"):
        FSKAcquirer(fsk, pattern, fine_cfo_baseline_s=0.75)
