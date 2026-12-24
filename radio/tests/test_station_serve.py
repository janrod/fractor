"""serve()/live() lifecycle for the v0.03 deployable — the T2 audio-death regression.

The 2026-08-29 review found (and reproduced) that ``serve()``'s per-session cleanup called
``atexit._run_exitfuncs()``, which does not merely *run* the process atexit stack, it *clears*
it — including ``sounddevice``'s ``Pa_Terminate`` handler. From session 2 onward PortAudio was
already torn down, every capture returned nothing, and the service span forever on
"session error … re-listening" with dead audio (review T2). The fix is explicit per-session
bookkeeping: ``live()`` appends its ``_safe_off`` to a list ``serve()`` owns, and ``serve()``
invokes exactly those callables between sessions, never touching the global atexit registry.

These tests are numerical/behavioural against that concrete defect scenario, not smoke tests:
they assert the audio path still *functions in session 2*, that an unrelated atexit handler
survives a session boundary, and that PTT-off + serial-close still happen between sessions
(the fd-leak fix the ``_run_exitfuncs`` call was originally standing in for).
"""

from __future__ import annotations

import argparse
import atexit
import importlib.util
import os
from pathlib import Path

import numpy as np
import pytest
from arq.tests._report import report

REPO = Path(__file__).resolve().parents[2]
# The station under test; overridable so the failing-then-green demo can point this suite at a
# reconstructed pre-fix copy (FRACTOR_STATION_UNDER_TEST) without editing the shipped file.
STATION = Path(os.environ.get("FRACTOR_STATION_UNDER_TEST",
                              REPO / "scripts" / "stations" / "station_v0_03.py"))

#: Dials the band plans allow (the 20 m and 40 m dials of the calling-channel table deleted 2026-12-07).
DIAL_20M = 14_105_000
DIAL_40M = 7_040_000


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("station_v0_03_under_test", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _MockSerial:
    """Stands in for the pyserial handle a SerialPttRig holds open."""

    def __init__(self) -> None:
        self.closed = False
        self.rts = False
        self.dtr = False

    def close(self) -> None:
        self.closed = True


class _RecordingRig:
    """A rig that records PTT edges and, like SerialPttRig, holds a closable serial port.

    ``_safe_off`` in live() un-keys (``ptt(False)``) and then RELEASES ``_s`` via
    ``_s.close()`` — the fd-leak fix the review's ``_run_exitfuncs`` call was there to do.
    Exposing ``_s`` here lets the test prove that release still happens per session.
    """

    all_instances: list["_RecordingRig"] = []

    def __init__(self, *_a, **_k) -> None:
        self.ptt_events: list[bool] = []
        self._s = _MockSerial()
        _RecordingRig.all_instances.append(self)

    def ptt(self, on) -> None:
        self.ptt_events.append(bool(on))


class _PortAudio:
    """A shared PortAudio-subsystem model, so the T2 mechanism is reproduced faithfully.

    Real ``sounddevice`` registers ``_terminate`` (Pa_Terminate) on the process atexit stack;
    once it runs, every subsequent ``sd.rec`` raises PortAudioError. The buggy serve() ran the
    whole atexit stack between sessions, firing Pa_Terminate, so session 2's capture was dead.
    Here ``terminate()`` flips ``alive`` False and ``_CountingAudio.record`` raises when it is —
    exactly the shipped failure, not a stand-in for it.
    """

    alive = True

    @classmethod
    def reset(cls) -> None:
        cls.alive = True

    @classmethod
    def terminate(cls) -> None:
        cls.alive = False


class _CountingAudio:
    """A mock sound card whose capture depends on the PortAudio subsystem being alive.

    ``record`` bumps a per-instance counter and returns silence — but only while
    ``_PortAudio.alive``; once Pa_Terminate has fired it raises, as real ``sd.rec`` does. The
    test reads the second session's card: a successful capture there means the audio subsystem
    survived the session boundary (fix), an exception means it was torn down (T2 bug).
    """

    def __init__(self, *_a, **_k) -> None:
        self.record_calls = 0
        self.play_calls = 0

    def play(self, audio, fs) -> None:
        self.play_calls += 1

    def record(self, seconds, fs) -> np.ndarray:
        if not _PortAudio.alive:
            raise RuntimeError("PortAudioError: PortAudio not initialized "
                               "(Pa_Terminate already ran)")
        self.record_calls += 1
        return np.zeros(int(round(max(seconds, 0.0) * fs)))


def _session_args() -> argparse.Namespace:
    """An initiator that hears only silence and so closes by exhausting its CONNECT retries.

    serve() is documented as the responder duty cycle, but a *responder* that never hears a
    CONNECT stays in IDLE forever by design (it must not key unsolicited on a shared band), so
    it would never return from live(). An initiator against a silent mock card keys CONNECT,
    times out, retries the bounded number of times, then closes DONE -- a fast, terminating,
    deterministic session that still drives the whole live() lifecycle (audio open, capture
    loop, _safe_off, cleanup registration) that the T2 fix touches. ``--pinned`` keeps it on
    the anchor rung so the per-keydown PHY work stays small.
    """
    return argparse.Namespace(
        role="initiator", message="CQ", callsign="JA1CALL", session_id=42,
        audio_device=0, auto_audio=False,
        rig_model="3073", rig_port="x", rig_baud=None, vox=False,
        ptt_rts="/dev/mock", ptt_dtr=None,
        pinned=True, no_chase=True, acq_gate=None, acq_gate_audit=0,
        serve=True, t2=False, doppler=0.1, max_burst=1, max_keydowns=8,
        log=None, tag="", watts=None, distance_m=None,
        dry_run=False, dry_run_snr=8.0,
    )


@pytest.fixture
def wired(st, monkeypatch):
    """Wire live()'s hardware dependencies to mocks; return the audio instances created.

    Creating a mock card registers a Pa_Terminate handler on the process atexit stack, exactly
    as ``sounddevice`` does on first use -- so if serve() runs+clears that stack between
    sessions (the T2 bug), PortAudio goes down and session 2's capture raises.
    """
    import radio.hardware as hw

    audios: list[_CountingAudio] = []
    _RecordingRig.all_instances.clear()
    _PortAudio.reset()
    registered = {"pa": False}

    def _make_audio(*_a, **_k):
        if not registered["pa"]:            # sounddevice registers Pa_Terminate once
            atexit.register(_PortAudio.terminate)
            registered["pa"] = True
        a = _CountingAudio()
        audios.append(a)
        return a

    monkeypatch.setattr(hw, "SoundDeviceAudio", _make_audio)
    monkeypatch.setattr(st, "SerialPttRig", _RecordingRig)
    # pick_audio would probe real cards; short-circuit it to a device index.
    monkeypatch.setattr(st, "pick_audio", lambda auto, dev: dev if dev is not None else 0)
    yield audios
    atexit.unregister(_PortAudio.terminate)   # don't leak into process exit
    _PortAudio.reset()


def _run_serve_n_sessions(st, monkeypatch, args, n: int) -> list[dict]:
    """Drive the real serve() loop for exactly ``n`` sessions, then break out; return a snapshot per session end.

    serve() is ``while True``; a counting wrapper delegates to the real run_session() (so the bring-up kept across
    sessions, the per-session release and the cleanup path under test all run) and raises KeyboardInterrupt in a
    ``finally`` on the n-th session -- whether that session returned or raised -- so the loop exits the way Ctrl-C
    would, through serve()'s own cleanup of the bring-up. Since 2026-11-25 serve() keeps one bring-up across sessions
    (`prd_station_ops_2026-11-25.md` §8, step 3b); before, it ran live() per session and re-opened everything.
    """
    real = st.run_session
    calls = {"n": 0}
    snaps: list[dict] = []

    def _counting(*a, **k):
        calls["n"] += 1
        try:
            return real(*a, **k)
        finally:
            rig = _RecordingRig.all_instances[-1] if _RecordingRig.all_instances else None
            snaps.append({"rigs": len(_RecordingRig.all_instances),
                          "ptt_last": (rig.ptt_events[-1] if rig and rig.ptt_events else None),
                          "port_closed": (rig._s.closed if rig else None)})
            if calls["n"] >= n:
                raise KeyboardInterrupt

    monkeypatch.setattr(st, "run_session", _counting)
    # serve() outlives every ordinary exception by design, so a pass that fails before run_session would spin this test
    # forever (it did, 2026-11-25: a fault inside the bring-up's gates). A bounded count of passes ends it the way
    # Ctrl-C would, and the assertions on the snapshots then fail with the reason.
    real_build, passes = st.build, {"n": 0}

    def _bounded_build(*a, **k):
        passes["n"] += 1
        if passes["n"] > n + 3:
            raise KeyboardInterrupt
        return real_build(*a, **k)
    monkeypatch.setattr(st, "build", _bounded_build)
    monkeypatch.setattr(st.time, "sleep", lambda s: None)
    with pytest.raises(KeyboardInterrupt):
        st.serve(args)
    assert calls["n"] == n, f"serve() ran {calls['n']} sessions of {n} in {passes['n']} passes"
    return snaps


def test_audio_survives_into_session_two(st, monkeypatch, wired):
    """Session 2's capture path must still function — the exact T2 regression.

    Under the bug, serve()'s ``atexit._run_exitfuncs()`` fired sounddevice's Pa_Terminate
    after session 1 (the fixture models this: the first mock card registers a Pa_Terminate
    handler that flips PortAudio down, and ``record`` then raises like ``sd.rec`` does). So
    session 2's card records nothing. A long-lived station opens its card once (step 3b), so we
    assert the ONE card captured again in session 2, proving the audio subsystem survived the boundary.
    """
    audios = wired
    counts: list[int] = []
    real = st.run_session

    def _rec(*a, **k):
        try:
            return real(*a, **k)
        finally:
            counts.append(audios[0].record_calls if audios else 0)
    monkeypatch.setattr(st, "run_session", _rec)
    _run_serve_n_sessions(st, monkeypatch, _session_args(), n=2)

    assert len(audios) == 1, "a long-lived station opens its audio device once, for the service"
    assert counts[0] >= 1, "session 1 never captured — test harness is wrong"
    assert _PortAudio.alive, "Pa_Terminate fired between sessions — serve() cleared the stack"
    assert counts[1] > counts[0], (
        "session 2 captured nothing — audio path did not survive the session boundary (T2)")


def test_serve_does_not_touch_the_global_atexit_stack(st, monkeypatch, wired):
    """An unrelated atexit handler (standing for Pa_Terminate) must survive session cleanups.

    The bug's mechanism was ``atexit._run_exitfuncs()`` running AND clearing the whole stack.
    We register a sentinel, run two sessions, and assert the sentinel was neither run nor
    unregistered by serve()'s cleanup. It is only cleaned up at the end of the
    test to avoid leaking into the process exit.
    """
    ran: list[str] = []

    def _sentinel():
        ran.append("pa_terminate")

    atexit.register(_sentinel)
    try:
        _run_serve_n_sessions(st, monkeypatch, _session_args(), n=2)
        assert ran == [], (
            "serve() ran a foreign atexit handler mid-service — it cleared the global stack "
            "(T2: this is how sounddevice's Pa_Terminate got fired between sessions)")
        # Still registered: unregister returns without error only if present.
        atexit.unregister(_sentinel)
        assert ran == [], "sentinel fired during unregister — should never run here"
    finally:
        atexit.unregister(_sentinel)


def test_ptt_off_between_sessions_and_the_port_released_at_the_end(st, monkeypatch, wired):
    """Every session ends with PTT down on the one rig the service holds; its port is released when the service stops.

    Before step 3b each session opened and closed its own rig (the fd-leak fix the review's ``_run_exitfuncs`` call
    stood in for). A long-lived station keeps the rig: each session ends with a verified release (``ptt(False)``),
    the port stays open for the next session, and serve()'s cleanup releases it when the service stops.
    """
    snaps = _run_serve_n_sessions(st, monkeypatch, _session_args(), n=2)

    rigs = _RecordingRig.all_instances
    assert len(rigs) == 1, "a long-lived station opens its rig once, for the service"
    for i, snap in enumerate(snaps):
        assert snap["rigs"] == 1 and snap["ptt_last"] is False, f"session {i + 1} did not end with PTT down"
    assert snaps[0]["port_closed"] is False, "the port was released between sessions: the bring-up was not kept"
    assert rigs[0]._s.closed, "the service stopped and left its serial port open (fd leak)"
    assert rigs[0].ptt_events[-1] is False


def test_a_fault_drops_the_bring_up_and_the_next_session_brings_it_up_again(st, monkeypatch, wired):
    """A session that raises leaves nothing held: its rig released at once, and the next session opens a fresh one."""
    real = st.run_session
    calls = {"n": 0}

    def _faulty(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("a fault in session 1")
        return real(*a, **k)
    monkeypatch.setattr(st, "run_session", _faulty)
    _run_serve_n_sessions(st, monkeypatch, _session_args(), n=2)
    rigs = _RecordingRig.all_instances
    assert len(rigs) == 2 and rigs[0]._s.closed and rigs[0].ptt_events[-1] is False


class _CalRig(_RecordingRig):
    """A rig whose dial reads back and whose ALC meter reads over CAT, so the drive ramp can run. On the published 20 m
    channel: the band plan runs on any dial that reads back (14.100 MHz, the NCDXF beacons, is refused)."""

    dial = 14.105e6

    def get_frequency(self) -> float:
        return float(type(self).dial)

    def get_level(self, _name) -> float:
        return 0.0


def test_the_drive_ramp_runs_once_and_again_on_a_new_band(st, monkeypatch, wired):
    """Calibrated once per rig and band (`prd_station_ops_2026-11-25.md` §2 item 3, §8 falsifier 2): the bring-up's
    ramp, none for the next session on the same band, one more after the dial moves to another band. Stack-sim cannot
    show it (its stations key at ``--tx-peak``, and the Dummy rig has no ALC), so the gate runs here on mocks."""
    import types
    import radio.drive_calibration as dc
    _CalRig.dial = 14.105e6
    ramps: list[float] = []

    def _calibrate(rig, dev, burst, fs, transact=None, rule=None, **_power):
        ramps.append(_CalRig.dial)
        return types.SimpleNamespace(peak=0.07, readings=[(0.07, 0.0)], reason="mock", uncapped=False,
                                     power=[30.0], natural_power=None)
    monkeypatch.setattr(dc, "calibrate", _calibrate)
    monkeypatch.setattr(st, "SerialPttRig", _CalRig)
    monkeypatch.setattr(st, "_ramp_listen_before_talk", lambda *a, **k: True)
    args = _session_args()
    args.calibrate_drive, args.tx_peak = True, None
    real, k = st.run_session, {"n": 0}

    def _then_move(*a, **kw):
        k["n"] += 1
        try:
            return real(*a, **kw)
        finally:
            if k["n"] == 2:
                _CalRig.dial = 7.04e6          # the operator retunes to 40 m between sessions 2 and 3
    monkeypatch.setattr(st, "run_session", _then_move)
    _run_serve_n_sessions(st, monkeypatch, args, n=3)
    assert ramps == [14.105e6, 7.04e6], ramps


def _drive_setup(st, monkeypatch, tmp_path):
    """The drive-table arm (owner 2026-12-06, the incumbents' way): a mocked ramp that records each run, the station's
    log records captured through its sink, a table file."""
    import types
    import radio.drive_calibration as dc
    _CalRig.dial = 14.105e6
    ramps: list[float] = []

    def _calibrate(rig, dev, burst, fs, transact=None, rule=None, **_power):
        ramps.append(_CalRig.dial)
        return types.SimpleNamespace(peak=0.07, readings=[(0.07, 0.0)], reason="mock", uncapped=False,
                                     power=[30.0], natural_power=None)
    monkeypatch.setattr(dc, "calibrate", _calibrate)
    monkeypatch.setattr(st, "SerialPttRig", _CalRig)
    monkeypatch.setattr(st, "_ramp_listen_before_talk", lambda *a, **k: True)
    recs: list[dict] = []
    monkeypatch.setattr(st, "LOG_SINKS", [lambda rec, wall: recs.append(rec)])
    args = _session_args()
    args.calibrate_drive, args.tx_peak = True, None
    args.drive_table = str(tmp_path / "drive.json")
    return args, ramps, recs


def test_with_a_drive_table_nothing_ramps_and_an_uncalibrated_band_keys_at_the_safe_peak(st, monkeypatch, wired,
                                                                                         tmp_path):
    """No runtime ramp: a band with no stored drive keys its coherent rungs at DRIVE_SAFE_PEAK (0.066, clean on both
    bench rigs), every session, and the table stays empty."""
    args, ramps, recs = _drive_setup(st, monkeypatch, tmp_path)
    _run_serve_n_sessions(st, monkeypatch, args, n=2)
    assert ramps == []
    drives = [r for r in recs if r.get("event") == "drive"]
    assert len(drives) == 2 and all(d["source"] == "safe" and d["peak"] == st.DRIVE_SAFE_PEAK for d in drives)
    assert st.load_drive_table(args.drive_table) == {}


def test_a_stored_band_keys_at_its_stored_drive_without_a_ramp(st, monkeypatch, wired, tmp_path):
    args, ramps, recs = _drive_setup(st, monkeypatch, tmp_path)
    band = str(__import__("radio.antenna", fromlist=["band_of"]).band_of(_CalRig.dial))
    st.save_drive_entry(args.drive_table, band, peak=0.12, natural_ok=False, uncapped=False, reason="stored")
    _run_serve_n_sessions(st, monkeypatch, args, n=1)
    assert ramps == []
    d = next(r for r in recs if r.get("event") == "drive")
    assert (d["source"], d["peak"], d["band"]) == ("table", 0.12, __import__("radio.antenna", fromlist=["band_of"]).band_of(_CalRig.dial))


def test_a_band_with_no_calibration_is_limp_mode_and_a_calibrated_one_flies_the_top_rung(st, monkeypatch, wired,
                                                                                         tmp_path):
    """L4 (A13 Step 2, `prd_calibrated_default_2026-12-11.md` §5): a band with no stored drive logs `limp_mode`,
    withholding rungs 0 and 15 (no bit 3, no bit 6); a stored band whose rung-15 drive costs at most 1 dB flies the
    top rung by default (bit 6) and is not limp."""
    args, ramps, recs = _drive_setup(st, monkeypatch, tmp_path)
    _run_serve_n_sessions(st, monkeypatch, args, n=1)
    limp = [r for r in recs if r.get("event") == "limp_mode"]
    assert len(limp) == 1 and limp[0]["withheld"] == [0, 15] and limp[0]["source"] == "safe"
    assert not [r for r in recs if r.get("event") == "calibrated_drive"]
    band = str(__import__("radio.antenna", fromlist=["band_of"]).band_of(_CalRig.dial))
    st.save_drive_entry(args.drive_table, band, peak=0.12, natural_ok=False, uncapped=False, reason="stored",
                        top_peak=0.12, d_db=0.0)
    recs.clear()
    _run_serve_n_sessions(st, monkeypatch, args, n=1)
    assert not [r for r in recs if r.get("event") == "limp_mode"]
    assert [r for r in recs if r.get("event") == "calibrated_drive"]


def test_calibrate_on_demand_ramps_once_and_stores_the_band(st, monkeypatch, wired, tmp_path):
    """The API's `calibrate` (the incumbents' Tune): one ramp on the read-back dial, stored per band; the next
    session keys at the stored drive without ramping again."""
    args, ramps, recs = _drive_setup(st, monkeypatch, tmp_path)
    real, k, got = st.run_session, {"n": 0}, {}

    def _calibrate_first(held, *a, **kw):
        k["n"] += 1
        if k["n"] == 1:
            got.update(held.calibrate())
        return real(held, *a, **kw)
    monkeypatch.setattr(st, "run_session", _calibrate_first)
    _run_serve_n_sessions(st, monkeypatch, args, n=2)
    assert got["ok"] and ramps == [14.105e6], (got, ramps)
    band = str(__import__("radio.antenna", fromlist=["band_of"]).band_of(_CalRig.dial))
    entry = st.load_drive_table(args.drive_table)[band]
    assert entry["peak"] == 0.07 and entry["reason"] == "mock"
    later = [r for r in recs if r.get("event") == "drive"]
    assert later and later[-1]["source"] == "table" and later[-1]["peak"] == 0.07


class _TuneRig(_CalRig):
    """A `_CalRig` whose dial moves on a CAT set (or, with ``stuck``, does not), recording every set."""

    sets: list[float] = []
    stuck = False

    def set_frequency(self, hz: float) -> None:
        type(self).sets.append(float(hz))
        if not type(self).stuck:
            _CalRig.dial = float(hz)


def test_tune_sets_the_dial_once_reads_it_back_and_refuses_before_any_cat_where_keying_would_be_refused(
        st, monkeypatch, wired, tmp_path):
    """The API's `tune` (owner 2026-12-06, one CAT "set to"). Falsifier F1: a dial the band plan refuses (14.300, the
    Maritime Mobile net) sends no CAT set at all; a clear dial is set and read back; a rig that does not move answers
    not-ok. Nothing keys in any of the three."""
    args, ramps, recs = _drive_setup(st, monkeypatch, tmp_path)
    monkeypatch.setattr(st, "SerialPttRig", _TuneRig)
    _TuneRig.sets, _TuneRig.stuck = [], False
    real, k, got = st.run_session, {"n": 0}, []

    def _tune_first(held, *a, **kw):
        k["n"] += 1
        if k["n"] == 1:
            keyed = list(held.rig.ptt_events)
            got.append(held.tune(14.300e6))
            got.append(held.tune(14.110e6))
            _TuneRig.stuck = True
            got.append(held.tune(14.115e6))
            assert held.rig.ptt_events == keyed, "a tune keyed the transmitter"
        return real(held, *a, **kw)
    monkeypatch.setattr(st, "run_session", _tune_first)
    _run_serve_n_sessions(st, monkeypatch, args, n=1)
    refused, ok, stuck = got
    assert not refused["ok"] and "band-plan" in refused["error"], refused
    assert ok["ok"] and ok["dial_hz"] == 14.110e6, ok
    assert not stuck["ok"] and "reads back" in stuck["error"], stuck
    assert _TuneRig.sets == [14.110e6, 14.115e6], "the refused dial reached the rig"
    assert [r["ok"] for r in recs if r.get("event") == "tune"] == [False, True, False]


class _DialRig:
    """A CAT rig whose dial reads back, through the preflight and `get_frequency`, from one attribute the test moves."""

    def __init__(self, dial_hz: float) -> None:
        import dataclasses
        import radio.hardware as hw

        @dataclasses.dataclass
        class _R(hw.MockRig):
            def get_frequency(self) -> float:
                return float(self.freq_hz)

            def tune(self) -> None:           # the ATU tune radiates a carrier on the dial
                self.events.append(("tune", self.freq_hz))
        self.rig = _R(mode="PKTUSB", freq_hz=int(dial_hz), data_modes=("PKTUSB",))


@pytest.mark.parametrize("moved_to_hz", [14.074e6, 14.36e6], ids=["ft8", "above-20m"])
def test_a_held_station_keys_nothing_once_its_dial_leaves_the_plan(st, monkeypatch, wired, moved_to_hz):
    """`prd_station_ops_2026-11-25.md` §5 falsifier 2 for the long-lived station: a session keys on a legal dial, the
    operator retunes, and from then on nothing keys, neither the next session on the kept bring-up (whose gates re-read
    the dial) nor the fresh bring-up `serve()` makes after the refusal. Before 2026-11-25 every session re-ran the
    whole bring-up, so this was covered by the per-session preflight; the held station must not lose it."""
    legal = float(DIAL_20M)
    assert st._band_plan_problem(legal, None, None) is None
    assert st._band_plan_problem(moved_to_hz, None, None) is not None, "the test's forbidden dial must be refused"
    rig = _DialRig(legal).rig
    monkeypatch.setattr(st, "VoxRig", lambda: rig)
    args = _session_args()
    args.vox, args.ptt_rts = True, None
    real, seen = st.run_session, {"n": 0, "moved_at": None}

    def _then_move(*a, **kw):
        seen["n"] += 1
        try:
            return real(*a, **kw)
        finally:
            if seen["n"] == 1:
                seen["moved_at"] = len(rig.events)
                rig.freq_hz = int(moved_to_hz)
    monkeypatch.setattr(st, "run_session", _then_move)
    real_build, passes = st.build, {"n": 0}

    def _bounded_build(*a, **k):
        passes["n"] += 1
        if passes["n"] > 3:                   # the kept bring-up refused, then a fresh one refused: enough
            raise KeyboardInterrupt
        return real_build(*a, **k)
    monkeypatch.setattr(st, "build", _bounded_build)
    monkeypatch.setattr(st.time, "sleep", lambda s: None)
    with pytest.raises(KeyboardInterrupt):
        st.serve(args)
    assert seen["moved_at"] is not None and seen["n"] == 1, seen
    assert ("ptt", True) in rig.events[:seen["moved_at"]], "session 1 never keyed: the test would measure nothing"
    assert ("ptt", True) not in rig.events[seen["moved_at"]:], rig.events[seen["moved_at"]:]
    assert passes["n"] == 4


def _serve_passes(st, monkeypatch, args, passes_max: int, after_session=None) -> dict:
    """Run serve() for at most ``passes_max`` passes (its ``build`` calls); ``after_session(n)`` runs after session n."""
    real, seen = st.run_session, {"n": 0}

    def _count(*a, **kw):
        seen["n"] += 1
        try:
            return real(*a, **kw)
        finally:
            if after_session:
                after_session(seen["n"])
    monkeypatch.setattr(st, "run_session", _count)
    real_build, passes = st.build, {"n": 0}

    def _bounded_build(*a, **k):
        passes["n"] += 1
        if passes["n"] > passes_max:
            raise KeyboardInterrupt
        return real_build(*a, **k)
    monkeypatch.setattr(st, "build", _bounded_build)
    monkeypatch.setattr(st.time, "sleep", lambda s: None)
    with pytest.raises(KeyboardInterrupt):
        st.serve(args)
    return {"sessions": seen["n"], "passes": passes["n"]}


def test_a_multiband_station_never_tunes_on_a_dial_the_plan_forbids(st, monkeypatch, wired):
    """The ATU tune radiates a carrier, so it is a key-down and goes through the band plan first (CLAUDE.md: every
    keying path through `check_transmit` on the read-back dial; `radio.antenna.AntennaGuard`: the tune's dial is one
    "the caller has already cleared through the band plan"). 14.074 MHz is on 20 m, so the antenna check alone passes
    it; the plan refuses it to this emission (FT8)."""
    monkeypatch.setenv("FRACTOR_ANTENNA_BAND", "multiband")
    assert st._band_plan_problem(14.074e6, None, None) is not None
    rig = _DialRig(14.074e6).rig
    monkeypatch.setattr(st, "VoxRig", lambda: rig)
    args = _session_args()
    args.vox, args.ptt_rts = True, None
    out = _serve_passes(st, monkeypatch, args, passes_max=2)
    assert out["sessions"] == 0
    assert not [e for e in rig.events if e[0] == "tune" or e == ("ptt", True)], rig.events


def test_a_held_multiband_station_tunes_once_per_band_not_once_per_session(st, monkeypatch, wired):
    """`AntennaGuard` is per-process state (one tune per band); the long-lived station keeps one across its sessions,
    and tunes again only when the dial moves to another band."""
    monkeypatch.setenv("FRACTOR_ANTENNA_BAND", "multiband")
    rig = _DialRig(float(DIAL_20M)).rig
    monkeypatch.setattr(st, "VoxRig", lambda: rig)
    args = _session_args()
    args.vox, args.ptt_rts = True, None

    def _after(n):
        if n == 2:
            rig.freq_hz = DIAL_40M
    out = _serve_passes(st, monkeypatch, args, passes_max=3, after_session=_after)
    assert out["sessions"] == 3
    tunes = [e[1] for e in rig.events if e[0] == "tune"]
    assert tunes == [DIAL_20M, DIAL_40M], tunes


# --------------------------------------------------------------------------- #
# Frame v4 negotiation — the missing writer, and what it was worth
# (P2 A4(a)/(b); reachability register rows `v4_declared_doppler`,
# `v4_negotiated_doppler`. This file hosts them because it imports the station by
# path; `test_live_wiring.py` drives it as a subprocess and cannot reach `build()`.)
# --------------------------------------------------------------------------- #
def test_the_station_declares_its_doppler_operand_on_the_wire(st):
    """`--doppler` must reach CONNECT byte 4. It did not, and nothing caught it.

    The station had the flag and `TurnSession` had the parameter, and `build()` dropped the
    value between them — so every CONNECT this station ever keyed carried
    `quantize_doppler(None)` = 255 ("no operand, measure it"), the peer read "unknown", and
    frame v4's whole §1.5 negotiation was dead on the wire at BOTH ends for want of one
    keyword (review 2026-09-05 R8 r5, the *writer* half the review did not have).

    Asserted on the encoded payload, not on a constructor argument, because the byte on the
    wire is the thing that was wrong.
    """
    from arq.frame import DOPPLER_UNKNOWN, dequantize_doppler

    args = _session_args()                       # carries --doppler 0.1
    assert args.doppler == pytest.approx(0.1), "the fixture no longer declares an operand"
    _link, sess = st.build(args)
    connect = sess.start().frames[0]

    assert connect.payload[2] != DOPPLER_UNKNOWN, (
        "CONNECT byte 4 is the 'unknown' sentinel: the station is not declaring its "
        "--doppler operand on the wire (frame v4 §2.2 byte 4)")
    assert dequantize_doppler(connect.payload[2]) == pytest.approx(args.doppler, abs=0.025)


def test_a_declared_none_peer_does_not_split_the_rung(st):
    """A pair that declared 0.1 and nothing must agree on ONE operand — and so on one rung.

    This is what the negotiated-min operand buys, and the reason the station's effective
    Doppler falls back to `sess.negotiated_doppler_hz` rather than to its own `args.doppler`:
    both ends evaluate `min` on the wire grid, so the end that declared nothing adopts the
    pair's operand instead of staying "unknown".

    The control is measured in the same test, because "no split" is meaningless without the
    split it replaces: fed its OWN raw CLI value, the pair predicts rung 0 against rung 12
    from the identical +20 dB report — the aggressive rungs open at one end and stay locked
    at the other, which is a rate disagreement on air, not a preference. Re-measured 2026-12-10
    when rung 1 was deleted: at +12 dB the control had split rung 1 against rung 12 and now
    reads rung 12 at both ends; it splits at +10 dB (11 against 2) and +18 to +24 dB (0 against 12).
    """
    # `--pinned` off: the rung half of this test is about rate ADAPTATION disagreeing.
    a_args = argparse.Namespace(**{**vars(_session_args()), "pinned": False})   # declares 0.1
    b_args = argparse.Namespace(**{**vars(a_args), "role": "responder",         # declares none
                                   "message": "", "doppler": None})
    a_link, A = st.build(a_args)
    b_link, B = st.build(b_args)

    # CONNECT -> CONNECT_ACK, the only exchange that carries the operand.
    connect = A.start().frames[0]
    ack = B.on_burst([connect], 12.0, None).frames[0]
    A.on_burst([ack], 12.0, None)

    assert A.negotiated_doppler_hz == pytest.approx(B.negotiated_doppler_hz), (
        "the two ends hold different Doppler operands after the handshake — the split "
        "`negotiated_doppler_hz` exists to kill")
    assert A.negotiated_doppler_hz == pytest.approx(a_args.doppler, abs=0.025), (
        "the pair agreed on 'unknown' rather than on the operand one end declared — the "
        "declared_doppler writer is not wired (A4(a))")

    # Same report, same rung, at both ends — the point of agreeing on the operand.
    report(a_link, 20.0, A.negotiated_doppler_hz)
    report(b_link, 20.0, B.negotiated_doppler_hz)
    assert a_link.tx_rung == b_link.tx_rung

    # The control: the pre-A4 wiring (each end's own CLI value) splits the pair.
    c_link, d_link = st.build(a_args)[0], st.build(b_args)[0]
    report(c_link, 20.0, a_args.doppler)
    report(d_link, 20.0, b_args.doppler)
    assert c_link.tx_rung != d_link.tx_rung, (
        "the control no longer splits, so this test proves nothing — re-measure the "
        "operating point (+20 dB, declared 0.1 vs None) before trusting it")


def test_a_kept_bring_ups_later_sessions_name_their_dumps_apart(st, monkeypatch, wired, tmp_path):
    """Window and failure dumps are named from the log stem and a per-session count; a long-lived station's later
    sessions carry a pass suffix, so session 2's first dump does not overwrite session 1's."""
    stems = []
    real = st.RxTurn.after_decode

    def spy(self, *a, **k):
        stems.append(k.get("dump_stem"))
        return real(self, *a, **k)
    monkeypatch.setattr(st.RxTurn, "after_decode", spy)
    args = _session_args()
    args.log = str(tmp_path / "B.jsonl")
    _run_serve_n_sessions(st, monkeypatch, args, n=2)
    first, later = {x for x in stems[:1]}, set(stems[-1:])
    base = str(tmp_path / "B")
    assert first == {base} and later == {base + "_p2"}, (first, later)


def test_a_closing_id_that_heard_a_busy_channel_is_owed_to_the_next_session(st, monkeypatch, wired):
    """`prd_closing_id_listen_2026-11-28.md` §3 through the real serve() loop: session 1's closing ID hears the channel
    busy and is owed, not keyed; session 2 (an initiator, never idle) drops the debt, its own closing ID covering the
    station, and keys that one."""
    keyed, busy_calls = [], {"n": 0}

    def _busy(cap, det, log, **_k):
        busy_calls["n"] += 1
        return busy_calls["n"] == 1                      # busy at session 1's end only

    def _key(sid, rig, dev, last, tx, log, *, key_t0=None, position="closing"):
        keyed.append(position)
        return 1.0
    monkeypatch.setattr(st, "_closing_id_busy", _busy)
    monkeypatch.setattr(st, "_key_closing_id", _key)
    _run_serve_n_sessions(st, monkeypatch, _session_args(), n=2)
    assert busy_calls["n"] == 2
    assert keyed == ["closing"], keyed                   # session 1 owed it; session 2 dropped it and keyed its own
