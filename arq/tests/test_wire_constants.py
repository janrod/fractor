"""The wire constants the stack generates from NumPy streams still equal their frozen tables (T-conf prerequisite).

`scripts/make_wire_constants.py` wrote the tables; this regenerates every one and requires exact equality, so a NumPy
upgrade (whose `Generator` streams are guaranteed only on one build and machine) or an accidental seed change fails
here, by name, before it reaches the air. Regenerate the tables deliberately when a constant is meant to change."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

GOLD = np.load(Path(__file__).resolve().parent / "golden" / "wire_constants.npz")


def _tables():
    spec = importlib.util.spec_from_file_location(
        "make_wire_constants", Path(__file__).resolve().parents[2] / "scripts" / "make_wire_constants.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.tables()


TABLES = _tables()


def test_the_same_tables_exist():
    assert sorted(TABLES) == sorted(GOLD.files)


@pytest.mark.parametrize("name", sorted(GOLD.files))
def test_each_constant_is_unchanged(name):
    assert np.array_equal(TABLES[name], GOLD[name]), f"wire constant {name} changed"


def test_the_preambles_are_real_bpsk():
    for name in GOLD.files:
        if name.endswith("_acq_preamble"):
            assert set(np.unique(GOLD[name])) <= {-1, 1}
