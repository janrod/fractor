"""The payload-pricing harness labels what it ran and keeps its instrument arms out of the matrix.

CLAUDE.md: never trust a harness that has not decoded a known-good input. The known input is the
standing matrix under block pricing, which `run_payload_bit_pricing.run_cell` must reproduce as
`arq.protosim.run_one` does (same record, only the harness's own columns added); and a cell's
``pricing`` label must be what the two stations' controllers actually ran, read off the links.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

import run_payload_bit_pricing as pp  # noqa: E402
from arq import protosim as ps  # noqa: E402


def test_instrument_arms_are_named_uniquely_and_stay_out_of_the_standing_matrix():
    names = [s.name for s in pp.all_scenarios()]
    assert len(names) == len(set(names))
    standing = {s.name for s in ps.default_scenarios()}
    for s in pp.instrument_scenarios():
        assert s.name not in standing
        assert s.pricing == "block" and s.fer_source == "shipped"    # the cell sets both


def test_a_block_cell_is_protosims_own_record_and_a_payload_cell_ran_payload_pricing():
    blk = pp.run_cell(("static+4", "shipped", "block", 3))
    ref = ps.run_one(ps.Scenario.static("static+4", 4.0, payload_bytes=3000), 3)
    assert blk["pricing"] == "block" and blk["fer_source"] == "shipped"
    assert blk["goodput_bits_ran"] == {"initiator": "block", "responder": "block"}
    assert (blk["keydowns"], blk["delivered_bytes"], blk["goodput_bps"]) == (
        ref["keydowns"], ref["delivered_bytes"], ref["goodput_bps"])
    assert sum(blk["initiator_keydowns_by_rung"].values()) == len(ref["rung_history"]["initiator"])
    pay = pp.run_cell(("static+4", "shipped", "payload", 3))
    assert pay["goodput_bits_ran"] == {"initiator": "payload", "responder": "payload"}
    assert pay["pricing"] == "payload"


def test_table_pairs_the_two_pricings_per_scenario_and_source():
    rows = [pp.run_cell(("static+4", "shipped", pr, 5)) for pr in ("block", "payload")]
    out = pp.table(rows)
    assert "paired" in out and "identical outcome" in out
    assert out.count("static+4") == 2
