"""The medium's SNR schedules against their definitions."""
from __future__ import annotations

import json

import numpy as np
import pytest

from stacksim import scenarios


def test_static_and_knots():
    assert scenarios.parse("8")(123.0) == 8.0
    f = scenarios.parse("0:12,60:-6,300:-6,320:12")
    assert [f(0), f(30), f(200), f(310), f(999)] == pytest.approx([12.0, 3.0, -6.0, 3.0, 12.0])


def test_a_wander_has_its_stationary_spread_and_correlation_time():
    f = scenarios.ou(mean=4.0, sigma=4.0, tau=200.0, seed=3)
    t = np.arange(0.0, scenarios.OU_HORIZON_S, 1.0)
    x = np.array([f(v) for v in t])
    assert np.mean(x) == pytest.approx(4.0, abs=0.6)
    assert np.std(x) == pytest.approx(4.0, rel=0.1)
    # The lag-1 coefficient is the exact discretisation's a = exp(-1 s / tau), and is measured to ~0.001 over the
    # horizon; a single correlation at lag tau over ~108 correlation times wanders by ~0.13.
    d = x - x.mean()
    a_hat = float(np.sum(d[1:] * d[:-1]) / np.sum(d[:-1] ** 2))
    assert a_hat == pytest.approx(np.exp(-1.0 / 200.0), abs=0.002)
    assert scenarios.ou(4.0, 4.0, 200.0, seed=3)(777.0) == f(777.0)        # reproducible by seed


def test_a_trace_replays_its_readings_with_offset_speed_and_shift(tmp_path):
    lib = tmp_path / "library.json"
    lib.write_text(json.dumps([{"receiver": "nz", "day": "2026-11-07", "trace": [[0, -5.0], [600, 5.0]]}]))
    f = scenarios.trace("nz@2026-11-07", library=lib)
    assert [f(0), f(300), f(900)] == pytest.approx([-5.0, 0.0, 5.0])
    g = scenarios.trace("nz@2026-11-07", offset=300, speed=2.0, shift=1.0, library=lib)
    assert [g(0), g(150)] == pytest.approx([1.0, 6.0])
    with pytest.raises(ValueError):
        scenarios.trace("nowhere", library=lib)
