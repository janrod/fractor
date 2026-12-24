"""The label-power audit (BACKLOG 2m). Before the fix (2026-12-05) `tx_power` dropped every exact zero, so a frame whose
zero share is z had its label 1/(1-z) above its keyed-span mean (rung 3: 1/16, +0.28 dB); the fix averages over the keyed
span, so the label now equals the span on every rung, and rung 3's estimator window sits within a few hundredths of it
(the window starts 4 symbols past the onset), where it read 0.26 dB under the label before."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from label_power_audit import audit  # noqa: E402


def test_the_label_is_the_keyed_span_mean_on_rungs_with_and_without_interior_zeros():
    for rung in (3, 13):
        a = audit(rung)
        assert abs(a["label_db"] - a["span_db"]) < 0.005, a


def test_rung_3_keeps_its_zero_comb_and_its_estimator_window_now_meets_the_label():
    a = audit(3)
    assert abs(a["zero_share"] - 1 / 16) < 1e-3, a
    assert abs(a["label_db"] - a["window_db"]) < 0.05, a     # was 0.262 dB under the old mask
