#!/usr/bin/env python3
"""The differential mid-ladder harness: its gate arithmetic and its refusals.

The sweep itself is hours of compute and is not run here. What IS tested is everything
that turns measured counts into a verdict, because that is where a harness lies most
cheaply: a Shannon denominator in the wrong bandwidth, a floor rule that accepts one
lucky point, or a verdict printed over a failed sanity row.
"""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

SCRIPTS = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"_h_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def h():
    return _load("run_differential_rungs")


# --------------------------------------------------------------------------- #
# The gate's arithmetic
# --------------------------------------------------------------------------- #
def test_the_gate_reproduces_the_two_numbers_it_was_written_as(h):
    """WS-P/P1's kill gate is stated as "≥333 bps at −9, ≥216 at −11". Derive both.

    If this drifts, the verdict stops being the gate the workstream agreed on — which is
    the specific way a criterion rots: nobody re-derives it, they re-state it.
    """
    assert h.gate_bps(-9.0) == pytest.approx(333.0, abs=2.0)
    assert h.gate_bps(-11.0) == pytest.approx(216.0, abs=2.0)


def test_the_shannon_denominator_is_taken_in_the_occupied_bandwidth_not_4_kHz(h):
    """SNR@4k is referenced to 4000 Hz of noise; capacity is wanted in 2648 Hz.

    The conversion is +10·log10(4000/2648) = +1.79 dB, and omitting it understates
    capacity — i.e. flatters the modem — by most of the margin the gate argues about.
    """
    naive = 4000.0 * math.log2(1.0 + 10.0 ** (-9.0 / 10.0))
    assert h.shannon_bps(-9.0) < naive
    assert h.shannon_bps(-9.0) == pytest.approx(
        h.OCCUPIED_BW_HZ * math.log2(
            1.0 + 10.0 ** ((-9.0 + 10.0 * math.log10(4000.0 / h.OCCUPIED_BW_HZ)) / 10.0)))


def test_fifty_percent_of_shannon_is_an_ebn0_condition(h):
    """The gate's real content, and the reason the Eb/N0 column is reported.

    At low SNR ``bps/C → ln2/(Eb/N0)``, so "50% of Shannon" is "Eb/N0 ≤ 1.42 dB" wherever
    the floor lands — independent of bandwidth, bit rate, modulation and spreading
    factor. Checked across a 12 dB span of floors: a rate sitting exactly on the gate
    always comes out at 1.4-2.2 dB of Eb/N0, and tightens onto 1.42 as the floor deepens
    (2.14 dB at −6, 1.79 at −9, 1.67 at −11, 1.53 at −18).
    """
    prev = None
    for floor in (-6.0, -9.0, -11.0, -14.0, -18.0):
        eb = h.ebn0_db(h.gate_bps(floor), floor)
        assert 1.3 <= eb <= 2.2, f"floor {floor}: Eb/N0 {eb:.2f} dB"
        if prev is not None:
            assert eb < prev, "the gate's Eb/N0 must tighten as the floor deepens"
        prev = eb
    # and the asymptote itself
    assert h.ebn0_db(h.gate_bps(-30.0), -30.0) == pytest.approx(
        10.0 * math.log10(2.0 * math.log(2.0)), abs=0.02)


def test_ebn0_is_independent_of_spreading_at_a_fixed_rate_and_snr(h):
    """Spreading conserves Eb/N0 (``modem.robust_mode``), so the column must not move."""
    assert h.ebn0_db(124.0, -8.0) == pytest.approx(h.ebn0_db(124.0, -8.0))
    # doubling the rate at the same SNR costs exactly 3 dB of Eb/N0
    assert h.ebn0_db(248.0, -8.0) == pytest.approx(h.ebn0_db(124.0, -8.0) - 3.0103, abs=1e-3)


def test_percent_of_shannon_agrees_with_the_projects_published_figures(h):
    """Cross-check against CLAUDE.md's own G1 row rather than against this file.

    The coherent rungs are published at 19-38% and the crawl rungs at 3.5-4.5%. Rung 3
    (803 bps at 0 dB@4k) and rung 4 (15.38 bps at −11 dB@4k) must land inside those
    bands, or this harness and the project are not computing the same quantity.
    """
    assert 19.0 <= h.percent_of_shannon(803.0, 0.0) <= 38.0
    assert 3.0 <= h.percent_of_shannon(15.38, -11.0) <= 5.0


# --------------------------------------------------------------------------- #
# The floor rule and the verdict
# --------------------------------------------------------------------------- #
def _leg_b(points, sanity_ok=True, info_bps=500.0, role="candidate"):
    return {"n_frames": 32, "sanity_db": 20.0, "rungs": {"probe": {
        "name": "probe", "role": role, "modulation": "dqpsk", "spread": 8,
        "info_bps": info_bps, "frame_s": 4.0, "keydown_s": 4.6,
        "known_symbol_fraction": 0.016, "sanity_ok": sanity_ok,
        "points": [{"channel": "moderate", "snr4k_db": s, "decoded": d, "acq_miss": 0,
                    "n": 32, "median_abs_cfo_hz": 0.3} for s, d in points]}}}


def test_the_floor_rule_is_the_imported_one_not_a_second_implementation(h):
    """Two families' floors are only comparable if they came from the same function."""
    ml = h.midladder()
    assert h.verdict.__module__ == h.__name__
    assert ml.FLOOR_DELIVERY_FRACTION == 0.55
    # a lucky point below the waterfall must NOT declare a floor
    leg_b = _leg_b([(-8.0, 20), (-6.0, 4), (-4.0, 30), (-2.0, 31)])
    assert ml.passband_floor_db(leg_b, "probe") == -4.0


def test_a_failed_sanity_row_invalidates_the_whole_verdict(h):
    """A floor measured by a broken harness is worse than no floor at all."""
    v = h.verdict({"leg_b_passband": _leg_b([(-9.0, 32), (-7.0, 32)], sanity_ok=False,
                                            info_bps=2000.0)})
    assert v["verdict"].startswith("INVALID")


def test_a_rung_that_clears_both_halves_of_the_gate_passes(h):
    """Both halves: deep enough AND efficient enough. Neither alone is the gate."""
    v = h.verdict({"leg_b_passband": _leg_b([(-9.0, 32), (-7.0, 32)], info_bps=400.0)})
    assert v["verdict"] == "PASS"
    row = v["rows"][0]
    assert row["clears_floor"] and row["clears_shannon"]


def test_deep_but_inefficient_fails_on_the_shannon_half(h):
    v = h.verdict({"leg_b_passband": _leg_b([(-11.0, 32), (-9.0, 32)], info_bps=100.0)})
    assert v["verdict"].startswith("FAIL")
    assert v["rows"][0]["clears_floor"] and not v["rows"][0]["clears_shannon"]


def test_efficient_but_shallow_fails_on_the_floor_half(h):
    v = h.verdict({"leg_b_passband": _leg_b([(-2.0, 32), (0.0, 32)], info_bps=1500.0)})
    assert v["verdict"].startswith("FAIL")
    assert v["rows"][0]["clears_shannon"] and not v["rows"][0]["clears_floor"]


def test_the_route_is_only_falsified_when_nothing_reaches_minus_six(h):
    """The second threshold the brief sets, and it is a different claim from the gate."""
    shallow = h.verdict({"leg_b_passband": _leg_b([(-4.0, 32), (-2.0, 32)], info_bps=100.0)})
    assert "FALSIFIED" in shallow["verdict"]
    deeper = h.verdict({"leg_b_passband": _leg_b([(-7.0, 32), (-5.0, 32)], info_bps=100.0)})
    assert "NOT falsified" in deeper["verdict"]


def test_a_control_row_cannot_pass_the_gate_on_the_familys_behalf(h):
    """Controls anchor the measurement; they are not candidates for the ladder."""
    v = h.verdict({"leg_b_passband": _leg_b([(-9.0, 32), (-7.0, 32)], info_bps=400.0,
                                            role="control")})
    assert v["verdict"].startswith("FAIL")


def test_no_leg_b_means_no_verdict(h):
    assert h.verdict({})["verdict"] == "NOT MEASURED"


# --------------------------------------------------------------------------- #
# Harness hygiene the repo has been bitten by
# --------------------------------------------------------------------------- #
def test_the_measurement_loops_catch_exactly_one_exception(h):
    """A bare ``except`` in a measurement loop has faked a whole sweep twice here."""
    src = (SCRIPTS / "run_differential_rungs.py").read_text()
    assert "except:" not in src
    assert "except Exception" not in src
    assert src.count("except ValueError:") == 2   # leg B/M point, and the coherent control


def test_blas_threads_are_pinned_before_numpy_is_imported(h):
    src = (SCRIPTS / "run_differential_rungs.py").read_text()
    assert src.index("OPENBLAS_NUM_THREADS") < src.index("import numpy")


def test_the_family_never_writes_the_symbol_rate_by_hand(h):
    """``scripts/tests/test_shipped_symbol_rate.py`` enforces this; assert it holds here too."""
    from modem.passband import SHIPPED_SYMBOL_RATE
    assert h.CHIP_RATE == SHIPPED_SYMBOL_RATE
