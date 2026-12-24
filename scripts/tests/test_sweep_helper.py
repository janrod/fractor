"""Tests for the shared sweep plumbing (scripts/_sweep.py).

Engineering review 2026-09-05 R5. The assertion these tests protect is the one
``run_burst_sizing.py`` needed and did not have: a sweep of ``max_burst_frames``
over a 1-frame payload produced an identical goodput at every burst size and its
gate still read "pass". The numerical content here is the *tolerance* — the
todo's proposed ``len(set(values)) > 1`` passes on a column whose arms agree to
15 significant figures, which is why :func:`assert_varies` compares relatively.

Run (from repo root):
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        .venv/bin/python -m pytest scripts/tests/test_sweep_helper.py -q -o addopts=
"""

from __future__ import annotations

import json
import os
import sys

# Ensure the repo root is on the path so the scripts package is importable.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest  # noqa: E402

from scripts._sweep import (  # noqa: E402
    EXIT_GATE_FAIL,
    EXIT_OK,
    EXIT_VACUOUS,
    VacuousSweep,
    assert_varies,
    rule_of_three,
    write_result,
)


def test_assert_varies_raises_on_identical_values():
    """The R5 condition itself: every burst size returned the same goodput."""
    with pytest.raises(VacuousSweep) as exc:
        assert_varies("max_burst_frames", [693.46, 693.46, 693.46, 693.46])
    assert "max_burst_frames" in str(exc.value)
    assert "not reaching the DUT" in str(exc.value)
    # A zero column (nothing delivered at any point) is vacuous too.
    with pytest.raises(VacuousSweep):
        assert_varies("snr4k_db", [0.0, 0.0, 0.0])


def test_assert_varies_raises_on_values_within_rel_tol():
    """Last-bit differences are still a vacuous sweep; ``set()`` would pass them.

    ``693.46`` and its 1-ulp neighbour differ by ~1.1e-13 absolute, 1.6e-16
    relative — the todo's ``len(set(means)) > 1`` form calls that a variation.
    """
    base = 693.46
    nudged = [base, base * (1 + 1e-15), base * (1 - 1e-15), base]
    assert len(set(nudged)) > 1  # the set-based rule would have passed this
    with pytest.raises(VacuousSweep):
        assert_varies("max_burst_frames", nudged)
    # The tolerance is relative, not absolute: a 1e-6 spread on a 1e9 column is
    # still nothing, while the same spread on a 1e-3 column is a real result.
    with pytest.raises(VacuousSweep):
        assert_varies("bps", [1e9, 1e9 + 1e-6], rel_tol=1e-9)
    assert_varies("fer", [1e-3, 1e-3 + 1e-6], rel_tol=1e-9)


def test_assert_varies_passes_on_a_real_spread():
    """A wired knob: the published burst-size goodput column, rungs held fixed."""
    assert_varies("max_burst_frames", [1984.0, 2870.0, 3612.0, 4344.0]) is None
    # Non-finite beside finite is variation: a point that delivered nothing and
    # a point that delivered something did reach the DUT.
    assert_varies("snr4k_db", [float("nan"), 4344.0])
    assert_varies("margin", [float("inf"), 3.1])
    # ...but an all-identical non-finite column is not.
    with pytest.raises(VacuousSweep):
        assert_varies("margin", [float("inf"), float("inf")])
    # A one-point "sweep" cannot show variation.
    with pytest.raises(VacuousSweep):
        assert_varies("max_burst_frames", [4344.0])


def test_write_result_envelope_carries_evidence_and_argv(tmp_path, monkeypatch):
    """Every artefact records its evidence class (top level *and* per row) and
    the exact invocation — a sweep's number is meaningless without its flags."""
    monkeypatch.setattr(sys, "argv", ["scripts/run_deep_floor.py", "--blocks", "4"])
    out = tmp_path / "nested" / "deep_floor.json"
    write_result(
        out,
        {
            "task": "deep floor",
            "rows": [
                {"snr4k_db": -20.0, "fer": 0.06},
                {"snr4k_db": -30.0, "fer": 0.5, "evidence": "RF-bench"},
            ],
        },
        evidence="sim",
    )
    rec = json.loads(out.read_text())
    assert rec["evidence"] == "sim"
    assert rec["argv"] == ["--blocks", "4"]
    assert rec["script"] == "scripts/run_deep_floor.py"
    assert rec["task"] == "deep floor"
    # Stamped on rows that lack one; a row that carries its own keeps it.
    assert rec["rows"][0]["evidence"] == "sim"
    assert rec["rows"][1]["evidence"] == "RF-bench"

    # An unknown class is refused rather than silently written: this is the
    # guard that keeps a simulation from later reading as an on-air result.
    with pytest.raises(ValueError):
        write_result(tmp_path / "x.json", {"rows": []}, evidence="bench")


def test_exit_codes_distinguish_a_failed_gate_from_an_unmeasured_one():
    """1 vs 2 is the point: CI must not read "measured nothing" as "measured a
    failure" (R5 survived a month behind exactly that conflation)."""
    assert (EXIT_OK, EXIT_GATE_FAIL, EXIT_VACUOUS) == (0, 1, 2)


def test_rule_of_three_bounds_a_k_equals_n_row():
    """8/8 with no failures bounds the true failure rate at 3/8 = 0.375, not 0."""
    assert rule_of_three(8) == pytest.approx(0.375)
    assert rule_of_three(28) == pytest.approx(3.0 / 28.0)
    with pytest.raises(ValueError):
        rule_of_three(0)
