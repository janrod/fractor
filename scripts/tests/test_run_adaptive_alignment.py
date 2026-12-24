"""`scripts/run_adaptive_alignment.py` — the instrument behind
`docs/bench_results/adaptive_alignment_2026-09-27.md`.

What is pinned: the arms are RECEIVER-ONLY constructor arguments of the deployable's own
`RungLink` (the same emitted audio for every arm), the pairing is on the seed and never on
the arm, the exact McNemar helper is right at its closed-form points, and the shipped arm
is literally `RungLink(rung)` with nothing set.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

_REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def harness():
    spec = importlib.util.spec_from_file_location(
        "_aa", _REPO / "scripts" / "run_adaptive_alignment.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_aa"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_shipped_arm_is_the_pre_gate_receiver_and_every_arm_is_receiver_only(harness):
    """`shipped` here is the receiver the document measured -- the causal fit. Since the
    2026-09-27 owner gate the bare `RungLink` carries the fallback alignment, so the arm names
    the causal fit explicitly."""
    assert harness.ARMS["shipped"] == {"tap_lead_max": 0}
    for arm in harness.ARMS:
        link = harness._link(3, arm, False)
        cfg = link.ota.turbo.cfg
        assert link.ota.cfg.acq_gate == "legacy", arm
        if arm == "shipped":
            assert cfg.tap_lead == 0 and cfg.tap_lead_max == 0
    msg = np.zeros(harness._link(3, "shipped", False).k, dtype=int)
    ref = harness._link(3, "shipped", False).transmit_burst([msg])
    for arm in harness.ARMS:
        assert np.array_equal(ref, harness._link(3, arm, False).transmit_burst([msg])), arm


def test_the_t2_leg_builds_the_stations_own_receiver_at_either_span(harness):
    """`--leg t2 [--taps 12]` must run the fractionally spaced receiver at the shipped 6
    taps or the station's 12, keyed apart in the link cache, transmitting identically."""
    six = harness._link(3, "fallback", True)
    twelve = harness._link(3, "fallback", True, 12)
    assert six.frac_spaced and twelve.frac_spaced and six is not twelve
    assert six.ota.turbo.cfg.n_taps == 6 and twelve.ota.turbo.cfg.n_taps == 12
    assert twelve.ota.turbo.cfg.tap_lead_max == 4 and twelve.ota.turbo.cfg.tap_lead_fallback
    msg = np.zeros(six.k, dtype=int)
    assert np.array_equal(six.transmit_burst([msg]), twelve.transmit_burst([msg]))
    task = harness._tasks((3,), ("awgn",), lambda r: (24.0,), 1, 1, 8.0, True, ("shipped",),
                          chunk=1, n_taps=12)[0]
    assert task[-1] == 12 and task[7] is True


def test_frames_are_paired_on_the_seed_not_the_arm(harness):
    link = harness._link(3, "shipped", False)
    a = harness.make_rx(link, "moderate", 6.0, 8.0, np.random.default_rng((1, 8, 2, 0, 1060)))
    b = harness.make_rx(link, "moderate", 6.0, 8.0, np.random.default_rng((1, 8, 2, 0, 1060)))
    assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])
    c = harness.make_rx(link, "moderate", 6.0, 8.0, np.random.default_rng((1, 8, 2, 1, 1060)))
    assert not np.array_equal(a[1], c[1])


def test_mcnemar_exact_at_closed_form_points(harness):
    assert harness.mcnemar_p(0, 0) == 1.0
    assert harness.mcnemar_p(3, 3) == 1.0
    # one-sided 5/0: P(X<=0 | n=5, p=.5) = 1/32, two-sided 1/16
    assert abs(harness.mcnemar_p(5, 0) - 2 / 32) < 1e-12
    assert harness.mcnemar_p(29, 0) < 1e-7          # the genie ladder's rung-3 pair


def test_aggregate_counts_wins_and_losses_against_the_first_arm(harness):
    arms = ("shipped", "select")
    frames = [
        {"shipped": {"ok": True, "conv": True, "exc": False, "lead": 0, "fb": False},
         "select": {"ok": True, "conv": True, "exc": False, "lead": 0, "fb": False}},
        {"shipped": {"ok": False, "conv": False, "exc": False, "lead": 0, "fb": False},
         "select": {"ok": True, "conv": True, "exc": False, "lead": 2, "fb": False}},
        {"shipped": {"ok": True, "conv": True, "exc": False, "lead": 0, "fb": False},
         "select": {"ok": False, "conv": False, "exc": False, "lead": 2, "fb": False}},
    ]
    cells = harness.aggregate([{"rung": 3, "chan": "moderate", "snr": 4.0, "frames": frames}], arms)
    s = cells[0]["arms"]["select"]
    assert (s["win"], s["lose"], s["decoded"]) == (1, 1, 2)
    assert s["lead_hist"] == [1, 0, 2, 0, 0]
    assert cells[0]["arms"]["shipped"]["win"] == 0 and cells[0]["arms"]["shipped"]["lose"] == 0
