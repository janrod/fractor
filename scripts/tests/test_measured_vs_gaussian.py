"""Cross-layer tests for the measured-vs-Gaussian experiment.

These live here rather than in `channel_sim/tests/` because they need
`modem` — the estimators that say whether the pairing is matched, and the modem
the experiment actually drives. `channel_sim` sits below `modem` in the
one-directional package layering (CLAUDE.md), so its own tests must not reach
upward; these can, because `scripts` sits above everything.

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest scripts/tests/test_measured_vs_gaussian.py -o addopts=
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import numpy as np
import pytest

from channel_sim.measured import DEFAULT_CORPUS, list_processes, measured_and_twin
from modem.carrier_channel import gaussian_shape_residual
from modem.doppler import estimate_doppler_spread_hz
from scripts.run_measured_vs_gaussian import db_gap_at

corpus_only = pytest.mark.skipif(not DEFAULT_CORPUS.exists(),
                                 reason="no measured-fading corpus")


@corpus_only
def test_measured_and_twin_are_matched_in_width_and_power():
    """The pairing's whole purpose, checked end to end on a real process.

    A twin of the wrong width, or one delivering different average power, would
    produce a frame-error difference that had nothing to do with spectrum shape.
    """
    fs = 200.0
    name = max(list_processes(), key=lambda m: m.fades).name
    measured, twin, meta = measured_and_twin(name, fs=fs, seed=4)
    n = int(fs * meta.duration_s * 0.95)
    gm = measured.gains(n)
    gt = twin.apply(np.ones(n, dtype=complex))

    fd_m = estimate_doppler_spread_hz(gm, 1.0 / fs)
    fd_t = estimate_doppler_spread_hz(gt, 1.0 / fs)
    assert fd_m == pytest.approx(fd_t, rel=0.15), "twin width does not match the path"
    pm = float(np.mean(np.abs(gm) ** 2))
    pt = float(np.mean(np.abs(gt) ** 2))
    assert pm == pytest.approx(pt, rel=0.1), "arms deliver different average power"


@corpus_only
def test_the_twin_really_is_gaussian_and_the_measured_arm_is_not():
    """The difference the experiment exists to detect must actually be present."""
    fs = 200.0
    name = max(list_processes(), key=lambda m: m.gaussian_ratio).name
    measured, twin, meta = measured_and_twin(name, fs=fs, seed=6)
    n = int(fs * meta.duration_s * 0.95)
    rm = gaussian_shape_residual(measured.gains(n), 1.0 / fs, band_hz=6.0)["ratio"]
    rt = gaussian_shape_residual(twin.apply(np.ones(n, dtype=complex)),
                                 1.0 / fs, band_hz=6.0)["ratio"]
    assert rm > 2.5, f"measured arm is not notably non-Gaussian ({rm})"
    assert rt < 2.0, f"the twin is not Gaussian ({rt})"


def test_the_db_gap_refuses_to_extrapolate():
    """A grid that does not bracket the target gets None, not a guess."""
    grid = [5.0, 6.0, 7.0]
    assert db_gap_at(grid, [0.5, 0.3, 0.2], [0.5, 0.3, 0.2], target=0.1) is None
    # Bracketed and identical -> zero gap.
    assert db_gap_at(grid, [0.3, 0.1, 0.02], [0.3, 0.1, 0.02], target=0.1) == \
        pytest.approx(0.0, abs=1e-9)


def test_the_db_gap_sign_says_which_arm_is_worse():
    """Positive must mean the measured path needs MORE Es/N0 than the twin,
    i.e. the Gaussian model was optimistic. A sign error here would invert the
    experiment's whole conclusion."""
    grid = [5.0, 6.0, 7.0]
    worse = [0.4, 0.2, 0.1]      # reaches FER 0.1 only at 7 dB
    better = [0.2, 0.1, 0.02]    # reaches it at 6 dB
    assert db_gap_at(grid, worse, better, target=0.1) == pytest.approx(1.0, abs=1e-6)


def test_a_multi_point_grid_runs():
    """Regression for a shadowing bug: the sweep's inner loop rebound `meta`,
    the name holding the PROCESS metadata, to the modem's frame metadata. A
    one-point grid never reached the second iteration, so the fault only appeared
    on a real multi-point run and looked intermittent."""
    from scripts.run_measured_vs_gaussian import main
    if not DEFAULT_CORPUS.exists():
        pytest.skip("no corpus")
    name = list_processes()[0].name
    rc = main(["--blocks", "1", "--grid", "8,10", "--processes", name,
               "--out", "/tmp/_mvg_regression.json"])
    assert rc == 0
