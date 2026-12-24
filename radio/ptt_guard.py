"""The PTT guard: un-key the radio when the station process dies (O1, `prd_ptt_guard_2026-10-18.md`).

A `kill -9` of a keyed station leaves CAT PTT latched: the station's rigctld runs in its own session
(so a terminal Ctrl-C cannot race the station's own release), survives the kill and keeps the radio
keyed (`o1_kill9_ptt_latch_2026-10-17.md`, `RF-bench`). Every incumbent on a CAT-PTT radio leaves that
to the rig's own TX time-out timer; this process closes the gap in software and the timer stays the
backstop (`docs/design.md` §5.1).

`HamlibRig.start` spawns it in its own session, beside rigctld:

    python -m radio.ptt_guard --station-pid S --rigctld-pid R --port P

It polls every 0.2 s. While the station lives it does nothing. When rigctld is gone it exits: the
station closed cleanly, or something reaped the daemon. When the station is gone and rigctld is not, it
sends ``T 0`` through rigctld, reads ``t`` until it reads 0, then SIGTERMs rigctld's process group.
"""
from __future__ import annotations

import argparse
import os
import signal
import socket
import sys
import time

POLL_S = 0.2
#: The line the guard prints once it is watching; `HamlibRig._await_guard` waits for it (A6, 2026-12-16).
READY = "ptt_guard: watching"
RELEASE_TRIES = 5


def alive(pid: int) -> bool:
    """True while ``pid`` exists (a zombie counts as gone: its parent is the only one who can reap it)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:                                   # a defunct child of ours still answers kill(0)
        done, _ = os.waitpid(pid, os.WNOHANG)
        return done == 0
    except ChildProcessError:
        return True


def _ask(sock: socket.socket, cmd: str, timeout_s: float = 3.0) -> str:
    """One rigctld command, its first non-empty reply line."""
    sock.settimeout(timeout_s)
    sock.sendall((cmd + "\n").encode())
    buf = b""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        try:
            chunk = sock.recv(256)
        except socket.timeout:
            break
        if not chunk:
            break
        buf += chunk
        lines = [l.strip() for l in buf.decode(errors="replace").splitlines() if l.strip()]
        if lines and buf.endswith(b"\n"):
            return lines[0]
    return buf.decode(errors="replace").strip()


def release(port: int, log=print) -> bool:
    """``T 0`` through rigctld on ``port`` and confirm a readback of 0. True iff confirmed."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3.0) as s:
            _ask(s, "\\set_cache 0")       # the readback must reach the radio, not the daemon's memory
            for i in range(RELEASE_TRIES):
                r = _ask(s, "T 0")
                t = _ask(s, "t")
                log(f"ptt_guard: T 0 -> {r!r}, t -> {t!r} (try {i + 1})")
                if t == "0":
                    return True
                time.sleep(0.2)
    except OSError as e:
        log(f"ptt_guard: cannot reach rigctld on port {port}: {e}")
    return False


def stop_daemon(pid: int, log=print) -> None:
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
        log(f"ptt_guard: SIGTERM to rigctld pid {pid}")
    except (ProcessLookupError, PermissionError) as e:
        log(f"ptt_guard: rigctld pid {pid} already gone ({e})")


def run(station_pid: int, rigctld_pid: int, port: int, poll_s: float = POLL_S,
        is_alive=alive, log=print) -> str:
    """The guard loop. Returns why it ended: ``"daemon_gone"`` or ``"released"`` / ``"unconfirmed"``."""
    while True:
        if not is_alive(rigctld_pid):
            return "daemon_gone"
        if not is_alive(station_pid):
            log(f"ptt_guard: station pid {station_pid} is gone; releasing PTT")
            ok = release(port, log=log)
            stop_daemon(rigctld_pid, log=log)
            return "released" if ok else "unconfirmed"
        time.sleep(poll_s)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--station-pid", type=int, required=True)
    ap.add_argument("--rigctld-pid", type=int, required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--poll-s", type=float, default=POLL_S)
    a = ap.parse_args(argv)
    signal.signal(signal.SIGINT, signal.SIG_IGN)     # a terminal Ctrl-C is the station's to handle
    print(f"{READY} station pid {a.station_pid}, rigctld pid {a.rigctld_pid}, port {a.port}", file=sys.stderr,
          flush=True)
    why = run(a.station_pid, a.rigctld_pid, a.port, a.poll_s,
              log=lambda m: print(f"{time.strftime('%H:%M:%S')}.{int(time.time() * 1000) % 1000:03d} {m}",
                                  file=sys.stderr, flush=True))
    return 0 if why in ("daemon_gone", "released") else 3


if __name__ == "__main__":
    raise SystemExit(main())
