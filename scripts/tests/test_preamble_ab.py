"""The WS-P bench A/B harness, pinned before it keys anything.

A harness that has not decoded a known-good input measures nothing (CLAUDE.md standing rule), so
every default key round-trips noiselessly through the same render -> 48 kHz -> decode path the
bench uses. The schedule must alternate arm order repeat by repeat (a drifting bench would
otherwise become an arm effect), and the remote-capture guard must refuse a topology it does not
implement.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import numpy as np
import pytest

BENCH = Path(__file__).resolve().parents[1] / "bench" / "two_station_bench"


@pytest.fixture(scope="module")
def pab():
    sys.path.insert(0, str(BENCH))
    return importlib.import_module("preamble_ab")


def test_schedule_alternates_order_inside_each_pair(pab):
    s = pab.schedule([("7", "7-L96"), ("8", "8-L48")], [0.0, -3.0], 3)
    assert len(s) == 2 * 3 * 2 * 2
    rep0 = [k for si, db, rep, k in s if si == 0 and rep == 0]
    rep1 = [k for si, db, rep, k in s if si == 0 and rep == 1]
    assert rep0 == ["7", "7-L96", "8", "8-L48"]
    assert rep1 == ["7-L96", "7", "8-L48", "8"]
    # every arm keyed equally often at every step
    for si in (0, 1):
        ks = [k for i, _, _, k in s if i == si]
        assert {k: ks.count(k) for k in set(ks)} == {"7": 3, "7-L96": 3, "8": 3, "8-L48": 3}


def test_pairs_parse_and_refuse_a_malformed_item(pab):
    assert pab.parse_pairs("6:p9-L384, 7:7-L96") == [("6", "p9-L384"), ("7", "7-L96")]
    with pytest.raises(SystemExit):
        pab.parse_pairs("6")


@pytest.mark.parametrize("key", ["7", "7-L96", "8", "8-L48", "9", "9-L48"])
def test_every_short_key_round_trips_noiselessly_through_the_bench_path(pab, key):
    sig, bits, link = pab.render(key, 3)
    pad = np.zeros(int(1.5 * pab.FS))
    d = pab.decode(link, np.concatenate([pad, 0.2 * sig / np.max(np.abs(sig)), pad]), bits)
    assert d["ok"], key


@pytest.mark.slow
@pytest.mark.parametrize("key", ["6", "p9-L384"])
def test_the_long_keys_round_trip_too(pab, key):
    sig, bits, link = pab.render(key, 3)
    pad = np.zeros(int(1.5 * pab.FS))
    assert pab.decode(link, np.concatenate([pad, 0.2 * sig / np.max(np.abs(sig)), pad]), bits)["ok"]


def test_payloads_differ_between_keys_and_indices(pab):
    _, a, _ = pab.render("7", 0)
    _, b, _ = pab.render("7-L96", 0)
    _, c, _ = pab.render("7", 1)
    assert not np.array_equal(a, b) and not np.array_equal(a, c)


def test_remote_capture_refuses_a_local_receiver(monkeypatch):
    sys.path.insert(0, str(BENCH))
    monkeypatch.delenv("REMOTE_FTX1F", raising=False)
    br = importlib.import_module("bench_rigs")
    importlib.reload(br)
    with pytest.raises(SystemExit, match="REMOTE receiver"):
        br.keyed_remote_capture(br.Rig("ic7300"), br.Rig("ftx1f"), np.zeros(10), "/tmp/x")


def test_a_coherent_key_decodes_without_the_robust_timing_search(pab):
    """`decode(..., timing_search=True)` must not touch a coherent rung (it has no such setting):
    it crashed the 2026-10-02 calibration on rungs 3/13."""
    sig, bits, link = pab.render("3", 2)
    pad = np.zeros(int(1.5 * pab.FS))
    y = np.concatenate([pad, 0.2 * sig / np.max(np.abs(sig)), pad])
    assert pab.decode(link, y, bits, timing_search=True)["ok"]
