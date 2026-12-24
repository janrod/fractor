#!/usr/bin/env python3
"""T3 for the host interface: the TNC process (`fractor_tnc.py`) driven for hours by one host. `sim`.

The TNC is the long-running process the alpha ships (owner 2026-10-13: ARDOP/VARA's two TCP ports). This
drives one in-process TNC, on its simulated engine (stream sessions in-process, O5 Step 2), through
CONNECT, a message of 100-2000 bytes, `BUFFER 0`, and DISCONNECT, over and over on one host connection,
and records per cycle whether the bytes arrived whole, the wall time, the process's live memory, its
threads and its open file descriptors. The radio engine is not exercised (O5 Step 2 is the bench).

Reading rule, written 2026-10-17 before the run. The soak passes if:
* every cycle delivers bit-exact (the far end's records join to the message) and closes (`DISCONNECTED`);
* live memory after the first 20 cycles grows less than 10% to the end;
* threads and open file descriptors do not grow over the run.

    python scripts/run_tnc_soak.py results/tnc_soak/soak.jsonl --hours 1
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import socket  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]


def _load_tnc():
    spec = importlib.util.spec_from_file_location("fractor_tnc", _REPO / "scripts" / "stations" / "fractor_tnc.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Host:
    def __init__(self, tnc):
        self.cmd = socket.create_connection(("127.0.0.1", tnc.cmd_port), timeout=120)
        self.data = socket.create_connection(("127.0.0.1", tnc.data_port), timeout=120)
        self.buf = b""
        time.sleep(0.1)

    def send(self, line: str) -> None:
        self.cmd.sendall((line + "\r").encode())

    def until(self, pred, limit: int = 500) -> list[str]:
        seen = []
        for _ in range(limit):
            while b"\r" not in self.buf:
                chunk = self.cmd.recv(4096)
                if not chunk:
                    raise ConnectionError("the TNC closed the command port")
                self.buf += chunk
            line, self.buf = self.buf.split(b"\r", 1)
            seen.append(line.decode())
            if pred(seen[-1]):
                return seen
        raise AssertionError(f"never saw the expected line; saw {seen[-5:]}")


def run(out: Path, hours: float) -> None:
    from run_soak import _fds, _rss_mb
    mod = _load_tnc()
    tnc = mod.TNC(mod.SimEngine(), cmd_port=0).start()
    host = Host(tnc)
    host.send("MYCALL JA1ABC")
    host.until(lambda s: s == "OK")
    rng = np.random.default_rng(1)
    out.parent.mkdir(parents=True, exist_ok=True)
    deadline, i = time.time() + hours * 3600.0, 0
    with open(out, "a") as fh:
        while time.time() < deadline:
            msg = bytes(rng.integers(32, 127, int(rng.integers(100, 2001))).astype(np.uint8))
            w0 = time.time()
            host.send("CONNECT JA1ABC JA1XYZ")
            host.until(lambda s: s.startswith("CONNECTED"))
            host.data.sendall(msg)
            host.until(lambda s: s == "BUFFER 0")
            ok = b"".join(tnc.engine.delivered) == msg      # a stream may deliver one write in records
            host.send("DISCONNECT")
            closed = bool(host.until(lambda s: s.startswith("DISCONNECTED")))
            tnc.engine.delivered.clear()
            fh.write(json.dumps({"i": i, "bytes": len(msg), "ok": ok, "closed": closed,
                                 "wall_s": round(time.time() - w0, 3), "mem_mb": round(_rss_mb(), 1),
                                 "threads": threading.active_count(), "fds": _fds()}) + "\n")
            fh.flush()
            i += 1
    tnc.close()


def report(path: Path) -> int:
    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    n = len(rows)
    bad = [r["i"] for r in rows if not (r["ok"] and r["closed"])]
    m20 = rows[min(20, n - 1)]["mem_mb"]
    growth = rows[-1]["mem_mb"] / m20 - 1.0
    th = (rows[0]["threads"], max(r["threads"] for r in rows), rows[-1]["threads"])
    fd = (rows[0]["fds"], max(r["fds"] for r in rows), rows[-1]["fds"])
    print(f"cycles {n}; failed {len(bad)} {bad[:10]}; {sum(r['bytes'] for r in rows)} bytes delivered")
    print(f"live memory {rows[0]['mem_mb']} -> {m20} (cycle 20) -> {rows[-1]['mem_mb']} MB ({growth:+.1%})")
    print(f"threads first/max/last {th}; fds first/max/last {fd}")
    ok = not bad and growth < 0.10 and th[2] <= th[0] and fd[2] <= fd[0]
    print("TNC soak " + ("PASSES" if ok else "FAILS") + " the reading rule")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", nargs="?")
    ap.add_argument("--hours", type=float, default=1.0)
    ap.add_argument("--report", metavar="FILE")
    args = ap.parse_args(argv)
    if args.report:
        return report(Path(args.report))
    run(Path(args.out), args.hours)
    return report(Path(args.out))


if __name__ == "__main__":
    raise SystemExit(main())
