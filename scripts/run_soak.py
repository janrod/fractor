#!/usr/bin/env python3
"""T3, the software half of the soak: the deployable's own session, repeated in one process. `sim`.

`station_v0_03.main(["--dry-run", ...])` runs a whole two-station session over the mock loopback
(ladder, turn protocol, mock PTT; no radio, no sound card). Repeating it for hours in ONE process
finds what a single run cannot: memory that grows, file descriptors that leak, caches that slow each
session, a session that fails only after many. The dry-run's channel seed is fixed, so every session at
one SNR does the same work, and any trend is the process's, not the channel's. The rig and rigctld
half of T3 (PTT, USB, CAT over a day) stays a bench item.

Reading rule, written 2026-10-16 before the run. The soak passes if:
* every session exits 0 (`WIRING OK`: delivered bit-exact, closed cleanly, PTT released);
* the process's live memory after the first 20 sessions grows less than 10% to the end;
* open file descriptors do not grow by more than 5 over the run;
* the median CPU per session in the last tenth is within 10% of the first tenth, per SNR, counting
  only sessions after the first 20 (the first fill the LDPC and link caches: in a 4-session smoke the
  first took 10 s and peak RSS rose 680 -> 1043 MB).

    python scripts/run_soak.py results/soak/soak.jsonl --hours 3
    python scripts/run_soak.py --report results/soak/soak.jsonl
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import contextlib  # noqa: E402
import gc  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import resource  # noqa: E402
import statistics as st  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO)]
SNRS = (8.0, 2.0)


def _fds() -> int:
    for d in ("/dev/fd", f"/proc/{os.getpid()}/fd"):
        try:
            return len(os.listdir(d))
        except OSError:
            continue
    return -1


def _rss_mb() -> float:
    """The process's LIVE memory, in MB. On macOS the physical footprint (`proc_pid_rusage`), not RSS:
    macOS keeps freed pages in RSS, marked reusable, until it needs them, so RSS climbs on a machine with
    free memory while nothing leaks. The first run of this harness read peak RSS (`ru_maxrss`) and read
    5.6 GB at session 513 while the footprint was 1.2 GB at session 843 (`tracemalloc` and memray showed
    no per-session growth; recorded in the devlog, 2026-10-16). On Linux, the current VmRSS."""
    if sys.platform == "darwin":
        import ctypes

        class _Info(ctypes.Structure):
            _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(n, ctypes.c_uint64) for n in (
                "user_time", "system_time", "pkg_idle_wkups", "interrupt_wkups", "pageins",
                "wired_size", "resident_size", "phys_footprint", "proc_start_abstime",
                "proc_exit_abstime", "child_user_time", "child_system_time", "child_pkg_idle_wkups",
                "child_interrupt_wkups", "child_pageins", "child_elapsed_abstime")]   # rusage_info_v1, whole
        info = _Info()
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
        if lib.proc_pid_rusage(os.getpid(), 1, ctypes.byref(info)) == 0:      # RUSAGE_INFO_V1
            return info.phys_footprint / (1024 * 1024)
        return float("nan")
    try:
        for line in open("/proc/self/status"):
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def run(out: Path, hours: float, max_sessions: int) -> None:
    from scripts.stations import station_v0_03 as station
    out.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + hours * 3600.0
    i = 0
    with open(out, "a") as fh:
        while time.time() < deadline and i < max_sessions:
            snr = SNRS[i % len(SNRS)]
            w0, c0 = time.time(), time.process_time()
            sink = io.StringIO()
            with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                rc = station.main(["--dry-run", "--dry-run-snr", str(snr), "--no-log"])
            # A run's link stacks are cyclic by design (2ai, `session_gc_rigctld_loopback_2026-12-14.md`), so
            # their bytes wait for CPython's count-scheduled collector; a leak is what survives a collection.
            gc.collect()
            rec = {"i": i, "snr": snr, "rc": rc, "wiring_ok": "WIRING OK" in sink.getvalue(),
                   "wall_s": round(time.time() - w0, 3), "cpu_s": round(time.process_time() - c0, 3),
                   "rss_mb": round(_rss_mb(), 1), "fds": _fds(), "gc_objects": len(gc.get_objects())}
            fh.write(json.dumps(rec) + "\n")
            fh.flush()
            i += 1


def report(path: Path) -> int:
    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    n = len(rows)
    bad = [r["i"] for r in rows if r["rc"] != 0 or not r["wiring_ok"]]
    rss0 = rows[min(20, n - 1)]["rss_mb"]
    rss_growth = rows[-1]["rss_mb"] / rss0 - 1.0
    fd_growth = rows[-1]["fds"] - rows[0]["fds"]
    print(f"sessions {n}; failed {len(bad)} {bad[:10]}")
    print(f"live memory {rows[0]['rss_mb']} -> {rss0} (session 20) -> {rows[-1]['rss_mb']} MB: "
          f"{rss_growth:+.1%} after session 20")
    print(f"open fds {rows[0]['fds']} -> {rows[-1]['fds']} ({fd_growth:+d}); "
          f"gc objects {rows[0]['gc_objects']} -> {rows[-1]['gc_objects']}")
    cpu_ok = True
    for snr in SNRS:
        s = [r for r in rows if r["snr"] == snr and r["i"] >= 20]
        if not s:
            print(f"SNR {snr:+.0f} dB: no sessions after the first 20")
            cpu_ok = False
            continue
        k = max(1, len(s) // 10)
        first, last = st.median(r["cpu_s"] for r in s[:k]), st.median(r["cpu_s"] for r in s[-k:])
        cpu_ok &= last <= 1.10 * first
        print(f"SNR {snr:+.0f} dB: {len(s)} sessions, median CPU first tenth {first:.2f} s, "
              f"last tenth {last:.2f} s ({last / first - 1:+.1%})")
    ok = not bad and rss_growth < 0.10 and fd_growth <= 5 and cpu_ok
    print("soak " + ("PASSES" if ok else "FAILS") + " the reading rule")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", nargs="?")
    ap.add_argument("--hours", type=float, default=3.0)
    ap.add_argument("--max-sessions", type=int, default=10 ** 9)
    ap.add_argument("--report", metavar="FILE")
    args = ap.parse_args(argv)
    if args.report:
        return report(Path(args.report))
    run(Path(args.out), args.hours, args.max_sessions)
    return report(Path(args.out))


if __name__ == "__main__":
    raise SystemExit(main())
