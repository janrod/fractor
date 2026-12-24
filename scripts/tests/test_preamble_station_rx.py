"""`scripts/run_preamble_station_rx.py`: the paired test against its closed form, and one known-good trial."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[1])]

import run_preamble_station_rx as P  # noqa: E402


@pytest.mark.parametrize("a,b,p", [(0, 0, 1.0), (3, 0, 0.125), (20, 0, 2.0 ** -20), (2, 2, 11 / 16),
                                   (0, 5, 1.0)])
def test_one_sided_mcnemar_is_the_binomial_tail(a, b, p):
    assert P.mcnemar_one_sided(a, b) == pytest.approx(p)


def test_every_arm_decodes_a_known_good_frame():
    row = P.trial((9, 10.0, 0))
    assert all(row[f"L{pre}"] == 1 for pre in P.PREAMBLES)
