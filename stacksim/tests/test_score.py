"""The one stack-sim scorer (`prd_harnesses_2026-11-25.md` §7, falsifiers 1 and 3): validity is the run's, a void run is
listed and never scored, and a summary written before the validity fields is judged from its own fields."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.stacksim.score import load_run, run_validity, score_grid  # noqa: E402


def _run(grid: Path, tag: str, *, bps: float, late: int = 0, under: int = 0, keydowns: int = 9, exact: bool = True,
         runner_verdict: bool | None = None, cpu: float = 1.0, audio: float = 10.0, overlaps=()) -> None:
    d = grid / tag
    d.mkdir(parents=True)
    s = {"delivered_bit_exact": exact, "goodput_to_delivery_bps": bps, "late_blocks": late, "tx_underruns": under,
         "keydowns": keydowns, "collisions": [{"overlap_s": o} for o in overlaps]}
    if runner_verdict is not None:
        s["valid"], s["void_reasons"] = run_validity(s)
    (d / "summary.json").write_text(json.dumps(s))
    rx = {"event": "rx", "window_open_mono": 0.0, "window_close_mono": audio, "rx_cpu_s": cpu, "heard": ["DATA"],
          "listen_s": audio}
    (d / "A.jsonl").write_text(json.dumps(rx) + "\n")


@pytest.mark.parametrize("field, value, reason", [("late", 3, "late_blocks=3"), ("under", 2, "tx_underruns=2"),
                                                  ("keydowns", 0, "no key-down")])
def test_each_void_reason_voids_a_run(tmp_path, field, value, reason):
    _run(tmp_path, "N_wgn20_s1", bps=1000.0)
    _run(tmp_path, "P_wgn20_s1", bps=900.0, **{field: value})
    g = score_grid(tmp_path, "P", "N")
    assert g.pairs == 0, "a void run was scored"
    assert g.voids["P"] == [("P_wgn20_s1", [reason])]
    assert g.missing == [("wgn20_s1", True, False)]


def test_a_valid_pair_is_scored_and_a_void_reference_voids_the_pair(tmp_path):
    _run(tmp_path, "N_wgn20_s1", bps=1000.0, cpu=2.0)
    _run(tmp_path, "P_wgn20_s1", bps=900.0, cpu=1.0, overlaps=(0.3, 1.5))
    _run(tmp_path, "N_mpg10_s1", bps=1000.0, late=1)
    _run(tmp_path, "P_mpg10_s1", bps=1100.0)
    g = score_grid(tmp_path, "P", "N")
    assert g.ratios["wgn20"] == [0.9] and g.cpu["wgn20"] == [pytest.approx(0.5)]
    assert g.overlaps == [("wgn20_s1", 1.5)]
    assert "mpg10" not in g.ratios and g.missing == [("mpg10_s1", False, True)]
    assert g.geomean() == pytest.approx(0.9)


def test_the_runners_verdict_and_an_old_summary_agree(tmp_path):
    """Falsifier 3: a summary from before the validity fields is judged from its fields, never assumed valid."""
    _run(tmp_path, "N_a_s1", bps=1.0, late=2, runner_verdict=True)
    _run(tmp_path, "N_b_s1", bps=1.0, late=2)
    new, old = load_run(tmp_path / "N_a_s1"), load_run(tmp_path / "N_b_s1")
    assert "valid" in new.summary and "valid" not in old.summary
    assert (new.valid, new.void_reasons) == (old.valid, old.void_reasons) == (False, ["late_blocks=2"])


def test_the_runner_writes_the_verdict():
    """The runner stamps every summary with the scorer's own verdict, so the two cannot disagree."""
    src = (Path(__file__).resolve().parents[2] / "scripts" / "stacksim" / "run.py").read_text()
    assert 'rec["valid"], rec["void_reasons"] = run_validity(' in src


def test_a_drivers_renamed_void_retries_are_counted_not_scored(tmp_path):
    _run(tmp_path, "N_wgn20_s1", bps=1000.0)
    _run(tmp_path, "P_wgn20_s1", bps=900.0)
    _run(tmp_path, "P_wgn20_s1.void1", bps=50.0, late=9)
    g = score_grid(tmp_path, "P", "N")
    assert g.pairs == 1 and g.ratios["wgn20"] == [0.9] and g.void_retries["P"] == 1
