"""BACKLOG L1-w: `--taps N` warns when N is too wide for some rungs' pilot runs.

Least squares needs a pilot run of 2N - 1 symbols; a rung whose runs are shorter is tracked from
its preamble alone (measured: `docs/bench_results/ladder_floors_2026-10-09.md`)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "stations"))

from arq.phy import selectable_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from station_v0_03 import taps_pilot_warning  # noqa: E402


def test_the_shipped_span_and_unset_are_silent():
    assert taps_pilot_warning(None) is None
    assert taps_pilot_warning(6) is None


def test_the_warning_names_exactly_the_rungs_whose_pilot_runs_are_too_short():
    for n in (7, 12):
        need = 2 * n - 1
        expect = [i for i in sorted(selectable_rungs())
                  if DEFAULT_LADDER[i].turbo_config is not None
                  and DEFAULT_LADDER[i].turbo_config.pilot_len < need]
        msg = taps_pilot_warning(n)
        assert msg and f"needs pilot runs of {need} symbols" in msg
        assert "rungs " + ", ".join(map(str, expect)) + " carry" in msg
    # 12 taps skips every coherent rung's runs (the calm 12-symbol and the dense 20-symbol ones)
    assert all(str(i) in taps_pilot_warning(12) for i in (0, 1, 3, 11, 12))
