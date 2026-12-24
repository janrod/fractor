#!/usr/bin/env python3
"""Fly one sounding session end to end: key, reap hung receivers, decode, regenerate the scorecard.

**What it wraps, and what it never does.** Every key-down goes through the unchanged sounding
harness, ``scripts/run_active_sounding.py``, run as a subprocess — the band-plan interlock on the
read-back dial, the watchdog, the CW ID and the listen-before-key walk all live there. This
script never opens a rig, never touches PTT and imports nothing from ``radio``; it only launches
the harness, watches its log, and afterwards reads what the harness wrote.

**Why it exists.** It promotes the 2026-09-27 session script ``fly.sh``, which the twelve 15 m
flights ran through, into a tested tool. The reason it is more than one command is the KiwiSDR
fan-out: receivers hang rather than refuse (memory: ``kiwisdr-receivers-hang-rather-than-refuse``),
so a recorder can sit at 0 bytes, or stop growing mid-session, and the harness then waits on it
until its time limit. Once the harness prints the closing CW ID (``[ID] close``) everything that
will be keyed has been keyed, so any recorder that is not still growing is dead weight:

* **hung** — alive with no audio written (no ``.wav`` bytes beyond a header) → killed;
* **stalled** — alive, but its capture did not grow for ``--stall-s`` → killed;
* **finished** — exited on its own → left alone;
* still growing after ``--max-wait-s`` → killed as a timeout.

Then it waits for the harness, decodes the session with ``decode_sounding_session.py`` (which
writes ``decodes.json`` beside the manifest) and regenerates ``docs/reference/ladder_scorecard.md``
with ``scripts/ladder_scorecard.py``, which reads every ``decodes.json``.

Usage (the owner's go is the harness's ``--i-have-the-owner-gate``, passed through, never implied)::

    python scripts/fly_session.py p11_pair --rungs 4,16-L48 --repeats 4 --freq-hz 21130000 \\
        --i-have-the-owner-gate
    python scripts/fly_session.py ctl --rungs 7,6 --freq-hz 21130000 --i-have-the-owner-gate \\
        -- --drive-as-rf-power           # anything after `--` goes to the harness verbatim
    python scripts/fly_session.py x --rungs 4 --freq-hz 21130000 --dry-run   # print, run nothing
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

REPO = Path(__file__).resolve().parent.parent
HARNESS = REPO / "scripts" / "run_active_sounding.py"
DECODER = REPO / "scripts" / "decode_sounding_session.py"
SCORECARD = REPO / "scripts" / "ladder_scorecard.py"
SCORECARD_MD = REPO / "docs" / "reference" / "ladder_scorecard.md"

#: The receiver roster the 2026-09-27 flights used (fly.sh's default).
DEFAULT_RECEIVERS = ("philippines,taiwan,taiwan2,thailand,adelaide,daegu,hongkong_2882km,"
                     "newzealand_9212km")
#: The line the harness prints after keying the closing CW ID: nothing is keyed after it.
CLOSE_ID_MARK = "[ID] close"
#: A capture no larger than this is a header with no audio (decode_sounding_session's bar).
HEADER_BYTES = 1024


def child_env() -> dict:
    """Pinned BLAS for every child (CLAUDE.md), unbuffered so the log is live."""
    env = dict(os.environ)
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        env[v] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    return env


#: Amateur band edges for the directory label only: this runner imports nothing that can key.
_BAND_EDGES_MHZ = (("40m", 7.0, 7.3), ("20m", 14.0, 14.35), ("17m", 18.068, 18.168), ("15m", 21.0, 21.45),
                   ("12m", 24.89, 24.99), ("10m", 28.0, 29.7), ("6m", 50.0, 54.0))


def band_label(args: argparse.Namespace) -> str:
    """The session directory's band: ``--band`` if given, else the dial's."""
    if args.band:
        return args.band
    if args.freq_hz is not None:
        mhz = float(args.freq_hz) / 1e6
        for band, lo, hi in _BAND_EDGES_MHZ:
            if lo <= mhz < hi:
                return band
    return "hf"


def session_dir(root: Path, tag: str, band: str, now: dt.datetime | None = None) -> Path:
    stamp = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    return root / f"{stamp}_{band}_{tag}"


def harness_command(args: argparse.Namespace, out_dir: Path) -> list[str]:
    """The ONE command that can key: the unchanged harness, with this flight's arguments."""
    cmd = [sys.executable, "-u", str(HARNESS)]
    if args.i_have_the_owner_gate:
        cmd.append("--i-have-the-owner-gate")
    cmd += ["--no-preflight-tone", "--allow-nogps", "--receivers", args.receivers,
            "--rungs", args.rungs, "--repeats", str(args.repeats),
            # The order typed is the plan (a control rung first, middle and last); without --keep-order the
            # harness sorts and groups the rungs (2026-11-07: every 20 m flight had to pass it after `--`).
            *(["--keep-order"] if args.keep_order else []),
            "--drive-steps", args.drive_steps, "--tx-peak", str(args.tx_peak)]
    if args.rf_power is not None:
        cmd += ["--rf-power", str(args.rf_power)]
    if args.freq_hz is not None:
        cmd += ["--freq-hz", str(int(args.freq_hz))]
    cmd += ["--out-dir", str(out_dir)]
    return cmd + list(args.harness_args)


# --------------------------------------------------------------------------------------- #
# The receiver reaper — pure logic, every effect injected, so it is tested with fakes.
# --------------------------------------------------------------------------------------- #
@dataclass
class Slot:
    """One receiver's capture directory as the reaper sees it."""

    label: str
    path: Path
    outcome: str | None = None
    history: list[int] = field(default_factory=list)


def capture_bytes(path: Path) -> int:
    """Audio bytes written so far: the ``.wav`` files only (a header alone counts as none)."""
    total = sum(p.stat().st_size for p in path.glob("*.wav") if p.is_file())
    return 0 if total <= HEADER_BYTES else total


def recorder_alive(path: Path) -> bool:
    """Is a recorder still writing into ``path``? (Its command line carries the directory.)"""
    r = subprocess.run(["pgrep", "-f", str(path)], capture_output=True, text=True)
    return r.returncode == 0 and bool(r.stdout.strip())


def kill_recorder(path: Path) -> None:
    subprocess.run(["pkill", "-f", str(path)], capture_output=True)


def settle_recorders(slots: Iterable[Slot], *, size_of: Callable[[Path], int],
                     alive: Callable[[Path], bool], kill: Callable[[Path], None],
                     sleep: Callable[[float], None], stall_s: float = 20.0,
                     max_wait_s: float = 1200.0, log: Callable[[str], None] = print
                     ) -> list[Slot]:
    """After the closing ID: let growing recorders finish, kill hung and stalled ones.

    Polls every ``stall_s``. A recorder is judged only across a full poll interval, so a
    capture that is merely slow to flush is not killed on one sample. Returns the slots with
    ``outcome`` set to ``finished`` / ``hung`` / ``stalled`` / ``timeout``.
    """
    slots = list(slots)
    waited = 0.0
    for s in slots:
        s.history.append(size_of(s.path))
    while True:
        pending = [s for s in slots if s.outcome is None]
        if not pending:
            break
        sleep(stall_s)
        waited += stall_s
        for s in pending:
            size = size_of(s.path)
            s.history.append(size)
            if not alive(s.path):
                s.outcome = "finished"
            elif size == 0:
                s.outcome = "hung"
            elif size <= s.history[-2]:
                s.outcome = "stalled"
            elif waited >= max_wait_s:
                s.outcome = "timeout"
            if s.outcome in ("hung", "stalled", "timeout"):
                kill(s.path)
                log(f"  killed {s.label}: {s.outcome} at {size} B")
    return slots


def wait_for_mark(lines: Iterable[str], mark: str = CLOSE_ID_MARK,
                  echo: Callable[[str], None] | None = None) -> bool:
    """Consume the harness's output until ``mark``; True if it was seen before EOF."""
    for line in lines:
        if echo:
            echo(line)
        if mark in line:
            return True
    return False


def receiver_slots(out_dir: Path) -> list[Slot]:
    if not out_dir.is_dir():
        return []
    return [Slot(p.name, p) for p in sorted(out_dir.iterdir())
            if p.is_dir() and not p.name.startswith("_")]


# --------------------------------------------------------------------------------------- #
def run(args: argparse.Namespace) -> int:
    out_dir = session_dir(Path(args.out_root), args.tag, band_label(args))
    cmd = harness_command(args, out_dir)
    print(f"FLIGHT {args.tag} -> {out_dir}")
    print("  " + " ".join(cmd))
    if args.dry_run:
        return 0
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    log_path = Path(args.log) if args.log else out_dir.parent / f"fly_{out_dir.name}.log"
    env = child_env()
    with log_path.open("w") as logf:
        proc = subprocess.Popen(cmd, cwd=str(REPO), env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1)

        def echo(line: str) -> None:
            logf.write(line)
            logf.flush()
            if not args.quiet:
                sys.stdout.write(line)

        try:
            seen = wait_for_mark(proc.stdout, echo=echo)
            if seen:
                print(f"\nclosing ID keyed; reaping receivers (stall {args.stall_s:.0f} s)")
                time.sleep(args.grace_s)
                done = settle_recorders(receiver_slots(out_dir), size_of=capture_bytes,
                                        alive=recorder_alive, kill=kill_recorder,
                                        sleep=time.sleep, stall_s=args.stall_s,
                                        max_wait_s=args.max_wait_s)
                for s in done:
                    print(f"  {s.label:<20} {s.outcome:<9} {s.history[-1]} B")
            for line in proc.stdout:                  # drain the rest to the log
                echo(line)
            rc = proc.wait()
        except KeyboardInterrupt:
            # The harness owns PTT; SIGINT lets its own finally-blocks unkey the rig.
            proc.send_signal(signal.SIGINT)
            proc.wait()
            raise
    print(f"harness exit {rc}  (log: {log_path})")
    if not (out_dir / "manifest.json").exists():
        print("no manifest: nothing to decode")
        return rc or 1
    if args.no_decode:
        return rc
    d = subprocess.run([sys.executable, str(DECODER), str(out_dir)], cwd=str(REPO), env=env)
    if d.returncode != 0:
        print(f"decode failed ({d.returncode}); scorecard not regenerated")
        return rc or d.returncode
    if not args.no_scorecard:
        sc = subprocess.run([sys.executable, str(SCORECARD)], cwd=str(REPO), env=env,
                            capture_output=True, text=True)
        if sc.returncode == 0 and sc.stdout.strip():
            SCORECARD_MD.write_text(sc.stdout)
            print(f"scorecard regenerated: {SCORECARD_MD.relative_to(REPO)}")
        else:
            print(f"scorecard FAILED ({sc.returncode}); {SCORECARD_MD.name} left as it was\n"
                  f"{sc.stderr[-2000:]}")
    print(f"FLIGHT {args.tag} DONE")
    return rc


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    argv = list(sys.argv[1:] if argv is None else argv)
    extra: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, extra = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("tag", help="short name; the session directory is <utc>_<band>_<tag>")
    ap.add_argument("--rungs", required=True, help="passed to the harness (e.g. 16,16-L48)")
    ap.add_argument("--repeats", type=int, default=4)
    ap.add_argument("--freq-hz", type=float, required=True, help="the dial")
    ap.add_argument("--receivers", default=DEFAULT_RECEIVERS)
    ap.add_argument("--band", default=None,
                    help="label in the session directory name only; default: the dial's band")
    ap.add_argument("--keep-order", action=argparse.BooleanOptionalAction, default=True,
                    help="key --rungs in the order given (default); --no-keep-order lets the harness sort them")
    ap.add_argument("--drive-steps", default="1.0")
    ap.add_argument("--rf-power", type=float, default=0.5)
    ap.add_argument("--tx-peak", type=float, default=0.066,
                    help="the 2026-09-23 corrected drive (A4b: ALC just deflecting)")
    ap.add_argument("--i-have-the-owner-gate", action="store_true",
                    help="passed to the harness; without it the harness refuses to key")
    ap.add_argument("--out-root", default=str(REPO / "results" / "active_sounding"))
    ap.add_argument("--log", default=None)
    ap.add_argument("--stall-s", type=float, default=20.0)
    ap.add_argument("--grace-s", type=float, default=20.0,
                    help="wait after the closing ID before judging recorders")
    ap.add_argument("--max-wait-s", type=float, default=1200.0)
    ap.add_argument("--no-decode", action="store_true")
    ap.add_argument("--no-scorecard", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="print the harness command only")
    ap.add_argument("--quiet", action="store_true", help="log the harness, do not echo it")
    args = ap.parse_args(argv)
    args.harness_args = extra
    return args


def main(argv: list[str] | None = None) -> int:
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
