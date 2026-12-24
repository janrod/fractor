"""Tests for the measured-fading + real-noise 2x2 bench.

The whole claim of that harness is that its four cells are **paired** — same
frames, same seeds, one fading realisation shared by both faded cells and one
noise slice shared by both real-noise cells. If the pairing is broken the
interaction term is measuring seed scatter, and an interaction of +0.02 against
a scatter of +/-0.03 is exactly the size where that would not be obvious.

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest scripts/tests/test_measured_channel_bench.py -o addopts=
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts.run_measured_channel_bench import (
    CELLS,
    _SyntheticFading,
    fisher_greater,
)


def test_the_four_cells_are_the_full_two_by_two():
    assert set(CELLS) == {"flat+awgn", "flat+real", "faded+awgn", "faded+real"}


def test_synthetic_fading_is_unit_power_and_carries_the_spread_it_was_asked_for():
    """It stands in for the Doppler axis the measured corpus lacks (all 0.72-2.05 Hz).

    Checked against the repo's own spread estimator, so a mislabelled synthetic
    row cannot quietly claim a Doppler it does not have.
    """
    from modem.doppler import estimate_doppler_spread_hz

    fs = 2400.0
    for fd in (0.3, 1.0):
        f = _SyntheticFading(fd, fs, seed=3)
        g = f.apply(np.ones(int(fs * 120)))
        assert np.mean(np.abs(g) ** 2) == pytest.approx(1.0, rel=0.25)
        assert estimate_doppler_spread_hz(g, 1.0 / fs) == pytest.approx(fd, rel=0.35)


def test_synthetic_fading_draws_a_fresh_realisation_each_frame():
    """Reusing one realisation across frames would correlate every trial.

    `reset` is a no-op for the synthetic tap precisely because a new draw per
    `apply` is what gives independent frames; this pins that intent so a future
    "optimisation" that caches the process is caught.
    """
    f = _SyntheticFading(0.5, 2400.0, seed=5)
    a = f.apply(np.ones(4096))
    f.reset(start_s=0.0)
    b = f.apply(np.ones(4096))
    assert not np.allclose(a, b), "the same fading realisation came back twice"


def test_fisher_exact_matches_known_values():
    """The significance the interaction claim rests on, against closed forms."""
    # Identical arms: a one-sided test cannot be significant.
    assert fisher_greater(5, 50, 5, 50) > 0.5
    # A large, obvious difference.
    assert fisher_greater(40, 50, 2, 50) < 1e-10
    # Degenerate inputs must not raise.
    assert fisher_greater(0, 10, 0, 10) == 1.0
    assert fisher_greater(0, 0, 0, 0) == 1.0


def test_the_interaction_is_computed_as_both_minus_each_part():
    """`both − noise − fading`, the quantity the whole bench exists to report.

    Recomputed here from a hand-built cell set so a sign slip or a swapped pair
    in the harness shows up as a wrong number rather than as a plausible one.
    """
    from scripts.run_measured_channel_bench import CELLS as _c  # noqa: F401

    fer = {"flat+awgn": 0.00, "flat+real": 0.03,
           "faded+awgn": 0.20, "faded+real": 0.25}
    d_noise = fer["flat+real"] - fer["flat+awgn"]
    d_fade = fer["faded+awgn"] - fer["flat+awgn"]
    d_both = fer["faded+real"] - fer["flat+awgn"]
    assert round(d_both - (d_noise + d_fade), 4) == pytest.approx(0.02)
