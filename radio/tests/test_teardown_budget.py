"""The station's teardown, end to end, against the clock (P1 1.16).

``TEARDOWN_BUDGET_S`` is not decoration: the station opens a deadline against it in
``_safe_off`` and prints "*** teardown overran ... PTT MAY STILL BE KEYED ***" when the
teardown runs past it, and the GUI derives its SIGINT grace from it
(``scripts/gui/procs.SIGINT_GRACE_S``). A budget smaller than what the code can actually
spend therefore produces a **false hazard banner on the one path where a real hazard is
most likely**, plus a spurious ``terminated`` verdict from a supervisor that escalated to
SIGTERM mid-teardown.

The arithmetic was short by exactly one term — ``PttWatchdog.close()``'s join, which is
free when the thread is parked but runs to its ceiling when a trip is in flight, because
the thread is then inside its own ``release_ptt``.
``test_ptt_release.py::test_teardown_budget_covers_every_bounded_step_the_teardown_takes``
derives the sum from the code; this file **measures** it, on the worst path, against a
daemon that answers nothing after the key-down.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import threading
import time

import pytest

from radio.hardware import (
    PTT_RELEASE_BUDGET_S,
    RIG_CLOSE_BUDGET_S,
    TEARDOWN_BUDGET_S,
    HamlibRig,
    PttRelease,
    PttWatchdog,
    ptt_hazard_fields,
    release_ptt,
)


class MuteDaemon:
    """A rigctld that takes the key-down and then answers **nothing**.

    ``T 1`` is answered so the key-down really happens (and the watchdog really arms);
    every later command — ``T 0``, ``t``, anything — is accepted and left unanswered.
    That is the mute-radio failure the release ladder, the watchdog and the rig-close
    budget all exist for, and the only shape in which each of them spends its whole
    deadline instead of finishing early.
    """

    def __init__(self) -> None:
        self._srv = socket.socket()
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(16)
        self.port = self._srv.getsockname()[1]
        self.seen: list[str] = []
        self.conns: list[socket.socket] = []
        self._closed = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while not self._closed:
            try:
                conn, _ = self._srv.accept()
            except OSError:
                return
            self.conns.append(conn)
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn: socket.socket) -> None:
        buf = b""
        while not self._closed:
            try:
                chunk = conn.recv(4096)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                cmd = line.decode(errors="replace").lstrip("+").strip()
                if not cmd:
                    continue
                self.seen.append(cmd)
                if cmd == "T 1":
                    try:
                        conn.sendall(b"set_ptt:\nRPRT 0\n")
                    except OSError:
                        return

    def close(self) -> None:
        self._closed = True
        for c in self.conns:
            try:
                c.close()
            except OSError:
                pass
        try:
            self._srv.close()
        except OSError:
            pass


# A stand-in rigctld process that IGNORES SIGTERM, so `_kill_daemon` spends its whole
# 3 s wait before escalating to SIGKILL. A daemon that dies instantly would hide that
# term of the budget, and the term is real: rigctld holds a serial port.
_IGNORES_SIGTERM = ("import signal, time;"
                    "signal.signal(signal.SIGTERM, signal.SIG_IGN);"
                    "time.sleep(120)")


def _stubborn_daemon_proc() -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", _IGNORES_SIGTERM],
                            start_new_session=True)


def test_safe_off_finishes_inside_the_teardown_budget_with_a_trip_in_flight(capsys):
    """The station's ``_safe_off`` shape, timed, with a watchdog trip in flight.

    ``station_v0_03.live()._safe_off`` is, in order: ``release_ptt(rig)`` on the watchdog
    wrapper, then ``rig.close()`` — which is ``PttWatchdog.close()`` (stop + join)
    delegating to ``HamlibRig.close()`` (one bounded ``T 0`` + readback, then the
    daemon's SIGTERM and a bounded wait). Reproduced here rather than imported: the
    station is a frozen file and importing it drags the whole PHY in, and it is the
    *shape* the budget is about.

    The trip is placed inside the first release attempt, which is the latest it can
    happen — ``PttWatchdog.ptt_off_bounded`` disarms the wrapper when that attempt
    returns. ``op_timeout_s`` is 6.0 s here, the slowest backend ``prd_hamlib_rig.md``
    names (FT-991: 2000 ms timeout x 3 retries), which is what makes that window wide
    enough for the join to reach its ceiling.

    Measured on this shape **before** the fix: 12.0 (release) + 5.0 (join, the watchdog
    still inside its own 12.0 s release) + 3.0 (rig-close release) + 3.0 (daemon wait)
    = **23.0 s against a 20.0 s budget**. After: the watchdog's own release is bounded
    at ``RIG_CLOSE_BUDGET_S``, so it has finished by the time the join runs and the same
    path costs ~18.0 s against 25.0.
    """
    daemon = MuteDaemon()
    proc = _stubborn_daemon_proc()
    rig = HamlibRig(model="1", device="/dev/ttyFAKE",
                    op_timeout_s=6.0, unkey_timeout_s=6.0)
    rig._tcp_port = daemon.port
    rig._reconnect()
    rig._proc = proc                          # so close() believes it owns a live daemon
    wd = PttWatchdog(rig, max_key_s=5.9)
    elapsed = None
    try:
        wd.ptt(True)                          # keys for real; arms the watchdog
        assert daemon.seen[-1] == "T 1"
        t0 = time.monotonic()
        verdict = release_ptt(wd)             # the station's _safe_off, step 1
        assert verdict is PttRelease.UNVERIFIED
        assert ptt_hazard_fields(wd)["attempts"] >= 1
        assert wd.tripped is True, (
            "no trip was in flight, so this measured the easy path")
        wd.close()                            # step 2: join, then HamlibRig.close()
        elapsed = time.monotonic() - t0
    finally:
        daemon.close()
        if proc.poll() is None:               # pragma: no cover - close() reaps it
            proc.kill()
        capsys.readouterr()                   # the hazard banners are expected here

    assert elapsed <= TEARDOWN_BUDGET_S, (
        f"the station's teardown took {elapsed:.1f} s against a "
        f"{TEARDOWN_BUDGET_S:.1f} s budget — the station prints a false 'PTT MAY STILL "
        f"BE KEYED' overrun and the GUI escalates to SIGTERM mid-teardown")
    # Non-vacuity, derived: the release ladder and close()'s own bounded attempt both
    # ran to their deadlines. A teardown that returned early would satisfy any budget.
    floor = PTT_RELEASE_BUDGET_S + (RIG_CLOSE_BUDGET_S - 3.0)
    assert elapsed >= floor, (
        f"the teardown finished in {elapsed:.1f} s, under the {floor:.1f} s its bounded "
        f"steps must spend against a mute rig — the worst path was not exercised")


def test_the_gui_stop_grace_out_waits_the_measured_teardown():
    """The consumer of the constant, pinned from the other side.

    ``procs.SIGINT_GRACE_S`` is a mirrored literal (the GUI stays import-light), so the
    inequality has to be asserted somewhere that imports both. ``test_procs.py`` asserts
    it too; this is the copy that fails in the *hardware* suite if only one side moves.
    """
    procs = pytest.importorskip("scripts.gui.procs")
    assert procs.SIGINT_GRACE_S >= TEARDOWN_BUDGET_S + 1.0
