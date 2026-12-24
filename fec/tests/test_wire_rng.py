"""The stack's wire constants come from the frozen tables (W-v5 step B1; `fec/wire_rng.py`).

Numerical against NumPy on this build: a replayed draw equals the generator's, in stream order, also after a miss;
and the deployable -- every selectable rung, every robust control geometry, the detected ACK and the station's own
dry runs -- runs with ``FRACTOR_WIRE_STRICT=1``, so it never generates a wire constant.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

import fec.wire_rng as w


@pytest.fixture
def table(monkeypatch):
    """A private table recorded from a known stream: seed 7, then integers, permutation, choice."""
    with w.recording() as rec:
        g = w.wire_rng(7)
        g.integers(0, 2, 16)
        g.permutation(10)
        g.choice(5, size=3, replace=False)
    monkeypatch.setattr(w, "_TABLE", dict(rec))
    return rec


def test_a_hit_replays_numpys_stream_in_order(table):
    ref = np.random.default_rng(7)
    g = w.wire_rng(7)
    np.testing.assert_array_equal(g.integers(0, 2, 16), ref.integers(0, 2, 16))
    np.testing.assert_array_equal(g.permutation(10), ref.permutation(10))
    np.testing.assert_array_equal(g.choice(5, size=3, replace=False), ref.choice(5, size=3, replace=False))


def test_a_miss_generates_from_the_right_stream_position(table, monkeypatch):
    monkeypatch.delenv("FRACTOR_WIRE_STRICT", raising=False)
    w.MISSES.clear()
    ref = np.random.default_rng(7)
    g = w.wire_rng(7)
    g.integers(0, 2, 16), ref.integers(0, 2, 16)                       # a hit
    np.testing.assert_array_equal(g.integers(0, 9, 4), ref.integers(0, 9, 4))   # not in the table
    assert w.MISSES["7"] == 1


def test_strict_mode_refuses_a_draw_the_table_lacks(table, monkeypatch):
    monkeypatch.setenv("FRACTOR_WIRE_STRICT", "1")
    with pytest.raises(KeyError, match="wire constant not in"):
        w.wire_rng(8).integers(0, 2, 4)


def test_a_returned_table_array_is_a_copy(table):
    a = w.wire_rng(7).integers(0, 2, 16)
    a[:] = 5
    assert set(np.unique(w.wire_rng(7).integers(0, 2, 16))) <= {0, 1}


@pytest.mark.slow
def test_the_deployable_reads_every_wire_constant_from_the_table(monkeypatch):
    """The recorder's workload -- what `scripts/make_wire_constants.py --rng-tables` writes the table from -- replayed
    with misses refused. A failure names the draw: re-record the table after a deliberate waveform change."""
    monkeypatch.setenv("FRACTOR_WIRE_STRICT", "1")
    monkeypatch.setattr(w, "_TABLE", None)
    path = Path(__file__).resolve().parents[2] / "scripts" / "make_wire_constants.py"
    spec = importlib.util.spec_from_file_location("make_wire_constants", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.rng_workload()


def test_two_streams_sharing_a_seed_do_not_share_table_entries(monkeypatch):
    """Rung 0's code and the 4x twins' are both built on seed 7 at different lifts: the second draw of each comes from
    a different stream state though its own arguments match, so the table must key on the stream's history."""
    with w.recording() as rec:
        a = w.wire_rng(7); a.integers(0, 81); a.choice(6, size=3, replace=False)
        b = w.wire_rng(7); b.integers(0, 324); b.choice(6, size=3, replace=False)
    monkeypatch.setattr(w, "_TABLE", dict(rec))
    ref = np.random.default_rng(7); ref.integers(0, 324)
    g = w.wire_rng(7); g.integers(0, 324)
    np.testing.assert_array_equal(g.choice(6, size=3, replace=False), ref.choice(6, size=3, replace=False))
