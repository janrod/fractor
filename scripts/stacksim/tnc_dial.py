#!/usr/bin/env python3
"""Dial to first key-down through the TNC, as a host dials. `stack-sim`.

The station PRD's falsifier 1 (`docs/reference/prd_station_ops_2026-11-25.md` §5: a dial into a running station keys its
first CONNECT within 5 s) measured on the medium, and the long-lived station's TNC engine run end to end. One medium,
two TNCs (`scripts/stacksim/tnc.py --radio`), the Pat-to-Pat configuration: B's host sends ``MYCALL`` and ``LISTEN
ON`` and reads what B's data port delivers; A's host sends ``MYCALL``, then per dial ``CONNECT``, waits for
``CONNECTED``, writes the payload to A's data port, waits for ``BUFFER 0`` and sends ``DISCONNECT``; the next dial waits
for B's host to see ``DISCONNECTED``. Both ends are stream sessions, as behind Pat (a plain station responder is not:
it acknowledges a stream's records and delivers nothing, since a stream never sends the message completion marker).
The first dial pays A's bring-up; later ones run on the bring-up it kept.

Measured per dial: from the ``CONNECT`` line sent to the TNC's first ``PTT ON`` line (the host's own view, the line VARA
sends), and to ``CONNECTED``. Also: the bytes B's host received, against the payload, bit-exact.

    python scripts/stacksim/tnc_dial.py --dials 3 --snr 18.75 --out results/stacksim/tnc_dial1
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

_HERE = Path(__file__).resolve()
_spec = importlib.util.spec_from_file_location("stacksim_run", _HERE.parent / "run.py")
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)

MYCALL, PEER = "JA1CALL", "JA2CALL"


class Host:
    """The host's side of the TNC's command port: lines in with their arrival times."""

    def __init__(self, port: int):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5.0)
        self.sock.settimeout(0.2)
        self.buf = b""
        self.lines: list[tuple[float, str]] = []

    def send(self, line: str) -> float:
        t = time.monotonic()
        self.sock.sendall((line + "\r").encode())
        return t

    def pump(self) -> None:
        try:
            chunk = self.sock.recv(4096)
        except (socket.timeout, BlockingIOError):
            return
        if not chunk:
            raise ConnectionError("the TNC closed its command port")
        self.buf += chunk
        while b"\r" in self.buf:
            line, self.buf = self.buf.split(b"\r", 1)
            if line.strip():
                self.lines.append((time.monotonic(), line.decode(errors="replace").strip()))

    def wait_for(self, pred, since: int, timeout_s: float):
        """The first line from index ``since`` that ``pred`` accepts, as ``(t, line, index)``, or ``None``."""
        t_end = time.monotonic() + timeout_s
        i = since
        while time.monotonic() < t_end:
            while i < len(self.lines):
                t, ln = self.lines[i]
                if pred(ln):
                    return t, ln, i
                i += 1
            self.pump()
        return None


def _sessions(path: Path) -> int:
    """How many sessions a station's log records as ended."""
    n = 0
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                n += json.loads(line).get("event") == "session"
            except json.JSONDecodeError:
                pass
    return n


def _free_pair(avoid=()) -> int:
    """A command port whose data port (command + 1, VARA's) is free too; two random free ports drawn apart once came
    out consecutive, and one TNC's command port was the other's data port."""
    for _ in range(100):
        p = R._free_port()
        if p in avoid or p + 1 in avoid:
            continue
        try:
            with socket.socket() as s1, socket.socket() as s2:
                s1.bind(("127.0.0.1", p))
                s2.bind(("127.0.0.1", p + 1))
            return p
        except OSError:
            continue
    raise RuntimeError("no free port pair")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dials", type=int, default=3)
    ap.add_argument("--snr", default="18.75")
    ap.add_argument("--payload-bytes", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--cap-s", type=float, default=600.0, help="per dial")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    repo = R._REPO
    port = R._free_port()
    env = dict(os.environ, STACKSIM_MEDIUM=f"127.0.0.1:{port}")
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        env.setdefault(v, "1")
    med = subprocess.Popen([R.PY, "-u", "-m", "stacksim.medium", "--host", "127.0.0.1", "--port", str(port), "--snr",
                            a.snr, "--seed", str(a.seed), "--log", str(out / "medium.jsonl")],
                           cwd=repo, env=env, stdout=open(out / "medium.out", "w"), stderr=subprocess.STDOUT)
    time.sleep(1.0)
    common = [x for x in R.COMMON]
    station_args = [x for x in common if x not in ("--callsign", "JA1CALL", "--session-id", "42")]
    a_port = _free_pair()
    ports = {"A": a_port, "B": _free_pair(avoid=(a_port, a_port + 1))}

    def _tnc(name):
        return subprocess.Popen([R.PY, "-u", str(repo / "scripts" / "stacksim" / "tnc.py"), "--radio", "--port",
                                 str(ports[name]), "--", *station_args, "--log", str(out / f"{name}.jsonl")],
                                cwd=repo, env=dict(env, STACKSIM_NAME=name), stdout=open(out / f"{name}.out", "w"),
                                stderr=subprocess.STDOUT)
    b = _tnc("B")
    a_proc = _tnc("A")
    tnc_port = ports["A"]
    dials = []
    try:
        host = None

        def _connect(port):
            t_end = time.monotonic() + 60.0
            while time.monotonic() < t_end:
                try:
                    return Host(port)
                except OSError:
                    time.sleep(0.5)
            raise RuntimeError(f"a TNC never opened its command port {port}")
        bhost = _connect(ports["B"])
        bhost.send(f"MYCALL {PEER}")
        bhost.send("LISTEN ON")
        received = bytearray()
        bdata = socket.create_connection(("127.0.0.1", ports["B"] + 1), timeout=5.0)
        bdata.settimeout(None)       # a host waits on its data port for as long as the link is quiet

        def _drain():
            while True:
                try:
                    chunk = bdata.recv(65536)
                except OSError:
                    return
                if not chunk:
                    return
                received.extend(chunk)
        threading.Thread(target=_drain, daemon=True).start()
        host = _connect(tnc_port)
        host.send(f"MYCALL {MYCALL}")
        for k in range(1, a.dials + 1):
            # B is listening: its bring-up done (an rx_mode record) and, after a dial, its host told DISCONNECTED.
            t_wait = time.monotonic() + 120.0
            while time.monotonic() < t_wait:
                text = (out / "B.jsonl").read_text() if (out / "B.jsonl").exists() else ""
                bhost.pump()
                closed = sum(1 for _t, ln in bhost.lines if ln == "DISCONNECTED")
                # B's session ends after its host hears DISCONNECTED (a linger, then its closing ID): dialled before
                # that, the CONNECT keys into the ID (BACKLOG 4f), which is not what this measures.
                if '"rx_mode"' in text and closed >= k - 1 and _sessions(out / "B.jsonl") >= k - 1:
                    break
                host.pump()
                time.sleep(0.5)
            start_rx = len(received)
            # A ended its last session too (its session record), and every line it sent before the dial is read: a
            # buffered PTT ON from the last session's closing ID otherwise timed the dial at 0.0 s.
            t_wait = time.monotonic() + 120.0
            while time.monotonic() < t_wait and _sessions(out / "A.jsonl") < k - 1:
                host.pump()
                time.sleep(0.5)
            for _ in range(5):
                host.pump()
            payload = R._payload(a.payload_bytes, a.seed * 1000 + k)
            (out / f"payload_{k}.txt").write_bytes(payload)
            since = len(host.lines)
            t0 = host.send(f"CONNECT {MYCALL} {PEER}")
            ptt = host.wait_for(lambda ln: ln == "PTT ON", since, a.cap_s)
            con = host.wait_for(lambda ln: ln.startswith("CONNECTED") or ln == "DISCONNECTED", since, a.cap_s)
            row = {"dial": k, "dial_to_ptt_on_s": round(ptt[0] - t0, 3) if ptt else None,
                   "dial_to_connected_s": (round(con[0] - t0, 3) if con and con[1].startswith("CONNECTED") else None)}
            if row["dial_to_connected_s"] is not None:
                data = socket.create_connection(("127.0.0.1", tnc_port + 1), timeout=5.0)
                data.sendall(payload)
                got0 = host.wait_for(lambda ln: ln == "BUFFER 0", con[2] + 1, a.cap_s)
                host.send("DISCONNECT")
                host.wait_for(lambda ln: ln == "DISCONNECTED", con[2] + 1, a.cap_s)
                data.close()
                row["buffer_drained"] = got0 is not None
                t_rx = time.monotonic() + 60.0
                while len(received) - start_rx < len(payload) and time.monotonic() < t_rx:
                    bhost.pump()
                    time.sleep(0.2)
                got = bytes(received[start_rx:])
                (out / f"received_{k}.bin").write_bytes(got)
                row["received_bytes"] = len(got)
                row["delivered_bit_exact"] = got[:len(payload)] == payload
            dials.append(row)
            print(json.dumps(row), flush=True)
    finally:
        R._stop(a_proc, "A")
        R._stop(b, "B")
        R._stop(med, "medium")
    aout = (out / "A.out").read_text(errors="replace") if (out / "A.out").exists() else ""
    summary = {"dials": dials, "tnc_rigctld_starts": aout.count("rigctld pid="),
               "host_lines": [ln for _t, ln in (host.lines if host else [])]}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps({k: v for k, v in summary.items() if k != "host_lines"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
