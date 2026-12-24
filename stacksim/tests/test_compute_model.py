"""Lockstep's compute model (`stacksim/compute_model.py`, harness PRD §9): a decode's modelled cost from its passes
and a machine's per-rung table, and the key-down constant."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from stacksim.compute_model import KEYDOWN_S, ComputeModel

REPO = Path(__file__).resolve().parents[2]


def _model() -> ComputeModel:
    return ComputeModel(costs={3: (0.01, 0.14), 7: (0.23, 0.24)}, machine="test")


def test_a_pass_that_heard_costs_the_known_good_decode_and_a_failed_one_the_worst():
    m = _model()
    # rung 3 failed over 4 slots, then rung 7 heard on 1
    s = m.decode_s([{"rung": 3, "slots": 4}, {"rung": 7, "slots": 1}], heard=True)
    assert s == pytest.approx(4 * 0.14 + 0.23)


def test_a_decode_that_heard_nothing_costs_the_worst_case_on_every_pass():
    m = _model()
    assert m.decode_s([{"rung": 3, "slots": 2}, {"rung": 7, "slots": 1}], heard=False) == pytest.approx(2 * 0.14 + 0.24)


def test_a_pass_with_no_rung_in_the_table_is_counted_not_charged():
    m = _model()
    assert m.decode_s([{"stage": "short_control", "rung": None, "slots": None}, {"rung": 12, "slots": 1}],
                      heard=False) == 0.0
    assert m.uncharged_passes == 2 and m.decodes == 1


def test_every_key_down_costs_the_bench_constant_and_the_summary_adds_up():
    m = _model()
    m.decode_s([{"rung": 3, "slots": 1}], heard=True)
    assert m.keydown() == KEYDOWN_S == pytest.approx(0.081 + 0.003)
    s = m.summary()
    assert s["keydowns"] == 1 and s["charged_s"] == pytest.approx(0.01 + KEYDOWN_S, abs=1e-3)


def test_the_shipped_table_loads_its_known_good_rows():
    path = REPO / "docs" / "bench_results" / "rung_cost_table_2026-11-25_m2pro.json"
    m = ComputeModel.from_table(path)
    rows = [r for r in json.loads(path.read_text())["rows"] if r.get("status") == "ok" and r.get("known_good")]
    assert len(m.costs) == len(rows) == 16 and "Mac-mini" in m.machine
    good, worst = m.costs[3]
    assert 0 < good < worst
