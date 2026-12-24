"""A level read that never answers must not take the rig's transport with it (A6, 2026-12-14).

On Ubuntu 26.04's Hamlib 4.6.5 against Hamlib's own IC-7300 simulator (a rig that ignores a read it does not know),
the preflight's AGC note timed out, the timeout dropped the station's main rigctld socket, and the next ``T 1`` failed
with "transport dropped": the note failed the bring-up its docstring says it never fails. ``get_level`` promises None for
a meter the rig lacks; the drive calibration also reads its meters from a second thread while the main thread keys.
Level reads therefore go over their own short-lived connection (the ``_mode_list`` pattern), never the main socket.
"""
import time

import radio.hardware as hw
from radio.hardware import PttRelease, release_ptt
from radio.tests.test_ptt_release import StubDaemon, _rig_on


class MuteLevelDaemon(StubDaemon):
    """A rigctld whose rig never answers a level read (``l <NAME>``); everything else answers at once."""

    def _reply(self, conn, cmd):
        if cmd.startswith("l "):
            time.sleep(5.0)                       # silence past any op timeout; the client gives up first
            return
        super()._reply(conn, cmd)


def test_an_unanswered_level_read_returns_none_and_leaves_the_transport_working():
    d = MuteLevelDaemon()
    try:
        r = _rig_on(d, op_timeout_s=0.5)
        t0 = time.monotonic()
        assert r.get_level("AGC") is None
        assert time.monotonic() - t0 < 2.0
        assert r._sock is not None and not r._poisoned
        r.ptt(True)                               # the next command on the main transport still works
        assert d.keyed is True and r.get_ptt() is True
        assert release_ptt(r) is PttRelease.CONFIRMED
    finally:
        r._drop_socket()
        d.close()


def test_the_preflight_agc_note_never_fails_the_bring_up_and_a_silent_rig_pays_once(monkeypatch):
    monkeypatch.setattr(hw, "AGC_READ_BOUND_S", 1.0)
    monkeypatch.setattr(hw, "_AGC_SILENT", set())
    d = MuteLevelDaemon()
    try:
        r = _rig_on(d, op_timeout_s=0.5)
        t0 = time.monotonic()
        assert r._read_agc() is None
        assert 0.9 < time.monotonic() - t0 < 2.0   # waited for the daemon's verdict, not the op timeout
        assert r.get_frequency() == 14074000      # the bring-up's next read answers
        t1 = time.monotonic()
        assert r._read_agc() is None and time.monotonic() - t1 < 0.1    # remembered: no second wait
        assert d.seen.count("l AGC") == 1
    finally:
        r._drop_socket()
        d.close()


def test_a_rig_that_answers_its_agc_is_read_every_time(monkeypatch):
    monkeypatch.setattr(hw, "_AGC_SILENT", set())
    d = StubDaemon()
    try:
        r = _rig_on(d)
        r._read_agc()
        r._read_agc()
        assert d.seen.count("l AGC") == 2 and not hw._AGC_SILENT
    finally:
        r._drop_socket()
        d.close()


def test_a_level_read_does_not_use_the_main_socket():
    d = StubDaemon()
    try:
        r = _rig_on(d)
        main = r._sock
        r.get_level("ALC")
        assert r._sock is main and "l ALC" in d.seen
    finally:
        r._drop_socket()
        d.close()
