"""HamlibRig tests — real integration against Hamlib's dummy rig (model 1) plus
unit tests on the argv construction and the safety-critical teardown ordering.

The dummy rig speaks the full rigctld protocol with no hardware, so the socket
transport, readback, PTT, set-mode-on-start, fail-closed, and daemon lifecycle
are all exercised for real. Only the *physical* PTT-latch-on-kill-9 question needs
a radio; that is the §5 bench gate in prd_hamlib_rig.md, not a unit test.
"""

import os
import shutil
import signal
import socket
import subprocess
import time

import pytest

from radio.hardware import HamlibRig, RigError
from radio.tests.hamlib_probe import needs_dummy_ptt

pytestmark = pytest.mark.skipif(shutil.which("rigctld") is None,
                                reason="rigctld (Hamlib) not installed")

DUMMY = "1"  # Hamlib "Dummy" — full protocol, no serial port touched


def _rig(**kw) -> HamlibRig:
    # dummy ignores -r/-s; pass placeholders so argv is realistic
    return HamlibRig(model=DUMMY, device="/dev/null", baud=None, **kw)


# --------------------------------------------------------------------------- #
# argv construction (pure — no daemon)
# --------------------------------------------------------------------------- #
def test_spawn_argv_cat_default():
    argv = _rig().  _spawn_argv(4599)
    assert "-m" in argv and DUMMY in argv
    assert "-t" in argv and "4599" in argv
    assert "-P" not in argv          # RIG (CAT) PTT needs no -P
    assert "-c" not in argv
    assert argv[argv.index("-T") + 1] == "127.0.0.1"   # loopback only: no LAN host can key the rig


def test_spawn_argv_hardware_ptt_and_civaddr():
    r = HamlibRig(model="3073", device="/dev/cu.usb", baud=115200,
                  ptt_type="RTS", civaddr=0x94)
    argv = r._spawn_argv(4600)
    assert argv[argv.index("-P") + 1] == "RTS"
    # RTS PTT defaults its line to the CAT port (one-port Digirig)
    assert argv[argv.index("-p") + 1] == "/dev/cu.usb"
    assert argv[argv.index("-s") + 1] == "115200"
    assert argv[argv.index("-c") + 1] == str(0x94)


def test_spawn_argv_separate_ptt_port():
    r = HamlibRig(model="1", device="/dev/catport", ptt_type="DTR",
                  ptt_device="/dev/pttport")
    argv = r._spawn_argv(4601)
    assert argv[argv.index("-r") + 1] == "/dev/catport"
    assert argv[argv.index("-p") + 1] == "/dev/pttport"


# --------------------------------------------------------------------------- #
# live integration against the dummy daemon
# --------------------------------------------------------------------------- #
@needs_dummy_ptt
def test_start_readback_and_ptt():
    r = _rig()
    r.start()
    try:
        r.set_frequency(14_074_000)
        assert r.get_frequency() == 14_074_000
        r.set_mode("PKTUSB", 3000)
        assert r.get_mode() == "PKTUSB"
        r.ptt(True)
        assert r.get_ptt() is True
        r.ptt(False)
        assert r.get_ptt() is False
    finally:
        r.close()


def test_set_mode_on_start_applies():
    r = _rig(set_mode_on_start="PKTUSB")
    r.start()
    try:
        assert r.get_mode() == "PKTUSB"     # start() set it before we ever asked
    finally:
        r.close()


def test_daemon_runs_in_own_session():
    # Its own session/process group is what shields it from a terminal Ctrl-C, so the
    # station controls teardown ordering rather than racing the daemon.
    r = _rig()
    r.start()
    try:
        assert os.getpgid(r._proc.pid) != os.getpgid(0)
    finally:
        r.close()


@needs_dummy_ptt
def test_close_stops_daemon_and_is_idempotent():
    r = _rig()
    r.start()
    proc = r._proc
    r.ptt(True)
    r.close()
    assert proc.poll() is not None       # daemon reaped
    assert r._sock is None
    r.close()                            # second call must not raise
    r.close()


@needs_dummy_ptt
def test_close_unkeys_and_verifies_before_teardown():
    # The safety ordering: PTT must read 0 at the rig the instant before the daemon
    # dies -- and the code must KNOW it read 0. The old version of this test only
    # proved the daemon died; close() sent `+T 0`, read the reply into a discarded
    # recv(256) and could not distinguish "un-keyed" from "failed to un-key" (R2).
    # `test_close_verifies_before_killing_the_daemon` in test_ptt_release.py pins the
    # command ordering against a stub that can stall; this pins it against the real
    # daemon.
    r = _rig()
    r.start()
    r.ptt(True)
    assert r.get_ptt() is True
    snoop = socket.create_connection(("127.0.0.1", r._tcp_port), timeout=1)
    r.close()                            # T 0, readback, THEN kills the daemon
    assert r.unkey_verified is True      # verified, not merely attempted
    snoop.close()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", r._tcp_port), timeout=0.5)


def test_start_failure_raises_and_leaves_no_daemon():
    # An invalid model makes rigctld exit immediately; start() must raise and not
    # leave a daemon holding anything.
    r = HamlibRig(model="99999999", device="/dev/null")
    with pytest.raises(RigError) as e:
        r.start()
    assert r._proc is None or r._proc.poll() is not None
    # BACKLOG A6: a model the installed Hamlib does not have (Ubuntu 26.04's 4.6.5 has no FTX-1) names the
    # installed version and the cure, not only rigctld's "Unknown rig num".
    msg = str(e.value)
    assert "Unknown rig num" in msg and "has no rig model 99999999" in msg and "Hamlib" in msg, msg


def test_start_retries_a_launch_whose_port_was_taken(monkeypatch):
    # Another app listening on 127.0.0.1 at the probed port: the station's connect used to reach that app, which
    # closed it (2026-12-14, a VS Code helper's and Claude Code's listeners on the laptop, 1 of 1500 starts).
    # rigctld now binds 127.0.0.1 itself, so its bind fails there and start() must come up on a fresh port,
    # talking to rigctld, not raise.
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", 0))
    holder.listen()
    taken = holder.getsockname()[1]
    ports = iter([taken])
    real = HamlibRig._free_tcp_port
    monkeypatch.setattr(HamlibRig, "_free_tcp_port", staticmethod(lambda: next(ports, None) or real()))
    r = _rig()
    try:
        r.start()
        assert r._tcp_port != taken
        assert r.get_ptt() is False
    finally:
        r.close()
        holder.close()


def test_free_tcp_port_is_bindable_on_the_loopback_rigctld_listens_on():
    for _ in range(20):
        port = HamlibRig._free_tcp_port()
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind((HamlibRig.LISTEN_ADDR, port))


def _lan_address():
    """This machine's outbound interface address (no packet is sent), or None when it has only loopback."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            u.connect(("192.0.2.1", 9))
            addr = u.getsockname()[0]
    except OSError:
        return None
    return None if addr.startswith("127.") or addr == "0.0.0.0" else addr


def test_the_daemon_is_not_reachable_from_the_lan():
    # Before 2026-12-14 rigctld bound the wildcard: any host on the LAN could connect and send T 1.
    lan = _lan_address()
    if lan is None:
        pytest.skip("no non-loopback interface")
    r = _rig()
    r.start()
    try:
        with pytest.raises(OSError):
            socket.create_connection((lan, r._tcp_port), timeout=2.0).close()
        assert r.get_ptt() is False      # the loopback path still works
    finally:
        r.close()


def test_fail_closed_when_daemon_dies_midsession():
    # If the daemon dies under us, a PTT call must RAISE (station stops, re-listens),
    # never silently succeed while the rig does nothing.
    r = _rig()
    r.start()
    try:
        os.killpg(os.getpgid(r._proc.pid), signal.SIGKILL)
        time.sleep(0.3)
        with pytest.raises(RigError):
            for _ in range(3):           # first call may buffer; a dead socket surfaces fast
                r.ptt(True)
    finally:
        r.close()


def test_bad_command_raises_rigerror():
    # A command rigctld rejects (RPRT != 0) must surface as RigError, not a silent
    # no-op — a keying command that "failed quietly" is the exact fabrication class.
    r = _rig()
    r.start()
    try:
        with pytest.raises(RigError):
            r._require("F not_a_number")     # rigctld replies RPRT -1
    finally:
        r.close()


# --------------------------------------------------------------------------- #
# capability readback (todo 0.8) — the step that makes the voice-mode block safe
# --------------------------------------------------------------------------- #
def test_mode_list_reads_the_rigs_caps():
    """``_mode_list`` must read the rig's advertised modes off the live daemon.

    This is what turns "not in a data mode" from a guess into a decision. A rig that
    offers PKTUSB and is sitting in USB is misconfigured and the station refuses to
    key; a rig that offers no data mode at all (the measured dummy/TS-2000/TX-500 case
    below) cannot be misconfigured that way, so the same reading is a note and the
    station proceeds. Without the caps step the check has a false-positive class that
    would refuse to transmit on correctly configured radios.

    The dummy backend's list is measured, not assumed: ``rigctl -m 1 --dump-caps`` on
    this host gives exactly ``AM CW USB LSB RTTY FM WFM CWR RTTYR``.
    """
    from radio.hardware import _MODE_LIST_CACHE, is_data_mode

    _MODE_LIST_CACHE.pop(DUMMY, None)
    r = _rig()
    r.start()
    try:
        modes = r._mode_list()
        assert modes == ("AM", "CW", "USB", "LSB", "RTTY", "FM", "WFM", "CWR", "RTTYR")
        # RTTY is a data mode by the classifier, so the dummy is not the no-data-mode
        # case; what matters here is that the list is real and cached per process.
        # No AFSK data mode: RTTY/RTTYR are rig-generated FSK, line audio does not reach the
        # modulator in them, so for this gate the dummy (and the TS-2000/TX-500 it stands in
        # for) has NO data mode and the "note, not block" branch is the one that fires.
        # Counting RTTY made that branch unreachable on every rig (final review must-fix 1).
        assert tuple(m for m in modes if is_data_mode(m)) == ()
        assert _MODE_LIST_CACHE[DUMMY] == modes
    finally:
        _MODE_LIST_CACHE.pop(DUMMY, None)
        r.close()


def test_mode_list_returns_none_when_the_daemon_is_gone():
    """Every failure path degrades to ``None`` = "capabilities unreadable".

    ``None`` routes to a block that NAMES ``--allow-voice-mode``, never to silence: a
    daemon that just answered ``f`` and ``m`` but cannot be re-connected for its caps
    is itself a fault signal. It must not raise either — a preflight that throws takes
    the station off the air for a diagnostic read.
    """
    from radio.hardware import _MODE_LIST_CACHE

    _MODE_LIST_CACHE.pop(DUMMY, None)
    r = _rig()
    r.start()
    port = r._tcp_port
    r.close()                                   # daemon gone, port free
    r._tcp_port = port
    try:
        assert r._mode_list() is None
        assert DUMMY not in _MODE_LIST_CACHE, "a failed read must not be cached"
    finally:
        _MODE_LIST_CACHE.pop(DUMMY, None)


@needs_dummy_ptt
def test_preflight_reports_the_rig_it_read():
    """The preflight now RETURNS its finding, not just prints it (todo 0.8).

    Against the real dummy daemon: freq and mode read back, PTT reads down, and a data
    mode produces no problems. The station gates on ``problems``; a preflight that
    could only print is the one that lost the 2026-08-28 session.
    """
    from radio.hardware import PreflightReport

    r = _rig(set_mode_on_start="RTTY")
    r.start()
    try:
        r.set_frequency(14_074_000)
        report = r.preflight()
        assert isinstance(report, PreflightReport)
        assert report.freq_hz == 14_074_000 and report.mode == "RTTY"
        assert report.ptt_on is False
        assert report.problems == ()
    finally:
        r.close()


# --------------------------------------------------------------------------- #
# per-model rigctld --set-conf defaults (FTX-1 post_write_delay=0, keyed soak 2026-09-14)
# --------------------------------------------------------------------------- #
def test_ftx1_runs_rigctld_without_the_post_write_delay_by_default():
    argv = HamlibRig(model="1051", device="/dev/cu.ftx", baud=38400)._spawn_argv(4610)
    assert argv[argv.index("-C") + 1] == "post_write_delay=0"


def test_models_without_an_entry_get_no_set_conf():
    assert "-C" not in HamlibRig(model="3073", device="/dev/cu.usb", baud=115200)._spawn_argv(4611)


def test_explicit_set_conf_replaces_the_default_and_empty_disables_it():
    argv = HamlibRig(model="1051", device="/dev/cu.ftx", set_conf="post_write_delay=20")._spawn_argv(4612)
    assert argv[argv.index("-C") + 1] == "post_write_delay=20"
    r = HamlibRig(model="1051", device="/dev/cu.ftx", set_conf="")
    assert "-C" not in r._spawn_argv(4613) and r.effective_conf is None
