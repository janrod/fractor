"""The PTT watchdog: the only thing that can un-key a *blocked* main thread.

todo 0.4 / R2. The hazard is not a slow loop — it is a main thread stopped dead inside
`dev.play()` (PortAudio, no timeout) or inside `HamlibRig._send` (measured 13.44 s
against a mute rig). A deadline checked in the station loop cannot fire in either case,
which is why this is a thread and not a comparison (build_spec D-8).

What makes it work is a property of the architecture rather than of the code: rigctld is
multi-client, so the watchdog's `release_ptt` runs `out_of_band` — a private connection
per command — and un-keys while the main thread is still stuck on the shared one. A
serial TNC has no equivalent, and there the release falls back to the bounded hooks.
"""

from __future__ import annotations

import shutil
import socket
import threading
import time

import numpy as np
import pytest

from radio.hardware import (
    AudioDevice,
    HamlibRig,
    MockRig,
    PttWatchdog,
    Rig,
    TxArmError,
    run_transaction,
)

from radio.tests.hamlib_probe import needs_dummy_ptt  # noqa: E402

needs_rigctld = pytest.mark.skipif(shutil.which("rigctld") is None,
                                   reason="rigctld (Hamlib) not installed")


class _HangingAudio(AudioDevice):
    """A sound card whose `play` blocks — the PortAudio failure mode, in one class."""

    def __init__(self, rig, hang_s: float) -> None:
        self.rig = rig
        self.hang_s = hang_s
        self.events_during_play: list = []

    def play(self, audio, fs) -> None:
        time.sleep(self.hang_s)
        # Snapshot BEFORE returning: the whole claim is that PTT came down while the
        # main thread was still inside this call.
        self.events_during_play = list(self.rig.events)

    def record(self, seconds, fs):
        return np.zeros(int(round(seconds * fs)))


def test_watchdog_drops_ptt_when_the_main_thread_hangs():
    rig = MockRig()
    wd = PttWatchdog(rig, max_key_s=0.4)
    dev = _HangingAudio(rig, hang_s=1.2)
    try:
        run_transaction(np.ones(10), 8000.0, wd, dev)
        assert ("ptt", False) in dev.events_during_play, (
            "PTT was still keyed when play() returned — the watchdog never fired")
        assert wd.tripped is True
    finally:
        wd.close()


def test_watchdog_latches_until_rearm():
    """A key-down that ran past its bound with the main thread unable to stop it means
    the next thing to do is not transmit again. Cleared only by an explicit rearm."""
    rig = MockRig()
    wd = PttWatchdog(rig, max_key_s=0.2)
    try:
        wd.ptt(True)
        deadline = time.monotonic() + 3.0
        while not wd.tripped and time.monotonic() < deadline:
            time.sleep(0.02)
        assert wd.tripped is True
        with pytest.raises(TxArmError):
            wd.ptt(True)
        wd.rearm()
        assert wd.tripped is False
        wd.ptt(True)                    # keys again after the explicit rearm
        wd.ptt(False)
    finally:
        wd.close()


def test_watchdog_does_not_trip_a_normal_keydown():
    """The no-false-trip soak. `max_key_s` is a bound, not a measurement, and the thing
    that justifies the 1.5x + 5 s margin is that ordinary traffic never reaches it."""
    rig = MockRig()
    wd = PttWatchdog(rig, max_key_s=1.0)
    total = 0.0
    try:
        for _ in range(200):
            t0 = time.monotonic()
            wd.ptt(True)
            time.sleep(0.002)
            wd.ptt(False)
            total += time.monotonic() - t0
        assert wd.tripped is False
        assert rig.events.count(("ptt", False)) == 200
        assert wd.tx_total_s == pytest.approx(total, rel=0.10)
    finally:
        wd.close()


class _NoPreflightRig(Rig):
    """A rig with PTT and nothing else -- VoxRig/SerialPttRig's shape.

    `MockRig` used to stand in here, but it now carries the optional CAT state the
    station's preflight gate is tested against (todo 0.8), so it HAS a `preflight`
    (one that returns None when no mode was declared). The property under test is the
    delegation being truthful, so the stand-in has to be a rig that genuinely lacks the
    attribute.
    """

    def ptt(self, on: bool) -> None:
        pass


def test_watchdog_forwards_attribute_lookups_and_hasattr():
    """The `__getattr__` hazard: a wrapper that answered every lookup would silently
    arm the station's preflight gate on a rig that has no preflight."""
    assert hasattr(PttWatchdog(_NoPreflightRig()), "preflight") is False
    hamlib = HamlibRig(model="1", device="/dev/null")
    wrapped = PttWatchdog(hamlib)
    assert hasattr(wrapped, "preflight") is True
    assert wrapped.model == "1" and wrapped.device == "/dev/null"
    assert wrapped.op_timeout_s == hamlib.op_timeout_s
    # `rig` itself must not route through __getattr__, or lookup recurses forever.
    assert wrapped.rig is hamlib
    with pytest.raises(AttributeError):
        _ = PttWatchdog(_NoPreflightRig()).no_such_attribute


def test_max_key_s_covers_the_live_ladder():
    """The D-8 derivation, at both operating points that can fly.

    `max_key_s = 1.5 * max(cfg.max_burst_s, worst_frame_s) + 5.0`, where `worst_frame_s`
    is the longest single frame the *configured* ladder can key. The bound must clear
    the real ceiling on the default (anchor-rate, coherent-only) ladder AND with
    `--allow-cross-fs`, which admits the 4 kHz crawl rungs — 14.6-45.8 s frames against
    the anchor's 1.32 s. Stated with the configuration per CLAUDE.md: a single number
    here would be meaningless.

    Since A8's CW ID (2026-09-27) the station's bound also carries one ID and its gap inside
    the 1.5x (a key-down may lead with the ID): +8.8 s for a 5.6 s ID, so 36.3 s on the
    default ladder at JA1CALL. That term is pinned against the station itself in
    `scripts/tests/test_station_cw_id.py`; this test keeps the burst/frame half of D-8."""
    from arq.link import AdaptiveLink
    from arq.phy import RungLink, session_rungs
    from arq.turn import TurnConfig

    max_burst_s = TurnConfig().max_burst_s
    full = session_rungs()
    anchor_fs = RungLink(full[0]).fs
    default_ladder = [r for r in full if RungLink(r).fs == anchor_fs]
    assert len(default_ladder) < len(full), "the ladder no longer spans two rates"

    got = {}
    for name, rungs in (("default", default_ladder), ("--allow-cross-fs", full)):
        link = AdaptiveLink(rungs=rungs)
        worst = max(link.link(r).frame_airtime_s for r in rungs)
        max_key_s = 1.5 * max(max_burst_s, worst) + 5.0
        assert max_key_s > max(max_burst_s, worst), name
        got[name] = max_key_s
    # D-8's operating points. The default ladder is bounded by max_burst_s (15.0 s);
    # --allow-cross-fs is bounded by rung 6's crawl DATA frame instead: 45.804 s at L192
    # (73.7 s bound) and 53.868 s since rung 6 went to L384 (owner gate 10, 2026-09-28,
    # `per_rung_preamble_2026-09-28.md`): 1.5 * 53.868 + 5 = 85.8 s; and 45.756 s since its P9
    # re-point (owner gate 2026-10-02, same L384, m=8 R2 payload): 1.5 * 45.756 + 5 = 73.6 s.
    assert got["default"] == pytest.approx(27.5, abs=0.1)
    assert got["--allow-cross-fs"] == pytest.approx(73.634, abs=0.2)


def test_expect_key_only_tightens_the_bound():
    """A caller that declares a wrong burst length can make the watchdog stricter,
    never laxer — so a mis-wired `expect_key` cannot disable the safety net."""
    wd = PttWatchdog(MockRig(), max_key_s=30.0)
    try:
        wd.expect_key(1000.0)
        wd.ptt(True)
        assert wd._deadline is not None
        assert wd._deadline - time.monotonic() <= 30.0 + 0.1
        wd.ptt(False)
        wd.expect_key(0.5)
        wd.ptt(True)
        assert wd._deadline - time.monotonic() <= 1.5 * 0.5 + 5.0 + 0.1
        wd.ptt(False)
    finally:
        wd.close()


def test_close_stops_the_thread_and_closes_the_rig():
    class ClosableRig(MockRig):
        closed = False

        def close(self):
            type(self).closed = True

    wd = PttWatchdog(ClosableRig(), max_key_s=5.0)
    wd.ptt(True)
    wd.ptt(False)
    thread = wd._thread
    wd.close()
    assert ClosableRig.closed is True
    assert thread is not None and not thread.is_alive()


@needs_rigctld
@needs_dummy_ptt
def test_watchdog_release_uses_an_independent_connection():
    """The architectural claim, exercised against the real daemon.

    The main thread's socket is modelled as unusable (dropped and poisoned — what
    `_send` does to it on a timeout, and the state it is in while the main thread is
    blocked on it). The watchdog must still un-key, which it can only do by opening its
    own connection: rigctld is multi-client. Asserted from a *third* connection, so the
    readback does not come from the watchdog's own socket."""
    rig = HamlibRig(model="1", device="/dev/null", op_timeout_s=1.0)
    rig.start()
    released = threading.Event()
    wd = PttWatchdog(rig, max_key_s=0.3, on_trip=lambda _r: released.set())
    snoop = None
    try:
        wd.ptt(True)
        snoop = socket.create_connection(("127.0.0.1", rig.daemon_port), timeout=2.0)
        old = rig._sock
        rig._drop_socket()                       # the main thread's socket is gone
        rig._poisoned = True
        # on_trip fires AFTER the release, so this waits for the un-key rather than
        # for the latch (which is set first, deliberately: it must block a re-key
        # before the release is even attempted).
        assert released.wait(8.0), "the watchdog never completed a release"
        assert wd.tripped is True
        snoop.settimeout(2.0)
        snoop.sendall(b"+t\n")
        buf = b""
        while b"RPRT" not in buf:
            buf += snoop.recv(4096)
        assert "PTT: 0" in buf.decode(errors="replace")
        assert rig._sock is not None and rig._sock is not old   # it reconnected
    finally:
        if snoop is not None:
            snoop.close()
        wd.close()


# --------------------------------------------------------------------------- #
# P1 1.14 — the watchdog must not share the main thread's socket.
#
# `test_watchdog_release_uses_an_independent_connection` above models the main
# thread as having ALREADY dropped and poisoned the socket, so the two threads never
# contend: it proves the daemon is multi-client, not that the watchdog is safe against
# a LIVE main thread. This is that missing case, against a stub daemon whose replies
# are distinguishable per command.
# --------------------------------------------------------------------------- #
class _RaceDaemon:
    """A stub rigctld whose answers name the command that produced them.

    ``T 0`` -> ``RPRT -5`` (the un-key really failed) and ``t`` -> ``PTT: 1`` (the rig
    really is still keyed), so a watchdog that reports anything better than UNVERIFIED
    can only have read evidence from a *different* command. ``f`` answers slowly, which
    is what parks the main thread inside ``_send``'s recv loop.
    """

    def __init__(self, freq_delay_s: float = 0.5) -> None:
        self.freq_delay_s = freq_delay_s
        self._srv = socket.socket()
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(16)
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
                    if cmd == "T 0":
                        reply = b"RPRT -5\n"
                    elif cmd == "t":
                        reply = b"get_ptt:\nPTT: 1\nRPRT 0\n"
                    elif cmd.startswith("f"):
                        time.sleep(self.freq_delay_s)
                        reply = b"get_freq:\nFrequency: 14074000\nRPRT 0\n"
                    else:
                        reply = b"RPRT 0\n"
                    try:
                        conn.sendall(reply)
                    except OSError:
                        return

    def close(self) -> None:
        self._closed = True
        try:
            self._srv.close()
        except OSError:
            pass


def test_watchdog_release_does_not_share_the_main_threads_socket(capsys):
    """A trip while the main thread is genuinely blocked inside ``_send``.

    Measured before the fix: the replies rotated by one command in **11 of 20** trials,
    and the watchdog then returned ASSUMED — a CONFIRMED-class verdict that prints NO
    hazard banner — on a rig answering ``PTT: 1``. That is a false all-clear on the one
    path whose whole job is to un-key a transmitter nothing else can reach.

    Three assertions, because the defect can surface at either end: the watchdog's
    verdict, the banner it owes the operator, and the answer the *main* thread got back.
    Repeated because the interleaving is nondeterministic — one trial is a coin flip.
    """
    from radio import hardware as hw

    trials = 20
    daemon = _RaceDaemon(freq_delay_s=0.5)
    verdicts: list = []
    main_fields: list = []
    banners = 0
    real_release = hw.release_ptt
    try:
        for _ in range(trials):
            seen: list = []

            def spy(rig, **kw):
                out = real_release(rig, **kw)
                seen.append((out, kw))
                return out

            rig = HamlibRig(model="1", device="/dev/ttyFAKE",
                            op_timeout_s=1.0, unkey_timeout_s=1.0)
            rig._tcp_port = daemon.port
            rig._reconnect()
            wd = PttWatchdog(rig, max_key_s=0.25)
            got: dict = {}

            def main_thread() -> None:
                try:
                    got["reply"] = rig._send("f")
                except Exception as e:                        # noqa: BLE001
                    got["reply"] = (None, {"_exc": type(e).__name__})

            hw.release_ptt = spy
            try:
                wd.ptt(True)                                  # arms; T 1 over _sock
                t = threading.Thread(target=main_thread)
                t.start()
                time.sleep(0.05)                              # main is parked in recv
                t.join(timeout=10.0)
                deadline = time.monotonic() + 10.0
                while not seen and time.monotonic() < deadline:
                    time.sleep(0.02)
            finally:
                hw.release_ptt = real_release
                wd.close()
                rig._drop_socket()

            assert seen, "the watchdog never ran a release"
            verdicts.append(seen[0][0])
            assert seen[0][1].get("out_of_band") is True, (
                "the watchdog released over the shared transport")
            main_fields.append(got["reply"][1])
            if "PTT MAY STILL BE KEYED" in capsys.readouterr().out:
                banners += 1
    finally:
        daemon.close()

    from radio.hardware import PttRelease
    bad_verdict = [v for v in verdicts if v is not PttRelease.UNVERIFIED]
    rotated = [f for f in main_fields if "Frequency" not in f]
    assert not bad_verdict, (
        f"{len(bad_verdict)}/{trials} releases claimed better than UNVERIFIED on a rig "
        f"answering 'PTT: 1': {bad_verdict}")
    assert banners == trials, (
        f"the hazard banner printed on only {banners}/{trials} UNVERIFIED releases")
    assert not rotated, (
        f"{len(rotated)}/{trials} main-thread 'f' commands read someone else's reply: "
        f"{rotated}")


def test_watchdog_close_never_blocks_past_its_join_budget():
    """``WATCHDOG_JOIN_BUDGET_S`` is a term of ``TEARDOWN_BUDGET_S``, so measure it.

    The trip is in flight and the rig's un-key hook ignores its deadline, so the
    watchdog thread is stuck far past the budget. ``close()`` must still return inside
    its own join ceiling — the whole point of folding that ceiling into the teardown
    sum is that the sum can be trusted (P1 1.16)."""
    from radio.hardware import WATCHDOG_JOIN_BUDGET_S

    class _StuckUnkey(MockRig):
        def ptt_off_bounded(self, timeout_s: float) -> None:
            time.sleep(10.0)                # ignores its deadline: the mute-rig backend

    wd = PttWatchdog(_StuckUnkey(), max_key_s=0.1)
    wd.ptt(True)
    deadline = time.monotonic() + 5.0
    while not wd.tripped and time.monotonic() < deadline:
        time.sleep(0.01)
    assert wd.tripped is True, "the watchdog never tripped, so nothing was in flight"
    t0 = time.monotonic()
    wd.close()
    elapsed = time.monotonic() - t0
    assert elapsed <= WATCHDOG_JOIN_BUDGET_S + 1.0, (
        f"close() blocked {elapsed:.1f} s on a thread it joins with a "
        f"{WATCHDOG_JOIN_BUDGET_S:.1f} s budget")
    assert elapsed >= 1.0, (
        "the join returned at once — the trip was not actually in flight, so this "
        "measured nothing")


def test_a_trip_names_the_bound_in_force_not_the_ceiling():
    """Bench 2026-12-06 (6a M4 F4): `expect_key` tightened a 1.99 s burst's bound to 8 s and the trip, and the
    refusal after it, named the 139.6 s ceiling. The bound the key-down armed with is what both now name."""
    wd = PttWatchdog(MockRig(), max_key_s=139.6)
    try:
        wd.expect_key(1.99)
        wd.ptt(True)
        assert wd._bound_s == pytest.approx(1.5 * 1.99 + 5.0)
        wd.ptt(False)
        wd._tripped = True
        with pytest.raises(TxArmError, match=r"exceeded its 8\.0 s bound"):
            wd.ptt(True)
    finally:
        wd.close()
