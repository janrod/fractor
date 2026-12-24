"""The two-Digirig self-test harness logic (scripts/run_digirig_selftest.py).

These verify the harness reports PASS on a good (mock) audio path and — the point of
a self-test — FAIL on each way the real hardware can be broken: a disconnected leg, a
clipping level, and a garbled channel. The PortAudio transport itself is hardware-only
and not covered here; the check/report logic is what these lock down.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import run_digirig_selftest as st  # noqa: E402


@pytest.fixture(scope="module")
def phy():
    return st._phy()


def _clean(tx):
    return 0.5 * np.asarray(tx, float) + 1e-4 * np.random.default_rng(0).standard_normal(len(tx))


def _dead(tx):
    return np.zeros(len(tx))  # disconnected leg — nothing comes back


def _clipped(tx):
    return np.clip(5.0 * np.asarray(tx, float), -1.0, 1.0)  # level way too hot


def test_selftest_passes_on_clean_path(phy):
    results, ok = st.selftest(_clean, _clean, phy, snr4k=-8.0)
    assert ok
    assert all(r["ok"] for r in results)
    assert [r["name"][:1] for r in results] == ["1", "2", "3", "4"]


def test_tone_check_fails_when_disconnected(phy):
    r = st.check_tone(_dead, phy.fs, 1000.0, 0.3, "x")
    assert not r["ok"]  # no tone came back -> wrong peak / no SNR


def test_tone_check_fails_when_clipping(phy):
    r = st.check_tone(_clipped, phy.fs, 1000.0, 0.3, "x")
    assert not r["ok"]  # tone present but the path is clipping


def test_modem_check_fails_on_garbled_channel(phy):
    garble = lambda tx: np.random.default_rng(1).standard_normal(len(tx))  # noqa: E731
    r = st.check_modem(garble, phy, snr4k=-8.0, seed=3, label="x")
    assert not r["ok"]  # pure noise cannot decode


def test_overall_fails_if_any_leg_fails(phy):
    # one good direction, one dead direction -> overall must be False
    _, ok = st.selftest(_clean, _dead, phy, snr4k=-8.0)
    assert not ok
