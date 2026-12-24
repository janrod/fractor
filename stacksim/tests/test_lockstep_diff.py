"""The lockstep diff's comparator (`scripts/stacksim/lockstep_diff.py`) and the grid's cell arguments (`score.cell_args`)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "stacksim"))
import lockstep_diff  # noqa: E402
import score  # noqa: E402


def _run(d: Path, keydowns, decisions, goodput=956.7, exact=True) -> Path:
    d.mkdir()
    (d / "summary.json").write_text(json.dumps({"delivered_bit_exact": exact, "delivered_bytes": 3000,
                                                "goodput_to_delivery_bps": goodput}))
    (d / "medium.jsonl").write_text("".join(
        json.dumps({"event": "keydown", "station": s, "t_start": t0, "t_end": t1, "live_samples": n}) + "\n"
        for s, t0, t1, n in keydowns))
    (d / "adaptation.jsonl").write_text("".join(json.dumps(r) + "\n" for r in decisions))
    return d


_KD = [("A", 0.16, 2.58, 116160), ("B", 2.32, 4.70, 114240), ("A", 4.77, 15.25, 503040)]
_DEC = [{"dir": "A>B", "t": 4.8, "rung": 2, "reported_db": 8.57}, {"dir": "B>A", "t": 16.8, "rung": 13}]


def test_two_runs_that_decide_alike_are_identical(tmp_path):
    a, b = _run(tmp_path / "a", _KD, _DEC), _run(tmp_path / "b", _KD, _DEC)
    assert lockstep_diff.compare(a, b) == {"identical": True, "keydowns": 3, "goodput": 956.7}


def test_the_first_differing_key_down_is_named(tmp_path):
    kd_b = [_KD[0], _KD[1], ("A", 4.77, 15.37, 508800)]
    c = lockstep_diff.compare(_run(tmp_path / "a", _KD, _DEC), _run(tmp_path / "b", kd_b, _DEC))
    assert (c["identical"], c["what"], c["index"]) == (False, "keydown", 2)


def test_a_changed_rate_decision_is_named_even_when_the_key_downs_agree(tmp_path):
    dec_b = [_DEC[0], {**_DEC[1], "rung": 12}]
    c = lockstep_diff.compare(_run(tmp_path / "a", _KD, _DEC), _run(tmp_path / "b", _KD, dec_b))
    assert (c["identical"], c["what"], c["index"]) == (False, "decision", 1)


def test_a_decisions_rounded_time_is_not_a_difference(tmp_path):
    """The key-downs carry the timing; a row's 0.1 s time on a block boundary rounds either way (wgn0, 2026-11-26)."""
    dec_b = [_DEC[0], {**_DEC[1], "t": 16.9}]
    assert lockstep_diff.compare(_run(tmp_path / "a", _KD, _DEC), _run(tmp_path / "b", _KD, dec_b))["identical"]


def test_delivery_is_compared_first(tmp_path):
    c = lockstep_diff.compare(_run(tmp_path / "a", _KD, _DEC), _run(tmp_path / "b", _KD, _DEC, goodput=900.0))
    assert (c["identical"], c["what"]) == (False, "goodput_to_delivery_bps")


def test_an_extra_key_down_is_a_difference(tmp_path):
    c = lockstep_diff.compare(_run(tmp_path / "a", _KD, _DEC), _run(tmp_path / "b", _KD + [("B", 16.8, 20.5, 1)], _DEC))
    assert (c["identical"], c["what"]) == (False, "keydown count")


@pytest.mark.parametrize("cell,args", [
    ("wgn20", ["--snr", "18.75"]), ("wgnm2", ["--snr", "-3.25"]), ("wgn0", ["--snr", "-1.25"]),
    ("mpg10", ["--snr", "8.75", "--fading", "good"]), ("mpm15", ["--snr", "13.75", "--fading", "moderate"]),
    ("mpp10", ["--snr", "8.75", "--fading", "poor"]), ("mpg5", ["--snr", "3.75", "--fading", "good"]),
])
def test_a_cells_name_gives_its_channel(cell, args):
    """The names are dB@3k; run.py takes dB@4k, 1.25 dB lower (the values the 2026-11-25/26 grids ran)."""
    assert score.cell_args(cell) == args


def test_every_grid_cell_has_arguments():
    for cell in score.PHASE_C_CELLS:
        assert score.cell_args(cell)[0] == "--snr"
