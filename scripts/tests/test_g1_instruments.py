"""Guards on the BACKLOG N4 instruments: the one-criterion G1 scorer and the M-FSK detection bound.

``scripts/run_g1_scoring.py`` turns a FER curve into a floor and a floor into a % of Shannon;
``scripts/run_g1_mfsk_bound.py`` turns a rung's bits per symbol into a minimum SNR. Every number in
``docs/bench_results/g1_scoring_one_criterion_2026-10-07.md`` and
``docs/bench_results/g1_mfsk_detection_bound_2026-10-07.md`` rests on these, so they are pinned to
closed forms and to values the repo already published.

Evidence class: none -- arithmetic and closed-form assertions.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_g1_mfsk_bound import _draws, esn0_for, mutual_info  # noqa: E402
from run_g1_scoring import crossing_db, pct, score, self_test, snr_for_fraction  # noqa: E402


def test_crossing_is_sustained_and_log_interpolated():
    grid = (0, 2, 4, 6)
    # A lucky cell under 0.10 below a failing one is not the floor.
    s, c = crossing_db(grid, (0.5, 0.05, 0.2, 0.01))
    assert c == "" and 4 < s < 6
    # Log interpolation: 0.2 -> 0.05 crosses 0.10 exactly halfway in log10.
    s, _ = crossing_db((0, 2), (0.2, 0.05))
    assert s == pytest.approx(1.0, abs=1e-9)
    assert crossing_db(grid, (0.05, 0.01, 0.0, 0.0)) == (0.0, "<=")
    assert crossing_db(grid, (1.0, 0.9, 0.5, 0.2)) == (None, "never")


def test_fraction_and_floor_invert_each_other():
    for rate, bw in ((669.4, 2648.0), (56.51, 1219.0), (3.27, 643.1)):
        snr = snr_for_fraction(rate, bw, 0.30)
        assert pct(rate, snr, bw) == pytest.approx(30.0, rel=1e-9)


def test_self_test_reproduces_published_numbers():
    assert self_test() == 0


def test_every_shipped_rung_is_scored_once():
    rows = score("moderate")
    # rungs v4-1 (2026-10-09, P-r1), 4 and 5 (N4: replaced by rungs 11 / 12) retired from selection;
    # rung 14 (P9, the deep data rung) appended 2026-10-14; rung 15 (T-qam, 64-QAM) 2026-10-18
    # rung 1 deleted 2026-12-10 (prd_retire_rung1)
    assert sorted(r["idx"] for r in rows) == [0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]
    assert all(r["floor"] is not None for r in rows)


def test_coherent_bfsk_matches_the_closed_form():
    # Orthogonal coherent BFSK = BPSK at half the Es: I = 0.5 bit at Es/N0 = -2.82 + 3.01 dB.
    got = esn0_for(2, 0.5, "coh", "awgn", _draws(2, 100_000, 1))
    assert got == pytest.approx(0.19, abs=0.12)


def test_mutual_information_is_bounded_and_ordered():
    d = _draws(8, 50_000, 3)
    for e in (-5.0, 5.0, 15.0):
        for ch in ("awgn", "rayleigh"):
            nc, coh = mutual_info(8, e, "nc", ch, d), mutual_info(8, e, "coh", ch, d)
            assert -1e-6 <= nc <= coh + 0.02 <= math.log2(8) + 0.02


# ---- run_g1_ceiling: the fading-channel ceiling (docs/bench_results/g1_ceiling_decomposition_2026-10-22.md)

import numpy as np  # noqa: E402

import run_g1_ceiling as ceil  # noqa: E402


def test_ceiling_on_a_flat_channel_is_the_shannon_minimum():
    rng = np.random.default_rng(0)
    for rate in (344.2, 1746.6, 4628.6):
        s = ceil.ceiling("awgn", 1.0, rate, 2648.0, 16, rng)[0]
        assert s == pytest.approx(ceil.shannon_min(rate, 2648.0), abs=0.02)


def test_ceiling_on_a_static_rayleigh_tap_matches_the_outage_closed_form():
    # P(log2(1 + s|h|^2) < R) = 1 - exp(-(2^R - 1)/s) = 0.1  =>  s = S_sh + 10 log10(-1/ln 0.9).
    rng = np.random.default_rng(5)
    s = ceil.ceiling("rayleigh_static", 1.0, 1746.6, 2648.0, 20000, rng)[0]
    want = ceil.shannon_min(1746.6, 2648.0) + 10 * math.log10(-1 / math.log(0.9))
    assert s == pytest.approx(want, abs=0.25)


def test_a_two_path_fade_costs_less_than_a_flat_one_and_more_than_nothing():
    # Frequency and time diversity put the Watterson ceiling strictly between Shannon and the
    # single static Rayleigh tap; a longer block on the faster channel sits lower still.
    rng = np.random.default_rng(9)
    sh = ceil.shannon_min(1746.6, 2648.0)
    flat = sh + 10 * math.log10(-1 / math.log(0.9))
    good = ceil.ceiling("good", 0.4, 1746.6, 2648.0, 3000, rng)[0]
    mod_long = ceil.ceiling("moderate", 3.0, 1746.6, 2648.0, 3000, rng)[0]
    assert sh < mod_long < good < flat


def test_coded_modulation_tables_obey_their_identities():
    g = ceil._CM_GRID_DB
    q = ceil.cm_table("qpsk", n_mc=100_000)
    b = ceil.cm_table("bpsk", n_mc=100_000)
    two_b = 2 * np.interp(g - 10 * math.log10(2), g, b)
    assert np.max(np.abs(q - two_b)[(g > -15) & (g < 40)]) < 0.03
    assert q[-1] == pytest.approx(2.0, abs=0.01) and b[-1] == pytest.approx(1.0, abs=0.01)
    assert np.all(np.diff(q) > -0.01)                      # monotone up to Monte Carlo noise
    # Below Gaussian everywhere it matters, and close to it at low SNR.
    gauss = np.log2(1 + 10 ** (g / 10))
    assert np.all(q <= gauss + 0.01)
    assert np.interp(-10.0, g, q) == pytest.approx(np.interp(-10.0, g, gauss), rel=0.03)
