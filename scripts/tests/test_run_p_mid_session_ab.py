"""The P-mid session A/B harness (``scripts/run_p_mid_session_ab.py``) compares like with like.

Its verdicts (S1/S2, M1) rest on two arms that differ in exactly one rung, on the same scenario and
the same seed. If the "without" arm dropped anything else, or the matrix silently missed a protosim
scenario, a win or a loss would be the harness's, not the rung's.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arq import protosim as ps  # noqa: E402
from arq.phy import session_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from scripts import run_p_mid_session_ab as h  # noqa: E402


def test_the_rung_under_test_is_rung_10_found_by_name():
    assert h.new_rung() == 10
    assert DEFAULT_LADDER[10].name.startswith("turbo-bpsk-nr")


def test_the_two_arms_differ_by_exactly_the_new_rung():
    for channel in ("moderate", "good"):
        w = h.scenario(-2.0, 0.5, "with", channel)
        o = h.scenario(-2.0, 0.5, "without", channel)
        assert set(w.rungs) == set(session_rungs())
        assert set(w.rungs) - set(o.rungs) == {10} and set(o.rungs) <= set(w.rungs)
        assert w.surface_channel == o.surface_channel == channel
        assert (w.snr_knots, w.doppler, w.fer_source, w.ack_model) == \
               (o.snr_knots, o.doppler, o.fer_source, o.ack_model)


def test_the_matrix_is_protosims_whole_scenario_set():
    names = [s.name for s in h.matrix_scenarios()]
    every = (ps.default_scenarios() + ps.c1_scenarios() + ps.deep_fade_scenarios()
             + ps.fade_duration_scenarios() + ps.peer_vanishes_scenarios())
    assert names == [s.name for s in every] and len(set(names)) == len(names)
