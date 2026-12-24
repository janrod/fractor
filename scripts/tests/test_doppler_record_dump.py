"""The station's Doppler-record dump saves the tracker's exact input and both estimators' answers on it (2p
instrument, 2026-11-21, `docs/bench_results/doppler_power_f4_2026-11-21.md`).

A bench reading the power estimator got wrong (1.07 Hz on a static dummy-load path) can only be traced offline from
the snapshots the tracker held, so the dump must round-trip them bit-exact and re-score to the logged answers."""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np

import scripts.stations.station_v0_03 as station
from modem.doppler import (DopplerTracker, calibrate_power_doppler_hz, estimate_doppler_power_hz,
                           estimate_doppler_spread_hz)


def _faded_frames(n_frames, k, fd_hz, dt, seed):
    """Frames of one Gaussian-spectrum Rayleigh tap (2σ width fd_hz), contiguous in time."""
    rng = np.random.default_rng(seed)
    n = n_frames * k
    w = rng.standard_normal(n + 400) + 1j * rng.standard_normal(n + 400)
    sigma_t = 1.0 / (2 * np.pi * (fd_hz / 2.0))                  # Gaussian ACF of the 2σ-wide spectrum
    tt = np.arange(-200, 201) * dt
    g = np.exp(-tt ** 2 / sigma_t ** 2)
    h = np.convolve(w, g / np.sqrt(np.sum(g ** 2)), mode="valid")[:n] / np.sqrt(2)
    return [h[i * k:(i + 1) * k, None] for i in range(n_frames)]


def test_the_dump_round_trips_the_tracker_input_and_rescores_to_both_answers(tmp_path):
    dt = 0.045
    tr = DopplerTracker()
    frames = []
    for burst in range(2):
        tr.new_burst()
        for f in _faded_frames(8, 40, 0.3, dt, seed=burst):
            tr.update(f, dt)
            frames.append((burst + 1, f))
    out = station._dump_doppler_record(SimpleNamespace(_doppler_tracker=tr), str(tmp_path / "s1"), 1)
    z = np.load(out)
    assert np.array_equal(z["snaps"], np.vstack([f for _, f in frames]))
    assert list(z["burst_of"]) == [b for b, _ in frames] and list(z["frame_len"]) == [40] * 16
    recs = [np.vstack([f for b, f in frames if b == u]) for u in (1, 2)]
    raw = estimate_doppler_power_hz(recs, dt)
    assert float(z["power_raw_hz"]) == raw
    assert float(z["power_hz"]) == calibrate_power_doppler_hz(raw, 40 * 8 * dt) == tr.estimate()
    assert float(z["complex_hz"]) == estimate_doppler_spread_hz(np.vstack(recs), dt)
    assert float(z["dt_s"]) == dt


def test_an_empty_tracker_dumps_nothing(tmp_path):
    assert station._dump_doppler_record(SimpleNamespace(_doppler_tracker=DopplerTracker()), str(tmp_path / "s"), 1) is None
