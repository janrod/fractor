"""A held station frees each finished session's link stack between sessions (2026-12-14).

The link stack is cyclic by design (the link hands its rungs bound methods of itself, the turn session a bound method
of the link, and the link's ``pre_receive`` closes over the turn session), so reference counting never frees a finished
session's ~19 MB of rung arrays; CPython's cyclic collector runs on object counts, and a `--serve` responder climbed
~15 MB a session between full collections, 0.64-1.32 GB over 80 sessions on the mini
(`docs/bench_results/session_gc_rigctld_loopback_2026-12-14.md`). ``run_held`` collects before it
builds the next session's link.
"""
from __future__ import annotations

import argparse
import gc
import importlib.util
import weakref
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"
CALL = "JA1CALL"


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("station_v0_03_session_gc", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _args():
    return argparse.Namespace(role="initiator", message="X" * 40, pinned=True, no_chase=False,
                              t2=False, acq_gate=None, acq_gate_audit=0,
                              robust_establish=False, allow_cross_fs=False, session_id=42,
                              callsign=CALL, max_burst=1, doppler=0.1)


def test_a_finished_sessions_link_outlives_its_references_and_the_boundary_collection_frees_it(st):
    link, sess = st.build(_args())
    ref = weakref.ref(link)
    gc.disable()
    try:
        del link, sess
        assert ref() is not None, ("the link stack is no longer cyclic: refcounting frees it, so the collection "
                                   "between sessions may no longer be needed")
        collected, seconds = st._collect_finished_session()
        assert ref() is None
        assert collected > 0 and seconds >= 0.0
    finally:
        gc.enable()


def test_run_held_collects_before_it_builds_the_next_session(st, monkeypatch):
    calls: list[str] = []

    class _Built(Exception):
        pass

    def collect():
        calls.append("collect")
        return 0, 0.0

    def build(args):
        calls.append("build")
        raise _Built

    monkeypatch.setattr(st, "_collect_finished_session", collect)
    monkeypatch.setattr(st, "build", build)
    held = SimpleNamespace(sid=SimpleNamespace(callsign=CALL))
    with pytest.raises(_Built):
        st.run_held(held, SimpleNamespace(callsign=CALL), [], n=2)
    assert calls == ["collect", "build"]
