"""Owner gate 9 (2026-09-28): every robust rung's preamble is declared against a measurement.

The rule is "the shortest preamble with P(acquire) >= 0.98 at the rung's own declared floor"
(`scripts/run_per_rung_preamble.py`, `docs/bench_results/per_rung_preamble_2026-09-28.md`). These
tests read the committed result files, so a declared preamble that drifts from its evidence -- or
evidence regenerated into a different answer -- turns the suite red instead of going unnoticed.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import run_per_rung_preamble as pre  # noqa: E402
from modem.split_baud import ROBUST_CRAWL_RUNGS  # noqa: E402


@pytest.fixture(scope="module")
def decision():
    if not list(pre.OUT_DIR.glob("sweep*.json")):
        pytest.skip("no committed per-rung preamble results")
    merged = pre.load_merged()
    return merged, pre.decide(merged)


def test_the_rule_picks_what_the_doc_says(decision):
    _m, d = decision
    assert {r: d[r]["rule_pick"] for r in d} == {4: 48, 5: 192, 6: 384, 7: 48, 8: 48, 9: 48}
    # Rung 7 is the one where the two acquisition definitions disagree (a ~3% wrong-place lock
    # at L48 that clears the noise threshold); the timing-truth answer is L96.
    assert d[7]["rule_pick_timing"] == 96 and d[7]["disagree"]
    assert not d[4]["disagree"]


def test_every_shipped_preamble_is_the_rule_pick_or_a_recorded_hold(decision):
    """Rungs 4, 5 and 6 ship the rule's pick. 7/8/9 ship L192 with the shorter pick staged
    for an on-air A/B -- the scorecard's status column records which."""
    _m, d = decision
    assert ROBUST_CRAWL_RUNGS[4]["preamble_len"] == d[4]["rule_pick"] == 48
    assert ROBUST_CRAWL_RUNGS[5]["preamble_len"] == d[5]["rule_pick"] == 192
    # Rung 6 ships the rule's L384 since the owner gate that followed (2026-09-28).
    assert ROBUST_CRAWL_RUNGS[6]["preamble_len"] == d[6]["rule_pick"] == 384
    held = {7, 8, 9}
    for r in held:
        assert ROBUST_CRAWL_RUNGS[r]["preamble_len"] == 192, r


def test_rung16_at_L48_clears_the_bar_on_both_definitions_with_enough_seeds(decision):
    m, _d = decision
    row = m["arms"]["4-L48"]["rows"]["-11"]
    assert row["n"] >= 512
    assert row["p_acq"] >= pre.RULE_P_ACQ and row["p_acq_timing"] >= pre.RULE_P_ACQ
    # ... and its payload still holds the floor's criterion.
    assert row["fer"] <= 0.10


def test_the_shipped_rung18_preamble_is_short_for_its_own_floor(decision):
    """F2 fired: rung 6's own L192 acquires < 0.98 at -20.0 dB, which is why it moved to L384."""
    m, _d = decision
    assert m["arms"]["6-L192"]["rows"]["-20"]["p_acq"] < pre.RULE_P_ACQ
    assert m["arms"]["6-L384"]["rows"]["-20"]["p_acq"] >= pre.RULE_P_ACQ


def test_the_repointed_rung18_floor_is_a_recorded_acquisition_hold(decision):
    """Rung 6 moved to -22.5 dB (P9 re-point, 2026-10-02) behind the same L384 preamble. The
    committed evidence is read at the -20.0 it was swept against; at the new floor's nearest
    measured point L384 sits just UNDER the acquisition bar. Since the owner gate of 2026-10-12 the
    rule is amended -- a preamble also passes when the rung's measured floor, which counts
    acquisition misses, meets FER <= 0.10 -- so rung 6 keeps L384 (`preamble_rule_rerun_2026-10-11.md`).
    This still pins the acquisition figure so a re-sweep has to update this test with it."""
    m, _d = decision
    assert pre.floor_db(6) == -22.5 and pre.swept_floor_db(6) == -20.0
    row = m["arms"]["6-L384"]["rows"]["-22"]
    assert row["n"] >= 128 and 0.95 <= row["p_acq"] < pre.RULE_P_ACQ


def test_the_pairing_never_mixes_seed_sets():
    """A McNemar pair is only formed between arms that saw exactly the same fades."""
    a = {"rung": 99, "preamble_len": 48, "rows": {"-1": {
        "p_acq": 1.0, "p_acq_timing": 1.0, "err_by_seed": [0, 1], "seed_sets": [[0, 2]]}}}
    b = {"rung": 99, "preamble_len": 192, "rows": {"-1": {
        "p_acq": 1.0, "p_acq_timing": 1.0, "err_by_seed": [1, 1, 0], "seed_sets": [[0, 3]]}}}
    orig = pre.floor_db
    try:
        pre.floor_db = lambda r: -1.0
        d = pre.decide({"arms": {"99-L48": a, "99-L192": b}})
    finally:
        pre.floor_db = orig
    assert d[99]["rule_pick"] == 48
    assert d[99]["paired_vs_L192"][48] == {}


def test_a_sweep_at_the_ladder_floor_decides_there():
    """A sweep run with ``--offsets`` at the ladder's measured floor (programme B moved every robust
    floor 0.2-1.3 dB below the design point) has no row at the design floor; ``decide`` reads the
    ladder floor instead of crashing (it raised KeyError on the 2026-10-11 re-run)."""
    fl = pre.ladder_floor_db(4)
    assert fl != pre.swept_floor_db(4)
    key = f"{fl:g}"
    arm = lambda L, p: {"rung": 4, "preamble_len": L, "rows": {key: {
        "p_acq": p, "p_acq_timing": p, "err_by_seed": [0], "seed_sets": [[0, 1]]}}}
    d = pre.decide({"arms": {"4-L48": arm(48, 0.97), "4-L96": arm(96, 0.99),
                             "4-L192": arm(192, 1.0)}})
    assert d[4]["floor_db"] == fl and d[4]["rule_pick"] == 96

