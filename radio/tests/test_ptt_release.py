"""PTT release: the transmitter must come down, and the code must know that it did.

The defect these pin is R2 (`docs/reference/engineering_review_2026-09-05.md`): un-key
was one unverified command on an inherited 0.5 s connect timeout, and a `RigError` from
it propagated out of `run_transaction`'s `finally` with the rig keyed. Worse, the
timed-out command left its reply in flight, so the *next* command read someone else's
`RPRT 0` and reported success while the rig stayed keyed — reproduced in
`scratchpad/p0/desync_probe.py` and promoted here.

Most of these run against a **stub rigctld** rather than the real one: the failure modes
that matter (a daemon that never answers `T 0`, a slow readback that poisons the stream)
cannot be produced by Hamlib's healthy dummy rig, and they are the whole point. The two
tests that need the real daemon lifecycle are skipped when `rigctld` is absent, matching
`test_hamlib_rig.py`.
"""

from __future__ import annotations

import shutil
import socket
import subprocess
import sys
import threading
import time

import numpy as np
import pytest

from radio.hardware import (
    PTT_RELEASE_BUDGET_S,
    RIG_CLOSE_BUDGET_S,
    TEARDOWN_BUDGET_S,
    HamlibRig,
    MockAudio,
    PttNotReleased,
    PttRelease,
    Rig,
    RigError,
    ptt_hazard_fields,
    release_ptt,
    run_transaction,
)

needs_rigctld = pytest.mark.skipif(shutil.which("rigctld") is None,
                                   reason="rigctld (Hamlib) not installed")


# --------------------------------------------------------------------------- #
# A stub rigctld. Speaks the extended protocol, accepts many clients (the real
# daemon is multi-client — measured — which is what makes _reconnect() and the
# watchdog's independent socket work), and can be told to stall.
# --------------------------------------------------------------------------- #
class StubDaemon:
    """Fake rigctld on a loopback port.

    ``unkey_stall_s``: ``None`` answers ``T 0`` at once; a negative value **never**
    answers it (the mute-radio case); a positive value answers after that delay.
    ``freq_delay_s`` delays the ``f`` readback — the desync scenario's slow CI-V poll.
    """

    def __init__(self, *, unkey_stall_s: float | None = None,
                 freq_delay_s: float = 0.0, keyed: bool = False) -> None:
        self.unkey_stall_s = unkey_stall_s
        self.freq_delay_s = freq_delay_s
        self.keyed = keyed
        self.seen: list[str] = []
        self.notes: list[tuple[str, object]] = []
        self.on_cmd = None                     # optional hook: cmd -> note
        self._srv = socket.socket()
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(8)
        self.port = self._srv.getsockname()[1]
        self._closed = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while not self._closed:
            try:
                conn, _ = self._srv.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn: socket.socket) -> None:
        buf = b""
        with conn:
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
                    if self.on_cmd is not None:
                        self.notes.append((cmd, self.on_cmd(cmd)))
                    try:
                        self._reply(conn, cmd)
                    except OSError:
                        return

    def _reply(self, conn: socket.socket, cmd: str) -> None:
        if cmd == "T 0":
            if self.unkey_stall_s is not None and self.unkey_stall_s < 0:
                return                                   # mute: never answers
            if self.unkey_stall_s:
                time.sleep(self.unkey_stall_s)
            self.keyed = False
            conn.sendall(b"set_ptt:\nRPRT 0\n")
        elif cmd == "T 1":
            self.keyed = True
            conn.sendall(b"set_ptt:\nRPRT 0\n")
        elif cmd == "t":
            conn.sendall(f"get_ptt:\nPTT: {int(self.keyed)}\nRPRT 0\n".encode())
        elif cmd.startswith("f"):
            time.sleep(self.freq_delay_s)
            conn.sendall(b"get_freq:\nFrequency: 14074000\nRPRT 0\n")
        else:
            conn.sendall(b"RPRT 0\n")

    def close(self) -> None:
        self._closed = True
        try:
            self._srv.close()
        except OSError:
            pass


@pytest.fixture
def stub():
    d = StubDaemon()
    yield d
    d.close()


def _rig_on(stub: StubDaemon, **kw) -> HamlibRig:
    """A HamlibRig wired to the stub through its own production connect path."""
    r = HamlibRig(model="1", device="/dev/ttyFAKE", **kw)
    r._tcp_port = stub.port
    r._reconnect()
    r._disable_cache()          # as start() does: a readback must reach the radio, not rigctld's cache
    return r


def _sleeper() -> subprocess.Popen:
    """A stand-in daemon process — something with a pid to SIGTERM."""
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                            start_new_session=True)


# --------------------------------------------------------------------------- #
# B1 — one timeout value stopped doing two jobs
# --------------------------------------------------------------------------- #
@needs_rigctld
def test_socket_op_timeout_is_not_the_connect_timeout():
    """0.5 s is a connect *poll*; it was also every later command's deadline (R2).

    A CI-V un-key at 9600 baud, a loaded Pi or a rig mid-retry overruns 0.5 s, and the
    resulting RigError came out of run_transaction's finally with the rig keyed."""
    r = HamlibRig(model="1", device="/dev/null")
    r.start()
    try:
        assert r._sock.gettimeout() == pytest.approx(r.op_timeout_s)
        assert r.op_timeout_s == 3.0 and r.unkey_timeout_s == 6.0
        assert r.daemon_pid == r._proc.pid and r.daemon_port == r._tcp_port
    finally:
        r.close()


# --------------------------------------------------------------------------- #
# B2 — release_ptt's three verdicts
# --------------------------------------------------------------------------- #
def test_release_ptt_confirms_via_get_ptt(stub):
    r = _rig_on(stub)
    try:
        r.ptt(True)
        assert stub.keyed is True
        assert release_ptt(r) is PttRelease.CONFIRMED
        assert stub.seen[-2:] == ["T 0", "t"]        # commanded, then verified
        assert stub.keyed is False and r.get_ptt() is False
    finally:
        r._drop_socket()


def test_release_ptt_reports_unverified_on_a_stalled_rig(capsys):
    """The required failure path: a rig that takes the key-up and then goes mute.

    Promoted from `scratchpad/p0/stall_probe.py`. Today's code raises RigError out of
    `ptt(False)` and nothing anywhere reports that the transmitter may be latched."""
    stub = StubDaemon(unkey_stall_s=-1.0)            # answers T 1 / t, never T 0
    try:
        r = _rig_on(stub, op_timeout_s=0.3, unkey_timeout_s=0.3)
        r.ptt(True)
        assert stub.keyed is True
        verdict = release_ptt(r, deadline_s=1.0)
        assert verdict is PttRelease.UNVERIFIED
        assert stub.keyed is True                    # the truth on the wire
        out = capsys.readouterr()
        assert "PTT MAY STILL BE KEYED" in out.out
        assert "rigctl" in out.out and "T 0" in out.out    # both recovery routes
        assert "PTT MAY STILL BE KEYED" in out.err         # stdout AND stderr
        f = ptt_hazard_fields(r)
        assert f["device"] == "/dev/ttyFAKE" and f["attempts"] >= 1
        assert f["last_error"]
    finally:
        stub.close()


def test_release_ptt_respects_its_deadline():
    """The constant the GUI's SIGINT grace is derived from — pin it.

    `SIGINT_GRACE_S >= TEARDOWN_BUDGET_S + 1.0` is only meaningful if release_ptt
    actually stops at its deadline, so this is the tripwire under that tripwire."""
    stub = StubDaemon(unkey_stall_s=-1.0)
    try:
        r = _rig_on(stub, op_timeout_s=0.4, unkey_timeout_s=0.4)
        r.ptt(True)
        t0 = time.monotonic()
        assert release_ptt(r, deadline_s=1.5) is PttRelease.UNVERIFIED
        assert time.monotonic() - t0 <= 1.5 + 1.0
    finally:
        stub.close()


def test_release_ptt_assumes_on_a_rig_with_no_readback():
    """SerialPttRig / VoxRig / CatRig cannot produce evidence, so the verdict says so.

    ASSUMED is not a failure — it is the honest ceiling for that wiring, and it must
    not raise PttNotReleased or the whole hardware-PTT family stops working."""
    class NoReadback(Rig):
        def __init__(self) -> None:
            self.events: list[bool] = []

        def ptt(self, on: bool) -> None:
            self.events.append(on)

    rig = NoReadback()
    assert release_ptt(rig) is PttRelease.ASSUMED
    assert rig.events == [False]


def test_timed_out_command_does_not_desync_the_next_one():
    """A slow readback must not let the next command read *its* reply as success.

    `scratchpad/p0/desync_probe.py`: `get_frequency()` times out, its `RPRT 0` arrives
    later, and the following `ptt(False)` consumed it and reported the rig un-keyed
    while the rig was still keyed. The fix drops the socket on timeout, so the stale
    reply is unreachable and the retry runs on a fresh stream."""
    stub = StubDaemon(freq_delay_s=0.8, unkey_stall_s=-1.0, keyed=True)
    try:
        r = _rig_on(stub, op_timeout_s=0.3, unkey_timeout_s=0.3)
        with pytest.raises(RigError):
            r.get_frequency()
        assert r._sock is None and r._poisoned is True    # stale reply unreachable
        verdict = release_ptt(r, deadline_s=1.2)
        assert verdict is not PttRelease.CONFIRMED
        assert stub.keyed is True                          # and it really is still keyed
    finally:
        stub.close()


def test_release_ptt_reconnects_and_succeeds_on_the_retry():
    """The reconnect is not decoration: it is what makes attempt 2 mean anything.

    The stub stalls `T 0` past the first attempt's timeout and answers within the
    second's, so a CONFIRMED here can only have come from a clean second stream."""
    stub = StubDaemon(unkey_stall_s=0.5, keyed=True)
    try:
        r = _rig_on(stub, op_timeout_s=0.2, unkey_timeout_s=2.0)
        first = r._sock
        assert release_ptt(r, deadline_s=6.0) is PttRelease.CONFIRMED
        assert stub.keyed is False
        assert r._sock is not None and r._sock is not first
    finally:
        stub.close()


# --------------------------------------------------------------------------- #
# B3 — run_transaction fails closed
# --------------------------------------------------------------------------- #
def test_run_transaction_raises_when_ptt_release_is_unverified(capsys):
    """Fail closed: the loop must not key again over a possibly-latched transmitter."""
    class StuckRig(Rig):
        model, device, ptt_type = "3073", "/dev/cu.stuck", "RTS"

        def ptt(self, on: bool) -> None:
            if not on:
                raise RigError("serial write failed")

    rig = StuckRig()
    with pytest.raises(PttNotReleased):
        run_transaction(np.ones(10), 8000.0, rig, MockAudio())
    out = capsys.readouterr()
    assert "PTT MAY STILL BE KEYED" in out.out
    assert "/dev/cu.stuck" in out.out


def test_run_transaction_records_at_record_fs_when_given():
    """`record_fs` exists because the ladder spans two sample rates: a burst plays at
    the rung's rate while the capture is taken at the widest rate on the ladder."""
    dev = MockAudio(device_fs=48000.0)
    got = run_transaction(np.zeros(4000), 4000.0, _QuietRig(), dev,
                          record_seconds=0.25, record_fs=48000.0)
    assert got.size == 12000                      # 0.25 s at 48 kHz, not at 4 kHz


class _QuietRig(Rig):
    def ptt(self, on: bool) -> None:
        pass


# --------------------------------------------------------------------------- #
# B4 — close(): verify first, kill the daemon regardless (D-3 rules 2-3)
# --------------------------------------------------------------------------- #
def test_close_verifies_before_killing_the_daemon(stub):
    """Replaces the old test, which only proved the daemon died.

    The safety ordering is that PTT drops *while the daemon still holds the port*, and
    the un-key is now verified rather than sent into a discarded `recv(256)`. The stub
    notes, per command, whether the daemon process was still alive when it arrived."""
    proc = _sleeper()
    r = _rig_on(stub)
    r._proc = proc
    stub.on_cmd = lambda cmd: proc.poll() is None
    try:
        r.ptt(True)
        r.close()
        cmds = [c for c, _ in stub.notes]
        assert cmds[-2:] == ["T 0", "t"]
        assert all(alive for c, alive in stub.notes if c in ("T 0", "t")), (
            "un-key reached the daemon only after it had been killed")
        assert r.unkey_verified is True
        assert proc.poll() is not None and r._sock is None
        r.close()                                  # idempotent
    finally:
        if proc.poll() is None:
            proc.kill()


def test_close_kills_the_daemon_even_when_unverified(capsys):
    """D-3 rule 3, and the reason for it.

    Stopping rigctld closes the serial fd, which drops RTS/DTR hardware PTT outright
    and frees the port so the operator's own `rigctl -m <model> -r <device> T 0` can
    get in — which an orphaned daemon holding the port makes impossible."""
    stub = StubDaemon(unkey_stall_s=-1.0, keyed=True)
    proc = _sleeper()
    try:
        r = _rig_on(stub, op_timeout_s=0.3, unkey_timeout_s=0.3)
        r._proc = proc
        r.close()
        assert r.unkey_verified is False
        assert proc.poll() is not None
        assert "PTT MAY STILL BE KEYED" in capsys.readouterr().out
    finally:
        stub.close()
        if proc.poll() is None:
            proc.kill()


def test_close_stays_inside_its_budget():
    """An operator pressing Stop on a possibly-keyed transmitter must not wait a
    minute. close() does NOT re-run release_ptt's ladder (D-4)."""
    stub = StubDaemon(unkey_stall_s=-1.0, keyed=True)
    proc = _sleeper()
    try:
        r = _rig_on(stub)                          # default 3.0 s op timeout
        r._proc = proc
        t0 = time.monotonic()
        r.close()
        assert time.monotonic() - t0 <= RIG_CLOSE_BUDGET_S + 1.0
    finally:
        stub.close()
        if proc.poll() is None:
            proc.kill()


def test_teardown_budget_covers_every_bounded_step_the_teardown_takes():
    """Derive the budget from the code, never restate it as a literal.

    The test this replaces asserted ``TEARDOWN_BUDGET_S == 12.0 + 6.0 + 2.0`` and
    ``== 20.0`` — literal against literal, so it passed on a budget that was **3.0 s
    short**: the sum omitted ``PttWatchdog.close()``'s join, which is not free when a
    trip is in flight (the watchdog thread is then inside its own release). The station
    printed "teardown overran … PTT MAY STILL BE KEYED" on that path and the GUI
    escalated to SIGTERM mid-teardown, both false alarms.

    So: read the deadlines out of the signatures and assert the **inequality**. Adding a
    bounded step to the teardown without adding its term here fails."""
    import inspect

    from radio import hardware as hw

    rel = inspect.signature(hw.release_ptt).parameters
    derived = (rel["deadline_s"].default        # station _safe_off's release_ptt
               + hw.WATCHDOG_JOIN_BUDGET_S      # PttWatchdog.close()'s thread join
               + hw.RIG_CLOSE_BUDGET_S)         # HamlibRig.close(): T 0 + daemon wait
    assert hw.TEARDOWN_BUDGET_S >= derived, (
        f"teardown budget {hw.TEARDOWN_BUDGET_S} s does not cover the "
        f"{derived} s the bounded steps can actually spend")
    # The release's default IS the budget constant — a signature default that drifted
    # from the constant would make the derivation above silently wrong.
    assert rel["deadline_s"].default == hw.PTT_RELEASE_BUDGET_S
    # And close()'s own bounded release fits inside the rig-close term it is charged to.
    assert RIG_CLOSE_BUDGET_S - 3.0 > 0.0


# --------------------------------------------------------------------------- #
# P1 1.14 / 1.15 — one command, one socket; and close() un-keys a poisoned rig
# --------------------------------------------------------------------------- #
def test_send_raises_rigerror_when_the_socket_is_dropped_underneath_it():
    """`_send` re-read ``self._sock`` on every loop iteration, so a concurrent
    ``_drop_socket()`` (what the watchdog's ``_reconnect`` did) landing between two
    iterations dereferenced ``None`` and escaped as an **AttributeError** — a type no
    caller catches, out of the transport the un-key path depends on.

    The window is narrow and the natural race loses (a thread already parked in
    ``recv`` is not woken by another thread's ``close``), so it is forced open here with
    a shim that drops the rig's reference on its way out of ``recv`` — exactly where the
    other thread's drop would land. What is asserted is the exception *type* the caller
    sees: a bounded ``RigError``, never ``AttributeError``.
    """
    class Shim:
        """A socket that behaves like a real one once closed: recv raises OSError."""

        def __init__(self, rig) -> None:
            self.rig, self.n, self.closed = rig, 0, False

        def settimeout(self, t):
            pass

        def sendall(self, b):
            pass

        def recv(self, n):
            if self.closed:
                raise OSError(9, "Bad file descriptor")
            self.n += 1
            out = b"Frequency: 14" if self.n == 1 else b"074000\nRPRT 0\n"
            self.rig._drop_socket()          # the other thread, in the window
            return out

        def close(self):
            self.closed = True

    rig = HamlibRig(model="1", device="/dev/ttyFAKE", op_timeout_s=1.0)
    rig._tcp_port = 1
    rig._sock = Shim(rig)                    # type: ignore[assignment]
    with pytest.raises(RigError):
        rig._send("f")


def test_release_ptt_does_not_waste_its_first_attempt_on_a_poisoned_rig(stub):
    """A poisoned rig's first attempt raised before anything reached the wire.

    That is the state a rig is in exactly when it matters — a timed-out command dropped
    the socket — and it is what made ``close()``'s single attempt (D-4: the operator
    must not pay for the release ladder twice) inert. Today: UNVERIFIED."""
    r = _rig_on(stub, op_timeout_s=1.0, unkey_timeout_s=1.0)
    try:
        r.ptt(True)
        assert stub.keyed is True
        r._drop_socket()                     # what _send does on a timeout
        r._poisoned = True
        assert release_ptt(r, deadline_s=3.0, attempts=1) is PttRelease.CONFIRMED
        assert stub.keyed is False
        assert r.last_ptt_release_attempts == 1
    finally:
        r._drop_socket()


def test_out_of_band_release_never_touches_the_main_socket():
    """The watchdog's release must be invisible to the transport the main thread owns.

    A release that times out is the hard case: it must not drop, replace or poison
    ``_sock``, because the main thread is *using* it. Snapshot both across the call."""
    stub = StubDaemon(unkey_stall_s=-1.0, keyed=True)     # never answers T 0
    try:
        r = _rig_on(stub, op_timeout_s=0.3, unkey_timeout_s=0.3)
        before = r._sock
        assert before is not None and r._poisoned is False
        verdict = release_ptt(r, out_of_band=True, deadline_s=1.0, attempts=1)
        assert verdict is PttRelease.UNVERIFIED
        assert r._sock is before, "the OOB release replaced the main thread's socket"
        assert r._poisoned is False, "the OOB release poisoned the main transport"
        assert stub.keyed is True                          # the truth on the wire
        r._drop_socket()
    finally:
        stub.close()


def test_close_unkeys_a_poisoned_rig_before_killing_the_daemon(stub):
    """The guard used to be ``if self._sock is not None``, which skipped the un-key on
    the one rig state most likely to be latched keyed. It is now a condition on whether
    an un-key is *possible* — the daemon — and ``release_ptt`` repairs the transport
    first. Asserted from a **third** connection, so the evidence is not the rig's own."""
    proc = _sleeper()
    r = _rig_on(stub, op_timeout_s=1.0, unkey_timeout_s=1.0)
    r._proc = proc
    snoop = None
    try:
        r.ptt(True)
        assert stub.keyed is True
        snoop = socket.create_connection(("127.0.0.1", stub.port), timeout=2.0)
        r._drop_socket()
        r._poisoned = True
        r.close()
        assert r.unkey_verified is True
        snoop.settimeout(2.0)
        snoop.sendall(b"+t\n")
        buf = b""
        while b"RPRT" not in buf:
            buf += snoop.recv(4096)
        assert "PTT: 0" in buf.decode(errors="replace")     # today: PTT: 1
        assert proc.poll() is not None
    finally:
        if snoop is not None:
            snoop.close()
        if proc.poll() is None:
            proc.kill()


def test_close_skips_the_unkey_when_the_daemon_is_already_dead(stub):
    """The replacement guard must not busy-retry into a daemon that cannot answer.

    With the daemon gone the socket is worthless: nothing can carry a ``T 0``, and the
    operator's route is the direct serial ``rigctl`` the hazard banner names. So this
    path spends none of the budget."""
    proc = _sleeper()
    proc.kill()
    proc.wait(timeout=5)
    r = _rig_on(stub)
    r._proc = proc
    seen_before = len(stub.seen)
    t0 = time.monotonic()
    r.close()
    assert time.monotonic() - t0 <= 1.0
    assert len(stub.seen) == seen_before, (
        "close() sent commands to a daemon it knew was dead")
    assert r._sock is None


def test_start_failure_unkeys_before_tearing_down():
    """``start()``'s own comment: "the rig may have come up keyed from a previous
    session, and un-keying needs the daemon that still holds the port" — which is why it
    calls ``close()`` and not ``_kill_daemon()``. When ``set_mode_on_start`` fails by
    *timing out*, ``_send`` drops and poisons the socket, and the old ``_sock is not
    None`` guard then defeated exactly that promise: no ``T 0`` was ever sent.

    The daemon here is a stub that answers everything except ``M`` (the mute-mode-set
    case), spawned through the rig's own ``_spawn_argv`` so ``start()`` runs unmodified.
    """
    stub_src = (
        "import socket,sys,threading\n"
        "port=int(sys.argv[1]); log=open(sys.argv[2],'a',buffering=1)\n"
        "srv=socket.socket(); srv.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)\n"
        "srv.bind(('127.0.0.1',port)); srv.listen(8)\n"
        "def cl(c):\n"
        "    buf=b''\n"
        "    while True:\n"
        "        ch=c.recv(4096)\n"
        "        if not ch: return\n"
        "        buf+=ch\n"
        "        while b'\\n' in buf:\n"
        "            ln,buf=buf.split(b'\\n',1); cmd=ln.decode().lstrip('+').strip()\n"
        "            if not cmd: continue\n"
        "            log.write(cmd+'\\n')\n"
        "            if cmd.startswith('M'): continue\n"
        "            if cmd=='t': c.sendall(b'get_ptt:\\nPTT: 0\\nRPRT 0\\n')\n"
        "            elif cmd.startswith('m'): c.sendall(b'get_mode:\\nMode: USB\\nRPRT 0\\n')\n"
        "            else: c.sendall(b'RPRT 0\\n')\n"
        "while True:\n"
        "    c,_=srv.accept(); threading.Thread(target=cl,args=(c,),daemon=True).start()\n"
    )

    import tempfile
    from pathlib import Path

    log = Path(tempfile.mkdtemp()) / "cmds.txt"
    log.write_text("")

    class StubDaemonRig(HamlibRig):
        def _spawn_argv(self, tcp_port: int) -> list[str]:
            return [sys.executable, "-c", stub_src, str(tcp_port), str(log)]

    r = StubDaemonRig(model="1", device="/dev/ttyFAKE", set_mode_on_start="PKTUSB",
                      op_timeout_s=0.4, unkey_timeout_s=0.4)
    try:
        with pytest.raises(RigError):
            r.start()
        cmds = log.read_text().splitlines()
        assert any(c.strip() == "T 0" for c in cmds), (
            f"no un-key reached the daemon before it was killed: {cmds}")
        assert r._proc is None or r._proc.poll() is not None
    finally:
        if r._proc is not None and r._proc.poll() is None:     # pragma: no cover
            r._kill_daemon()


# --------------------------------------------------------------------------- #
# B1 — the set_mode_on_start leak
# --------------------------------------------------------------------------- #
@needs_rigctld
def test_set_mode_on_start_failure_leaves_no_daemon():
    """A half-started rig must not linger holding the port for the next session.

    `close()` rather than `_kill_daemon()`: the rig may have come up keyed from a
    previous session, and un-keying needs the daemon that still holds the port.

    The rejection is injected rather than provoked with a bad mode string: Hamlib's
    dummy rig answers `M <anything> 0` with RPRT 0 (measured — `NOPE` and `XYZZY` both
    succeed), so only a rig with a real mode list can refuse, and that is the §5 bench
    gate, not a unit test. What is under test here is the guard, not Hamlib."""
    class RefusesMode(HamlibRig):
        def set_mode(self, mode, passband=None):
            raise RigError(f"rigctld 'M {mode}' failed (RPRT -9)")

    r = RefusesMode(model="1", device="/dev/null", set_mode_on_start="PKTUSB")
    with pytest.raises(RigError):
        r.start()
    assert r._proc is None or r._proc.poll() is not None
    with pytest.raises(OSError):                   # nothing is listening any more
        socket.create_connection(("127.0.0.1", r._tcp_port), timeout=0.5)


# --------------------------------------------------------------------------- #
# A release on a rig the teardown already closed (2026-09-13 x3, 2026-09-14 legacy_s1)
# --------------------------------------------------------------------------- #
# On both bench runs the harness SIGTERMed a responder mid-transmit. The station's signal
# teardown un-keyed, read PTT back as off (logged `ptt_release: confirmed`), closed the rig and
# killed rigctld. `sys.exit(0)` then unwound through the interrupted `run_transaction`, whose
# `finally` called `release_ptt` again on the closed rig. Nothing could reach the dead daemon,
# so every attempt failed with "rigctld transport not started" and the hazard banner printed
# twice for a transmitter that had been verified down. A false hazard banner is not harmless:
# `release_ptt`'s own docstring names it as what trains an operator to ignore the real one.
from radio.hardware import PttWatchdog  # noqa: E402


def test_release_after_a_verified_close_is_confirmed_without_a_banner(stub, capsys):
    proc = _sleeper()
    r = _rig_on(stub)
    r._proc = proc
    try:
        r.ptt(True)
        assert release_ptt(r) is PttRelease.CONFIRMED
        r.close()
        stub.close()                                  # the real daemon dies with close()
        capsys.readouterr()
        seen = len(stub.seen)
        assert release_ptt(r) is PttRelease.CONFIRMED
        assert "PTT MAY STILL BE KEYED" not in capsys.readouterr().out
        assert len(stub.seen) == seen, "a closed rig must not be sent commands"
    finally:
        if proc.poll() is None:
            proc.kill()


def test_release_after_closing_a_rig_that_never_verified_still_banners(capsys):
    stub = StubDaemon(unkey_stall_s=-1.0, keyed=False)
    proc = _sleeper()
    try:
        r = _rig_on(stub, op_timeout_s=0.3, unkey_timeout_s=0.3)
        r._proc = proc
        r.ptt(True)                                   # keyed; the un-key will never answer
        r.close()
        stub.close()
        assert "PTT MAY STILL BE KEYED" in capsys.readouterr().out
        assert release_ptt(r, deadline_s=1.0) is PttRelease.UNVERIFIED
        assert "PTT MAY STILL BE KEYED" in capsys.readouterr().out
    finally:
        stub.close()
        if proc.poll() is None:
            proc.kill()


def test_teardown_during_a_transmission_does_not_raise_a_false_hazard(stub, capsys):
    """The field path: SIGTERM lands mid-transmit, the handler releases, verifies and closes,
    then `sys.exit` unwinds through `run_transaction`'s `finally` on the watchdog wrapper."""
    proc = _sleeper()
    r = _rig_on(stub)
    r._proc = proc
    wd = PttWatchdog(r, max_key_s=30.0)

    class _InterruptedDevice:
        def play(self, audio, fs):
            assert release_ptt(wd) is PttRelease.CONFIRMED   # the signal handler's release
            wd.close()
            stub.close()
            raise SystemExit(0)

        def record(self, seconds, fs):                       # pragma: no cover - unreachable
            raise AssertionError("record after an interrupted transmit")

    try:
        with pytest.raises(SystemExit):
            run_transaction(np.zeros(800), 8000.0, wd, _InterruptedDevice())
        assert "PTT MAY STILL BE KEYED" not in capsys.readouterr().out
        assert stub.keyed is False
    finally:
        if proc.poll() is None:
            proc.kill()


# --------------------------------------------------------------------------- #
# rigctld's state cache made the PTT readback an echo (traced 2026-09-14, Hamlib 4.7.2)
# --------------------------------------------------------------------------- #
class _NoCacheControlDaemon(StubDaemon):
    """A daemon that rejects `\\set_cache` (an older Hamlib, or a backend without the command)."""

    def _reply(self, conn, cmd):
        if cmd.startswith("\\set_cache"):
            conn.sendall(b"RPRT -11\n")
        else:
            super()._reply(conn, cmd)


def test_start_path_disables_the_rigctld_cache_so_readback_reaches_the_radio(stub):
    r = HamlibRig(model="1", device="/dev/ttyFAKE")
    r._tcp_port = stub.port
    r._reconnect()
    assert r.ptt_readback_fresh is False            # nothing proved fresh before the command
    r._disable_cache()
    assert "\\set_cache 0" in stub.seen and r.ptt_readback_fresh is True
    r.ptt(True)
    assert release_ptt(r) is PttRelease.CONFIRMED
    assert r._key_state == "unkeyed_verified"


def test_a_cached_readback_is_never_reported_as_confirmed():
    stub = _NoCacheControlDaemon()
    try:
        r = _rig_on(stub)                           # _rig_on sends \set_cache 0; this daemon rejects it
        assert r.ptt_readback_fresh is False
        r.ptt(True)
        assert release_ptt(r) is PttRelease.ASSUMED, "a readback that may be cached is not evidence"
        r.get_ptt()
        assert r._key_state == "keyed", "a stale readback must not record the rig as verified unkeyed"
    finally:
        stub.close()
