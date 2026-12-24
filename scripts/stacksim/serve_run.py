#!/usr/bin/env python3
"""A `--serve` responder answering N initiators in turn over the stack-sim medium. `stack-sim`.

The station PRD's §8 falsifiers 2-4 (`docs/reference/prd_station_ops_2026-11-25.md`, step 3b): one long-lived
responder, its sessions back to back. Starts the medium and one responder (``--serve``), then N initiators one after
another, each with its own seeded payload, as N dials by a host; stops the responder and the medium; then reads:

* **delivery**: every payload in the responder's inbox, bit-exact;
* **bring-up once**: rigctld starts the responder printed (``rigctld pid=``), its ``bring_up_kept`` records;
* **listening again**: per session boundary, from the responder's last receive window of session k closing to its
  first window of session k+1 opening, on the station's own monotonic stamps (the rx records' ``window_*_mono``);
* **every session ends safe**: the responder's ``ptt_release`` verdicts, one per session end.

``--repo`` runs the stations from another tree (the pre-split station for the before arm). Every argument after
``--`` goes to both roles, as in `run.py`.

    python scripts/stacksim/serve_run.py --sessions 10 --snr 18.75 --payload-bytes 1000 --out results/stacksim/serve1
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve()
_spec = importlib.util.spec_from_file_location("stacksim_run", _HERE.parent / "run.py")
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)


def _events(path: Path) -> list[dict]:
    out = []
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def boundaries(ev: list[dict]) -> list[dict]:
    """Per session boundary of a serve responder's log: from session k's end to session k+1's first receive window
    opening, on the station's monotonic clock. Sessions are split at each ``session`` record. Its ``ended_mono``
    (after the closing ID and the PTT release; stations since 2026-11-25) is the end; an older station's end is
    estimated as its last window's close plus its closing ID's keyed seconds, and labelled so."""
    sessions, cur = [], []
    for r in ev:
        cur.append(r)
        if r.get("event") == "session":
            sessions.append(cur)
            cur = []
    out = []
    for k in range(len(sessions) - 1):
        end_rec = sessions[k][-1]
        last = [r for r in sessions[k] if r.get("event") == "rx" and r.get("window_close_mono") is not None]
        nxt = [r for r in sessions[k + 1] if r.get("event") == "rx" and r.get("window_open_mono") is not None]
        if not nxt:
            continue
        if end_rec.get("ended_mono") is not None:
            end, how = float(end_rec["ended_mono"]), "ended_mono"
        elif last:
            end = float(last[-1]["window_close_mono"]) + float(end_rec.get("closing_id_s") or 0.0)
            how = "estimated (last window close + closing ID)"
        else:
            continue
        out.append({"after_session": k + 1, "turnaround_s": round(float(nxt[0]["window_open_mono"]) - end, 3),
                    "end_from": how})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--sessions", type=int, default=10)
    ap.add_argument("--snr", default="18.75")
    ap.add_argument("--fading", default=None)
    ap.add_argument("--payload-bytes", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--cap-s", type=float, default=600.0, help="wall-clock cap per initiator session")
    ap.add_argument("--repo", default=str(R._REPO), help="the tree the stations run from")
    ap.add_argument("--dial-at-exit", action="store_true",
                    help="an instrument: dial each next session at the previous initiator's exit, without waiting for the "
                         "responder's session record (the scenario before 9f9d4ef, listen-before-call's falsifier 1)")
    ap.add_argument("--out", required=True)
    ap.add_argument("station_args", nargs="*")
    a = ap.parse_args(argv)
    repo = Path(a.repo).resolve()
    station = str(repo / "scripts" / "stacksim" / "station.py")
    out = Path(a.out).resolve()
    (out / "inbox").mkdir(parents=True, exist_ok=True)
    port = R._free_port()
    env = dict(os.environ, STACKSIM_MEDIUM=f"127.0.0.1:{port}")
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        env.setdefault(v, "1")
    margv = ["-m", "stacksim.medium", "--host", "127.0.0.1", "--port", str(port), "--snr", a.snr,
             "--seed", str(a.seed), *(["--fading", a.fading] if a.fading else []), "--log", str(out / "medium.jsonl")]
    med = subprocess.Popen([R.PY, "-u", *margv], cwd=repo, env=env, stdout=open(out / "medium.out", "w"),
                           stderr=subprocess.STDOUT)
    time.sleep(1.0)
    extra = list(a.station_args)
    b_cmd = [R.PY, "-u", station, "--role", "responder", "--serve", *R.COMMON, "--inbox", str(out / "inbox"),
             "--log", str(out / "B.jsonl"),
             "--tag", f"serve-{out.name}", *extra]
    b = subprocess.Popen(b_cmd, cwd=repo, env=dict(env, STACKSIM_NAME="B"), stdout=open(out / "B.out", "w"),
                         stderr=subprocess.STDOUT)
    time.sleep(3.0)
    runs = []
    try:
        for i in range(1, a.sessions + 1):
            # A host dials the next session after the last one closed at both ends: wait for the responder's record of
            # session i-1 (its linger and closing ID included). Dialled at the initiator's exit, the next CONNECT keyed
            # into the responder's closing CW ID (2026-11-25, `docs/bench_results/station_daemon_2026-11-25.md` §4).
            t_wait = time.monotonic() + 120.0
            while (i > 1 and not a.dial_at_exit and b.poll() is None and time.monotonic() < t_wait
                   and sum(r.get("event") == "session" for r in _events(out / "B.jsonl")) < i - 1):
                time.sleep(0.5)
            if b.poll() is not None:
                break
            payload = R._payload(a.payload_bytes, a.seed * 1000 + i)
            pf = out / f"payload_{i}.txt"
            pf.write_bytes(payload)
            a_cmd = [R.PY, "-u", station, "--role", "initiator", *R.COMMON, "--message-file", str(pf),
                     "--log", str(out / f"A{i}.jsonl"),
                     "--tag", f"serve-{out.name}-{i}", *extra]
            t0 = time.monotonic()
            p = subprocess.Popen(a_cmd, cwd=repo, env=dict(env, STACKSIM_NAME="A"),
                                 stdout=open(out / f"A{i}.out", "w"), stderr=subprocess.STDOUT)
            try:
                rc = p.wait(timeout=a.cap_s)
            except subprocess.TimeoutExpired:
                R._stop(p, f"A{i}")
                rc = None
            runs.append({"session": i, "initiator_rc": rc, "wall_s": round(time.monotonic() - t0, 1)})
            print(f"session {i}: initiator rc {rc} in {runs[-1]['wall_s']} s; responder alive {b.poll() is None}",
                  flush=True)
            if b.poll() is not None:
                break
        # The responder ends a session after the initiator's process exits (its closing ID, the release): wait for its
        # session record before stopping it, or the last session's end is cut off (2026-11-25, the first dump run).
        t_end = time.monotonic() + 90.0
        while (b.poll() is None and time.monotonic() < t_end
               and sum(r.get("event") == "session" for r in _events(out / "B.jsonl")) < len(runs)):
            time.sleep(1.0)
    finally:
        R._stop(b, "B")
        R._stop(med, "medium")
    inbox = sorted((out / "inbox").glob("*"))
    got = [f.read_bytes() for f in inbox if f.is_file()]
    want = [(out / f"payload_{r['session']}.txt").read_bytes() for r in runs]
    delivered = sum(1 for w in want if w in got)
    bev = _events(out / "B.jsonl")
    bout = (out / "B.out").read_text(errors="replace") if (out / "B.out").exists() else ""
    summary = {
        "repo": str(repo), "sessions_run": len(runs), "delivered_bit_exact": delivered,
        "responder_exited_early": len(runs) < a.sessions,
        "rigctld_starts": bout.count("rigctld pid="), "bring_up_kept": sum(r.get("event") == "bring_up_kept" for r in bev),
        "drive_calibrations": sum(r.get("event") == "drive_calibration" for r in bev),
        "ptt_release_verdicts": [r.get("verdict") for r in bev if r.get("event") == "ptt_release"],
        "session_records": sum(r.get("event") == "session" for r in bev),
        "boundaries": boundaries(bev), "runs": runs,
        "medium_late_blocks": None,
    }
    try:
        med_ev = _events(out / "medium.jsonl")
        summary["medium_late_blocks"] = sum(1 for r in med_ev if r.get("event") == "late")
    except Exception:  # noqa: BLE001 — an instrument field, not a verdict
        pass
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps({k: v for k, v in summary.items() if k != "runs"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
