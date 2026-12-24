#!/usr/bin/env python3
"""The stack-sim master: one two-station session over the medium, one record. `stack-sim`.

`docs/reference/prd_stack_sim_2026-11-08.md` §2. Starts the medium with the scenario's SNR schedule, then the
responder (B) and the initiator (A), each the deployable station through `scripts/stacksim/station.py`; waits
for both to exit or the cap; stops the stations before the medium; checks the responder's inbox against the
payload, and scores the medium's ground truth (key-downs, collisions, audio without PTT, late blocks).

    python scripts/stacksim/run.py --snr 12 --payload-bytes 3000
    python scripts/stacksim/run.py --snr "0:12,120:-6,600:-6,620:12" --payload-bytes 3000 --cap-s 1800
    python scripts/stacksim/run.py --b-remote bench-a.local:Dev/fractor-bench   # B on another machine
    python scripts/stacksim/run.py --medium-remote bench-b.local:Dev/fractor        # the clock on its own

With ``--b-remote host:repo`` the responder runs on that machine over ssh (no microphone is involved, so the
macOS rule that an ssh-started station records silence does not apply), streaming to this machine's medium on
its LAN address; its log and inbox are copied back afterwards.

Every extra argument after ``--`` goes to both stations (an A/B arm is a pair of runs that differ only there).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO))

from stacksim.medium import collisions  # noqa: E402

PY = sys.executable
#: Timeout protection (owner, 2026-11-08): no ssh or scp may hang a run. A dead link is noticed in ~30 s.
SSH_OPTS = ("-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=10",
            "-o", "ServerAliveCountMax=3")
SSH = ("ssh", *SSH_OPTS)
#: Every one-shot remote helper (mkdir, pkill, scp) gets this long.
HELPER_TIMEOUT_S = 60
STATION = str(_REPO / "scripts" / "stacksim" / "station.py")
COMMON = ["--callsign", "JA1CALL", "--session-id", "42", "--audio-device", "0,1", "--rig-model", "1",
          # Hamlib's Dummy hangs on every command given "-r none"; any path it can ignore works (2026-11-08).
          "--rig-port", "/dev/null", "--set-mode", "PKTUSB", "--tx-peak", "0.066"]


#: With the medium's modelled drive (``--drive keyed``) the stations key the deployable's shipped drive: no one peak for
#: every waveform (``--tx-peak 0.066`` scales a robust burst and a coherent one to the same peak, a 3.9 dB family gap
#: where the shipped natural drive keys 6.6 dB), and no calibration ramp (the Dummy rig has no ALC meter): the natural
#: drive, as the IC-7300's calibration resolves to on the bench. `arq.phy.KEYED_POWER_*` are this drive's powers.
#: Since A13 Step 2 (2026-12-11) a station with no calibration is in limp mode (no rung 0 or 15): to model a
#: calibrated rig, pass the stations a `--drive-table` naming the stack-sim dial's band ("20m"), as A13's L2 did.
KEYED_DRIVE = ["--no-calibrate-drive"]


def station_common(drive: str) -> list[str]:
    """The stations' common flags for the medium's drive model (``normalised``: `COMMON`, unchanged)."""
    if drive != "keyed":
        return list(COMMON)
    i = COMMON.index("--tx-peak")
    return [*COMMON[:i], *COMMON[i + 2:], *KEYED_DRIVE]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _payload(n: int, seed: int) -> bytes:
    rnd = random.Random(seed)
    return "".join(rnd.choice("abcdefghijklmnopqrstuvwxyz \n") for _ in range(n)).encode()


#: A station's exit codes that mean the session can never complete (`station_v0_03`: EXIT_PREFLIGHT,
#: EXIT_PTT_UNVERIFIED, EXIT_WATCHDOG, EXIT_AUDIO). Exit 1 (a session that ended not done) is not one: the peer may
#: still linger.
STATION_ABORT_CODES = (2, 3, 4, 5)


#: How long the initiator is held for the responder to start streaming to the medium.
STATION_READY_TIMEOUT_S = 120.0


def _await_connect(log: Path, station: str, proc: subprocess.Popen,
                   timeout_s: float = STATION_READY_TIMEOUT_S, poll_s: float = 0.5) -> bool:
    """Hold the initiator until ``station`` is connected to the medium (its ``connect`` event in the medium's log).

    On air a responder listens long before it is called. The runner used to give it a fixed 3 s head start, and a
    station takes ~12 s to start on the bench-b but ~31 s on the CM5 (2026-12-07). So on the CM5 the initiator's first
    short CONNECT keyed before the responder was listening, and every run paid the 30 s robust re-call (wgn20 10 kB:
    86.7 s to delivery against 34.5 s). Returns False if the station exits or the wait times out; the run then goes on
    and its scores show it.
    """
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s and proc.poll() is None:
        try:
            for ln in log.read_text().splitlines():
                e = json.loads(ln)
                if e.get("event") == "connect" and e.get("station") == station:
                    return True
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        time.sleep(poll_s)
    return False


def _stop(p: subprocess.Popen, name: str, grace_s: float = 20.0) -> None:
    """SIGTERM a station and wait: its own teardown un-keys and stops its rigctld (never kill -9 first)."""
    if p.poll() is not None:
        return
    p.send_signal(signal.SIGTERM)
    try:
        p.wait(grace_s)
    except subprocess.TimeoutExpired:
        print(f"  {name} ignored SIGTERM for {grace_s:.0f} s; killing", flush=True)
        p.kill()
        p.wait()


def _lan_ip(peer: str) -> str:
    """This machine's address on the route to ``peer`` (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((peer, 9))
        return s.getsockname()[0]


def _remote(host: str, repo: str, py: str, argv: list[str], env: dict[str, str],
            ssh_opts: tuple[str, ...] = ()) -> list[str]:
    import shlex
    # A non-login ssh shell has no Homebrew on its PATH, and the station spawns rigctld by name (2026-11-08).
    env = {"PATH": "/opt/homebrew/bin:/usr/local/bin:$PATH", **env}
    assigns = " ".join(f"{k}={v}" if k == "PATH" else f"{k}={shlex.quote(v)}" for k, v in env.items())
    return [*SSH, *ssh_opts, host,
            f"cd {shlex.quote(repo)} && {assigns} exec {shlex.quote(py)} -u " + " ".join(map(shlex.quote, argv))]


#: Rungs gated off a path whose Doppler is unknown (the calm class, `ladder_scorecard.md`) and the opt-in top
#: rung; the "best" rung a burst is scored against comes from the rest, by declared floor.
_GATED = {0, 11, 15}


def _last_session(lines: list[dict], marker: str) -> list[dict]:
    """The events after the last ``marker`` (a log appended across runs counts only the newest session)."""
    idx = [i for i, e in enumerate(lines) if e.get("event") == marker]
    return lines[idx[-1]:] if idx else lines


def adaptation(out: Path, ev: list[dict]) -> dict:
    """Per direction: each received burst against the medium's scheduled SNR at that moment."""
    import numpy as np
    from arq.rate_control import DEFAULT_LADDER
    snr_ev = [e for e in ev if e["event"] == "snr" and e.get("pairs")]
    if len(snr_ev) < 2:
        return {}
    walls, ts = np.array([e["wall"] for e in snr_ev]), np.array([e["t"] for e in snr_ev])
    fs = next((float(e["fs"]) for e in ev if e["event"] == "serve"), None)
    # Lockstep: a station's stamps run on the medium's sample count from where its clock went live, so they map
    # exactly; real time interpolates through the medium's wall stamps (both on the wall clock).
    clocks = {e["station"]: e for e in ev if e["event"] == "clock"}

    def at(name: str, wall: float) -> float:
        c = clocks.get(name)
        if c is not None and fs:
            return c["base_index"] / fs + (wall - c["base_wall"])
        return float(np.interp(wall, walls, ts))
    floors = {i: float(p.snr_floor_db) for i, p in enumerate(DEFAULT_LADDER)}
    rate = {i: float(p.info_bps) for i, p in enumerate(DEFAULT_LADDER)}
    res, rows = {}, []
    for rx_name, tx_name in (("B", "A"), ("A", "B")):
        key = f"{tx_name}>{rx_name}"
        sched = np.array([e["pairs"].get(key, np.nan) for e in snr_ev])
        bursts = []
        for e in _last_session([json.loads(line) for line in open(out / f"{rx_name}.jsonl")], "start"):
            if e.get("event") != "rx" or not e.get("heard") or e.get("snr4k_db") is None:
                continue
            t = at(rx_name, e["window_open_wall"])
            truth = float(np.interp(t, ts, sched))
            r = int(e["rung_used"])
            best = max((i for i in floors if i not in _GATED and floors[i] <= truth), key=lambda i: rate[i],
                       default=None)
            row = {"dir": key, "t": round(t, 1), "scheduled_db": round(truth, 2), "reported_db": e["snr4k_db"],
                   "data": "DATA" in (e.get("frames") or []), "state": e.get("state"),
                   "rung": r, "floor_db": floors[r], "slots": e.get("slots"), "heard": e.get("heard"),
                   "best_rung": best, "rate_vs_best": round(rate[r] / rate[best], 3) if best is not None else None}
            bursts.append(row)
            rows.append(row)
        if not bursts:
            continue
        err = np.array([b["reported_db"] - b["scheduled_db"] for b in bursts])
        # Rate and loss are scored on DATA bursts in active windows only: control rides the anchor by design, and
        # an idle window's "slots" are detection slots, not frames sent.
        data = [b for b in bursts if b["data"] and b["state"] == "active"]
        # Frames lost: DATA frames the transmitter keyed against DATA frames the receiver decoded, over the session
        # (retransmissions included). A window's "slots" is its receive plan, not frames sent: a one-frame robust
        # burst is planned as 2-3 slots, which read as 1/3 heard (2026-11-08).
        sent = sum((e.get("frames") or []).count("DATA") for e in _last_session(
            [json.loads(line) for line in open(out / f"{tx_name}.jsonl")], "start") if e.get("event") == "tx")
        heard = sum(int(b["heard"]) for b in bursts if b["data"])
        res[key] = {"bursts": len(bursts), "data_bursts": len(data),
                    "data_frames_sent": sent, "data_frames_decoded": heard, "data_frames_lost": sent - heard,
                    "estimate_error_db": {"mean": round(float(err.mean()), 2), "std": round(float(err.std()), 2)},
                    "over_rated": sum(b["floor_db"] > b["scheduled_db"] for b in data),
                    "median_headroom_db": (round(float(np.median([b["scheduled_db"] - b["floor_db"] for b in data])), 2)
                                           if data else None),
                    "median_rate_vs_best": (float(np.median([b["rate_vs_best"] for b in data
                                                             if b["rate_vs_best"] is not None]))
                                            if data else None)}
    with open(out / "adaptation.jsonl", "w") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    return res


def delivery_s(out: Path) -> float | None:
    """Seconds from the initiator's first key-down to the end of its last DATA key-down, on its own clock, or None.

    The transfer time an incumbent comparison counts (the Winlink/N5TW simulator study's bytes per minute): `span_s`
    also holds the responder's linger and both closing CW IDs, which cost a 5 kB session at 0 dB@4k 133.5 against
    309 bps (stack-sim, 2026-11-14). The last DATA key-down bounds delivery from above: the message is whole at or
    before its end."""
    try:
        tx = [json.loads(line) for line in open(out / "A.jsonl") if '"event": "tx"' in line]
    except OSError:
        return None
    data = [e for e in tx if "DATA" in e.get("frames", ())]
    if not tx or not data:
        return None
    return float(data[-1]["t"] - tx[0]["t"] + data[-1].get("airtime_s", 0.0))


def score(out: Path, payload: bytes) -> dict:
    ev = _last_session([json.loads(line) for line in open(out / "medium.jsonl")], "serve")
    kd = [e for e in ev if e["event"] == "keydown"]
    inbox = sorted(p for p in (out / "inbox").glob("*") if p.suffix != ".json")
    got = inbox[-1].read_bytes() if inbox else b""
    done = {}
    for name in ("A", "B"):
        text = (out / f"{name}.out").read_text(errors="replace")
        line = [ln for ln in text.splitlines() if ln.startswith("session done:")]
        done[name] = line[-1] if line else None
    t_first = min((k["t_start"] for k in kd), default=0.0)
    t_last = max((k["t_end"] for k in kd), default=0.0)
    return {
        "delivered_bit_exact": got == payload, "delivered_bytes": len(got), "payload_bytes": len(payload),
        "session_done": done, "keydowns": len(kd),
        "keydown_s": {n: round(sum(k["t_end"] - k["t_start"] for k in kd if k["station"] == n), 2) for n in "AB"},
        "span_s": round(t_last - t_first, 2), "collisions": collisions(kd),
        "audio_without_ptt": [e for e in ev if e["event"] == "audio_without_ptt"],
        "late_blocks": sum(e["event"] == "late" for e in ev),
        "tx_underruns": max((e["count"] for e in ev if e["event"] == "tx_underrun"), default=0),
        "goodput_bps": round(8 * len(got) / (t_last - t_first), 1) if got == payload and t_last > t_first else None,
        "delivery_s": (round(d_s, 2) if (d_s := delivery_s(out)) is not None else None),
        "goodput_to_delivery_bps": (round(8 * len(got) / d_s, 1) if got == payload and d_s else None),
        "adaptation": adaptation(out, ev),
        # Lockstep's compute model per station (harness PRD §9): the machine it models and what it charged.
        "compute_model": {n: json.loads(p.read_text()) for n in "AB" if (p := out / f"{n}.compute.json").exists()},
    }



def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--snr", default="12", help="the medium's SNR@4k schedule, a `stacksim.scenarios` spec")
    ap.add_argument("--snr-ab", default=None, help="A to B only")
    ap.add_argument("--snr-ba", default=None, help="B to A only")
    ap.add_argument("--fading", default=None, help="Watterson fading on both paths, a `channel_sim` profile name")
    ap.add_argument("--fading-ab", default=None, help="A to B only ('none' for AWGN)")
    ap.add_argument("--fading-ba", default=None, help="B to A only")
    ap.add_argument("--drift-hz-s", type=float, default=0.0, help="each transmitter's carrier drift while keyed")
    ap.add_argument("--drift-cfo-hz", type=float, default=0.0, help="A's carrier offset at key-on (B: negative)")
    ap.add_argument("--erase-after", default=None, metavar="STATION:K:S",
                    help="instrument: station's K-th key-down reaches no receiver from S s into it (a lost frame, preamble heard)")
    ap.add_argument("--drive", choices=("normalised", "keyed"), default="normalised",
                    help="the medium's drive model (stacksim.medium): keyed puts each family at its keyed power")
    ap.add_argument("--snr-ref", choices=("anchor", "robust"), default="anchor",
                    help="with --drive keyed: the family whose arrival SNR the schedule names")
    ap.add_argument("--payload-bytes", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=0, help="the medium's noise and the payload")
    ap.add_argument("--cap-s", type=float, default=900.0, help="wall-clock cap for the session")
    ap.add_argument("--out", default=None)
    ap.add_argument("--b-remote", default=None, metavar="HOST:REPO", help="run the responder on another machine")
    ap.add_argument("--b-python", default=".venv/bin/python", help="the remote repo's interpreter")
    ap.add_argument("--medium-remote", default=None, metavar="HOST:REPO",
                    help="run the medium on another machine, so its clock does not share CPU with the stations")
    ap.add_argument("--medium-python", default=".venv/bin/python")
    ap.add_argument("--no-b-tunnel", dest="b_tunnel", action="store_false",
                    help="let the remote responder reach the medium directly instead of through an ssh tunnel")
    ap.add_argument("--station-env", action="append", default=[], metavar="KEY=VAL",
                    help="an environment variable for both stations (an A/B arm's switch), repeatable")
    ap.add_argument("--lockstep", action="store_true",
                    help="lockstep: the medium steps only while both stations wait (prd_harnesses_2026-11-25.md §8)")
    ap.add_argument("station_args", nargs="*", help="after --: passed to both stations")
    a = ap.parse_args(argv)
    if a.lockstep and (a.b_remote or a.medium_remote):
        # The remote launch passes only --station-env to the far station, so its shim would run on wall time against a
        # lockstep medium: refuse rather than run it silently wrong (prd_harnesses_2026-11-25.md §8, not built yet).
        ap.error("--lockstep runs both stations and the medium on this machine; remote stations are not supported yet")
    out = Path(a.out or _REPO / "results" / "stacksim" / time.strftime("%Y%m%dT%H%M%S"))
    (out / "inbox").mkdir(parents=True, exist_ok=True)
    payload = _payload(a.payload_bytes, a.seed)
    (out / "payload.txt").write_bytes(payload)
    port = _free_port()
    remote = a.b_remote.split(":", 1) if a.b_remote else None
    mremote = a.medium_remote.split(":", 1) if a.medium_remote else None
    def _host(target: str) -> str:
        return socket.gethostbyname(target.rsplit("@", 1)[-1])     # "user@host" for ssh, the host to resolve
    if mremote:
        ip = _host(mremote[0])                          # every station streams to the medium's machine
    else:
        ip = _lan_ip(_host(remote[0])) if remote else "127.0.0.1"
    env = dict(os.environ, STACKSIM_MEDIUM=f"{ip}:{port}")
    if a.lockstep:
        env["STACKSIM_LOCKSTEP"] = "1"
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        env.setdefault(v, "1")
    run_tag = f"stacksim-{out.name}"
    senv = dict(kv.split("=", 1) for kv in a.station_env)
    env.update(senv)
    # Unique per run: named by scenario alone, a campaign's run appended to an earlier campaign's remote logs and
    # its score counted both sessions (2026-11-08).
    rdir = f"results/stacksim/{out.parent.name}/{out.name}"
    margv = ["-m", "stacksim.medium", "--host", "0.0.0.0" if (remote or mremote) else "127.0.0.1",
             "--port", str(port), "--snr", a.snr, *(["--snr-ab", a.snr_ab] if a.snr_ab else []),
             *(["--snr-ba", a.snr_ba] if a.snr_ba else []), "--seed", str(a.seed),
             *[x for k in ("fading", "fading_ab", "fading_ba") if getattr(a, k)
               for x in (f"--{k.replace('_', '-')}", getattr(a, k))],
             *(["--drift-hz-s", str(a.drift_hz_s)] if a.drift_hz_s else []),
             *(["--drift-cfo-hz", str(a.drift_cfo_hz)] if a.drift_cfo_hz else []),
             *(["--erase-after", a.erase_after] if a.erase_after else []),
             *(["--lockstep-stations", "2"] if a.lockstep else []),
             *(["--drive", "keyed", "--snr-ref", a.snr_ref] if a.drive == "keyed" else [])]
    if mremote:
        mlog = f"{rdir}/medium.jsonl"
        subprocess.run([*SSH, mremote[0], f"mkdir -p {mremote[1]}/{rdir}"], check=True, timeout=HELPER_TIMEOUT_S)
        med = subprocess.Popen(_remote(mremote[0], mremote[1], a.medium_python, [*margv, "--log", mlog], {}),
                               cwd=_REPO, stdout=open(out / "medium.out", "w"), stderr=subprocess.STDOUT)
        time.sleep(2.0)
    else:
        med = subprocess.Popen([PY, "-u", *margv, "--log", str(out / "medium.jsonl")],
                               cwd=_REPO, env=env, stdout=open(out / "medium.out", "w"), stderr=subprocess.STDOUT)
    time.sleep(1.0)
    extra = list(a.station_args)
    procs = {}
    if remote:
        subprocess.run([*SSH, remote[0], f"mkdir -p {remote[1]}/{rdir}/inbox"], check=True, timeout=HELPER_TIMEOUT_S)
    for name, role, more in (("B", "responder", ["--inbox", str(out / "inbox")]),
                             ("A", "initiator", ["--message-file", str(out / "payload.txt")])):
        log = str(out / f"{name}.jsonl")
        if name == "B" and remote:
            more, log = ["--inbox", f"{rdir}/inbox"], f"{rdir}/B.jsonl"
            argv = ["scripts/stacksim/station.py", "--role", role, *station_common(a.drive), *more, "--log", log,
                    "--tag", run_tag, *extra]
            # macOS Local Network privacy refuses an ssh-started Homebrew Python any LAN connection ("No route
            # to host", while the system's nc reaches the same host, 2026-11-08): by default the responder dials
            # its own loopback and its ssh session forwards that port to the medium.
            target, opts = env["STACKSIM_MEDIUM"], ()
            if a.b_tunnel:
                opts = ("-o", "ExitOnForwardFailure=yes", "-R", f"{port}:{ip}:{port}")
                target = f"127.0.0.1:{port}"
            cmd = _remote(remote[0], remote[1], a.b_python, argv,
                          {**senv, "STACKSIM_MEDIUM": target, "STACKSIM_NAME": name,
                           "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}, opts)
        else:
            cmd = [PY, "-u", STATION, "--role", role, *station_common(a.drive), *more, "--log", log, "--tag", run_tag,
                   *extra]
        procs[name] = subprocess.Popen(cmd, cwd=_REPO, env=dict(env, STACKSIM_NAME=name),
                                       stdout=open(out / f"{name}.out", "w"), stderr=subprocess.STDOUT)
        if name == "B":
            if mremote:
                time.sleep(3.0)
            else:
                _await_connect(out / "medium.jsonl", "B", procs["B"])
    print(f"stack-sim: {out}  medium :{port}  SNR {a.snr}  {a.payload_bytes} B  cap {a.cap_s:.0f} s", flush=True)
    t0 = time.monotonic()
    aborted, interrupted = None, False
    try:
        while any(p.poll() is None for p in procs.values()) and time.monotonic() - t0 < a.cap_s:
            # A station that refused to start (preflight, the antenna interlock) or failed safe (PTT unverified,
            # watchdog) can never finish the session: stop the run now instead of letting the peer idle to the cap
            # (2026-11-13: a station without its .env refused to key and both lanes sat 18 min).
            dead = [n for n, p in procs.items() if p.poll() in STATION_ABORT_CODES]
            if dead:
                aborted = {n: procs[n].poll() for n in dead}
                print(f"stack-sim: station {', '.join(dead)} aborted (exit {aborted}); stopping the run", flush=True)
                break
            time.sleep(1.0)
    except KeyboardInterrupt:
        # Ctrl-C: tear down as at the cap (the stations, the remote ones, the medium), never orphan them.
        interrupted = True
        print("stack-sim: interrupted; tearing down", flush=True)
    capped = any(p.poll() is None for p in procs.values()) and not aborted and not interrupted
    if remote and procs["B"].poll() is None:
        # SIGTERM on the local ssh does not reach the remote station: signal it there, by its run tag.
        subprocess.run([*SSH, remote[0], f"pkill -TERM -f -- '--tag {run_tag}'"], timeout=HELPER_TIMEOUT_S)
    for name in ("A", "B"):
        _stop(procs[name], name)
    if remote:
        subprocess.run(["scp", "-q", *SSH_OPTS, "-r", f"{remote[0]}:{remote[1]}/{rdir}/inbox", f"{remote[0]}:{remote[1]}/{rdir}/B.jsonl",
                        str(out)], check=False, timeout=HELPER_TIMEOUT_S)
    if mremote:
        subprocess.run([*SSH, mremote[0], f"pkill -INT -f -- 'stacksim.medium --host 0.0.0.0 --port {port}'"],
                       timeout=HELPER_TIMEOUT_S)
        try:
            med.wait(15)
        except subprocess.TimeoutExpired:
            med.kill()
        subprocess.run(["scp", "-q", *SSH_OPTS, f"{mremote[0]}:{mremote[1]}/{mlog}", str(out)], check=False, timeout=HELPER_TIMEOUT_S)
    else:
        med.send_signal(signal.SIGINT)
        try:
            med.wait(15)
        except subprocess.TimeoutExpired:   # as the remote medium: a slow exit must not lose the run's summary
            med.kill()
    rec = {"station_env": senv, "medium_remote": a.medium_remote, "b_tunnel": bool(remote and a.b_tunnel),
           "snr": a.snr, "snr_ab": a.snr_ab, "snr_ba": a.snr_ba, "fading": a.fading, "fading_ab": a.fading_ab,
           "fading_ba": a.fading_ba, "payload_bytes": a.payload_bytes, "seed": a.seed,
           "station_args": extra,
           "b_remote": a.b_remote,
           "capped": capped, "aborted": aborted, "interrupted": interrupted,
           "station_exit": {n: p.poll() for n, p in procs.items()}, "wall_s": round(time.monotonic() - t0, 1), **score(out, payload)}
    # Validity is the run's, written here (owner GO 2026-11-25, `prd_harnesses_2026-11-25.md` §7): a late block, an
    # underrun or no key-down voids it, and `scripts/stacksim/score.py` never scores a void run.
    from scripts.stacksim.score import run_validity
    rec["valid"], rec["void_reasons"] = run_validity({k: rec.get(k) for k in ("late_blocks", "tx_underruns", "keydowns")})
    (out / "summary.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps({k: rec[k] for k in ("delivered_bit_exact", "keydowns", "span_s", "goodput_bps",
                                          "collisions", "late_blocks", "tx_underruns", "capped")}), flush=True)
    for k, v in rec["adaptation"].items():
        print(f"  {k}: {json.dumps(v)}", flush=True)
    if rec["audio_without_ptt"]:
        print(f"  audio without PTT: {rec['audio_without_ptt']}", flush=True)
    return 0 if rec["delivered_bit_exact"] and not capped else 1


if __name__ == "__main__":
    raise SystemExit(main())
