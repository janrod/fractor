"""`scripts/run_estimator_bias.py` reproduces a known-good input before it measures anything.

The C3 harness is trusted only because, on AWGN far above each family's floor, the shipped
receiver decodes and the SNR it reports sits on the label (CLAUDE.md: "never trust a measurement
harness that has not decoded a known-good input"). These pin that, plus the summary arithmetic.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_estimator_bias as E  # noqa: E402


@pytest.mark.parametrize("rung, snr", [(3, 20.0), (4, 6.0)])
def test_known_good_input_reads_on_the_label(rung, snr):
    row = E.measure_frame(rung, "awgn", snr, 0)
    assert row["ok"], "a frame far above its floor on AWGN must decode"
    # AWGN has no fade, so the realised SNR is the label to rounding.
    assert abs(row["realised"] - snr) < 0.05
    assert abs(row["reported"] - snr) < 1.0
    if rung >= 4:
        # A decoded split-baud frame reports its in-burst estimate, not the gap estimate.
        assert row["reported"] == row["inburst"]
    else:
        assert row["reported"] == row["gap"] and math.isnan(row["inburst"])


def test_summary_is_median_and_iqr_of_reported_minus_true():
    rows = [{"channel": "awgn", "rung": 8, "snr": 10.0, "ok": ok, "reported": 10.0 + d,
             "realised": 10.0} for d, ok in ((-1.0, True), (0.0, True), (1.0, False),
                                              (2.0, True))]
    rows.append({"channel": "awgn", "rung": 8, "snr": 10.0, "ok": False,
                 "reported": float("nan"), "realised": 10.0})
    (s,) = E.summarise(rows)
    assert s["n"] == 5 and s["decode"] == pytest.approx(0.6) and s["finite"] == pytest.approx(0.8)
    assert s["med_all"] == pytest.approx(0.5)            # median of -1, 0, 1, 2
    assert s["iqr_all"] == pytest.approx(1.5)            # 1.25 - (-0.25)
    assert s["med_ok"] == pytest.approx(0.0)             # decoded only: -1, 0, 2


def test_grid_starts_three_db_below_each_rungs_floor():
    from arq.rate_control import DEFAULT_LADDER
    for rung in E.COHERENT + E.SPLIT_BAUD:
        g = E.grid_for(rung)
        assert g and min(g) >= DEFAULT_LADDER[rung].snr_floor_db - E.BELOW_FLOOR_DB
        assert max(g) == 30.0
