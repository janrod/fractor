"""A real bidirectional exchange between two bench radios, and what the turnaround actually costs.

The one-way sweeps (`run_direction.py`) prove a rung decodes through a radio pair. They do not
exercise the protocol: PTT turnaround, derived listen windows, ACKs, selective repeat, rate
adaptation, and a clean close. That is Stage 2 of the field campaign
(`docs/reference/field_campaign_v03.md`), and the bench is a better place to measure it than a field
day, because a bench run is repeatable and both forensic logs land on one machine.

WHAT "BIDIRECTIONAL" MEANS HERE. In v0.03 a session's payload flows ONE way: the station sets
`data = args.message.encode() if role is INITIATOR else b""`, so the responder ACKs but carries no
payload. A single session is therefore bidirectional in turn-taking, not in bytes. To exercise both
radios as transmitter AND receiver under the protocol this runs TWO MIRRORED SESSIONS, swapping the
roles, and reports each separately.

THE NUMBER THIS EXISTS FOR. The turn protocol budgets `turnaround_s` (0.5 s by default, negotiated
upward from the peer's declared value) with a `listen_guard_s` (1.0 s) margin, and the station
already measures its true record-end -> key-up span every turn and logs
`timing {span_s, slot_s, fits}`. A span over slot eats the guard; past slot+guard the reply is
genuinely late and costs a retransmit. This is the known Python-vs-port debt, and the point of the
run is to give it a measured value on ordinary hardware instead of an estimate.

SNR CAVEAT: the Stage 2 runbook requires a calibration sequence (AGC off, a band-noise recording, a
calibration frame gated at |reported - known| <= 1.0 dB) before any reported SNR means anything --
the estimator carries a modelled +9.5 dB offset on the 48 kHz rungs. That calibration is NOT run
here, so treat every SNR in these logs as uncalibrated.

Rig model, CAT port, baud and the audio codec all come from `bench_rigs.RIGS` and `Rig.codec()`
rather than being retyped, so this cannot drift from the harness that proved the pair. The codec
is passed to each station by NAME (`--audio-device "USB Audio CODEC"`), verified here to resolve
uniquely to the devices `codec()` pins, and resolved per direction by the station itself -- never
as an index, which goes stale when CoreAudio re-enumerates between processes (2026-09-14).

Env: INIT / RESP (rig names, default INIT=tx500 RESP=ic7300), MSG_FILE (payload; default the built-in
CQ string), SESSION_ID (default 77), MAX_KEYDOWNS (default 60), MAX_BURST (default 16),
TAPS=N to set the equalizer span at BOTH ends (the ic7300 -> ftx1f leg needs 12), T2=1 to add
--t2 at BOTH ends (a NO-OP since 2026-09-13: T/2 is the station default; use NO_T2=1 for a
symbol-spaced control), TX_PEAK (station transmit drive; TX_PEAK_<RIG> overrides it for one radio, e.g.
TX_PEAK_TX500=0.45 TX_PEAK_IC7300=0.9 -- the rigs want different drive and a shared value is wrong),
BOTH_WAYS=0 to run only the first direction, TIMEOUT_S (default 900),
DRY=1 (default) to print the commands and exit without keying. Set DRY=0 to transmit.

TWO MACHINES (2026-09-30): REMOTE_<RIG>=host:repo runs that rig's station on another Mac over ssh
(e.g. REMOTE_FTX1F=bench-a.local:Dev/fractor-bench). Its CAT checks run there too
(`bench_rigs.Rig`), its forensic log is written at the SAME absolute path on that machine (both are
the same user) and copied back after the run, its stdout streams back into the local `.out`, and a
stop is a SIGTERM delivered on that machine so the station's own teardown un-keys the rig. The run
refuses unless the remote checkout is at this checkout's commit: a pair flying two different builds
is not a measurement of either.
"""
from __future__ import annotations
import os, sys, json, time, glob, subprocess, shlex
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, RIGS, ssh_cmd, SSH

REPO = str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists()))
PY = os.path.join(REPO, ".venv/bin/python")
STATION = os.path.join(REPO, "scripts/stations/station_v0_03.py")
INIT = os.environ.get("INIT", "tx500")
RESP = os.environ.get("RESP", "ic7300")
SESSION_ID = os.environ.get("SESSION_ID", "77")
MAX_KEYDOWNS = os.environ.get("MAX_KEYDOWNS", "60")
MAX_BURST = os.environ.get("MAX_BURST", "16")
TIMEOUT_S = float(os.environ.get("TIMEOUT_S", "900"))
DRY = os.environ.get("DRY", "1") == "1"
T2 = os.environ.get("T2") == "1"
# STALE SINCE 2026-09-13: `--t2` is now the station DEFAULT (owner gate), so T2=1 is a no-op and
# this harness has no way to turn T/2 OFF. Add NO_T2 -> `--no-t2` if a symbol-spaced control is
# ever wanted; nothing needs it today, since T/2 is the configuration under test.
NO_T2 = os.environ.get("NO_T2") == "1"
# Equalizer SPAN override, passed to BOTH ends. The IC-7300 -> FTX-1F direction needs 12 taps:
# the shipped 6 score 0/3 on rungs v4-2 and v4-1 where 12 score 3/3, because that path stacks two
# impairments (the 7300's transmit chain needs T/2 SPACING, which 6 taps already give; the FTX's
# receiver additionally needs the SPAN). Without this the reverse leg fails for a reason already
# known, which would waste a keyed run. Unset = each rung's shipped value.
TAPS = os.environ.get("TAPS")
TX_PEAK = os.environ.get("TX_PEAK")        # station transmit drive; None = its natural amplitude
TURNAROUND = os.environ.get("TURNAROUND")  # half-duplex slot, s (<=2.55: the wire carries 10ms units)
LISTEN_GUARD = os.environ.get("LISTEN_GUARD")   # patience before seizing the turn, s (local, no cap)
ACQ_GATE = os.environ.get("ACQ_GATE")      # CFAR gate K: skip demodulation below K x trace median
# ALLOW_CROSS_FS: put the 4 kHz robust rungs (16-21) INTO the live ladder. Without it
# station_v0_03.py:522-526 filters the ladder to the anchor's own sample rate -- 48 kHz -- so every
# session this harness has ever run carried rungs 3..0 ONLY. That invalidated a 2026-09-25 claim
# that "the selector never reaches for a robust rung": they were never candidates. Set it to ask
# whether the ladder descends BELOW the anchor when a robust rung is actually available (F5).
ALLOW_CROSS_FS_OFF = os.environ.get("ALLOW_CROSS_FS") == "0"   # default on since 2026-10-06
# ROBUST_ESTABLISH: advertise robust_control and fall the CONNECT back to the crawl rungs. Needed
# to OPEN a session below the coherent control floor; not needed merely to descend within one.
ROBUST_ESTABLISH_OFF = os.environ.get("ROBUST_ESTABLISH") == "0"   # default on since 2026-10-06
# WHITEN: the narrowband-QRM front end, receiver-only and default OFF on the station.
# Both are measured in `sim` ONLY -- the register's own note is that they have never run against a
# real receiver's AGC -- and the HackRF interferer is the first stimulus this bench has that can
# test them. RECEIVER-side flags, so for a one-direction run only the receiving end needs them;
# they are set at both ends so a BOTH_WAYS run stays symmetric and interpretable.
WHITEN = os.environ.get("WHITEN") == "1"
# The CRC-gated whitening FALLBACK (prd_conditional_whitening_2026-10-03.md), receiver-only and
# default OFF; set at both ends for the same symmetry reason as WHITEN.
WHITEN_FALLBACK = os.environ.get("WHITEN_FALLBACK") == "1"
WHITEN_FALLBACK_TRIGGER = os.environ.get("WHITEN_FALLBACK_TRIGGER")   # "any" / "none" / unset
SCHEDULED_END = os.environ.get("SCHEDULED_END")   # "1" on / "0" off / unset = station default (on since 2026-10-02)
DETECTED_ACK = os.environ.get("DETECTED_ACK")   # "1" on / "0" off / unset = station default (on since 2026-09-30)
ACQ_GATE_AUDIT = os.environ.get("ACQ_GATE_AUDIT")   # run every Nth window ungated and log misses
BOTH = os.environ.get("BOTH_WAYS", "1") == "1"
# Every bench station identifies as the OWNER (JA1CALL): the station keys a CW ID since
# 2026-09-28, and a made-up call might be a real person's.
CALLS = {"tx500": "JA1CALL", "ic7300": "JA1CALL", "ftx1f": "JA1CALL"}
# Default to a DURABLE path, not /tmp. A single run of this harness writes hundreds of MB of
# AirSpy control IQ plus the forensic logs and failed-receive captures, and on 2026-09-13 that
# whole set was one session-end away from being lost. Raw captures are the one artefact that
# cannot be regenerated -- the radios were in a particular state at a particular level -- so they
# do not belong anywhere the OS reaps. OUTDIR still overrides.
OUT = os.environ.get("OUTDIR", os.path.expanduser("~/fractor-bench-data/two_station_exchange"))


def cat_of(name):
    """(model, port, baud) as bench_rigs holds them -- never retyped here."""
    c = RIGS[name]["cat"]
    return c[2], c[4], c[6]


STOP_WAIT_S = 40.0   # > the station's TEARDOWN_BUDGET_S (release + watchdog join + rig close)


def _stop_station(p: subprocess.Popen, who: str, rig: Rig | None = None,
                  logp: str | None = None) -> None:
    """SIGTERM a station and wait for its teardown to finish, so its exit code is recorded.

    The station's signal handler un-keys, verifies and closes the rig inside its teardown budget.
    Not waiting left ``returncode`` as None, which reads like a hang. There is deliberately NO
    SIGKILL fallback: a hard-killed station orphans its rigctld, which holds the serial port and
    can hold PTT. A station still alive after the wait is announced, and the fail-closed PTT
    check that follows decides whether the run may continue. A REMOTE station is signalled on
    its own machine; `p` is then the local ssh, which exits when the station does."""
    if rig is not None and rig.remote:
        remote_stop(rig, logp)
    else:
        p.terminate()
    try:
        p.wait(timeout=STOP_WAIT_S)
    except subprocess.TimeoutExpired:
        print(f"  WARNING: {who} still running {STOP_WAIT_S:.0f}s after SIGTERM -- NOT force-killing "
              f"(an orphaned rigctld could hold PTT); check the rig")


# Environment a REMOTE station needs from this one. The operator's station identity in `.env`
# (callsign, rig port, audio device...) must NOT follow it across: it names THIS machine's radio,
# and `FRACTOR_PTT_PORT` pointing the Mac Mini at the IC-7300's port is exactly the failure. Every
# identity the station needs is passed as a flag by `build`. Everything else FRACTOR_* is a switch
# (the antenna interlock above all, which the remote has no `.env` to supply) and does follow.
_IDENTITY_ENV = {"FRACTOR_CALLSIGN", "FRACTOR_GRID", "FRACTOR_RIG_MODEL", "FRACTOR_RIG_PORT",
                 "FRACTOR_RIG_BAUD", "FRACTOR_PTT_PORT", "FRACTOR_AUDIO_DEVICE",
                 "FRACTOR_SOUNDING_FREQ_HZ"}
_BLAS_ENV = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


def remote_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k.startswith("FRACTOR_") and k not in _IDENTITY_ENV}
    env.update({k: os.environ.get(k, "1") for k in _BLAS_ENV})
    return env


TMUX_SESSION = os.environ.get("REMOTE_TMUX", "fractor")


def remote_launch(rig: Rig, cmd: list[str], logp: str) -> list[str]:
    """The local argv that runs station `cmd` (built with this machine's paths) on `rig`'s host.

    The station is started inside the remote tmux session (REMOTE_TMUX, default `fractor`), NOT
    directly under ssh: macOS gives a process started over ssh DIGITAL SILENCE on every input
    device (measured 2026-09-30: 0 of 96 000 samples non-zero on the FTX-1F codec and on an
    unrelated USB microphone alike), with no error. A tmux server started from Terminal carries
    Terminal's microphone permission to what it launches; `~/fractor-mic-setup.sh` on the remote
    starts it and triggers the one-time permission prompt.

    The command goes into a launcher file (`exec`, so the station IS the process a stop signals)
    and the ssh session streams the station's output back until the station exits, so the local
    Popen behaves exactly as it does for a local station: stdout into the `.out`, exit when done.
    The interpreter and script are re-pointed at the remote checkout; the log path is kept, since
    both machines are the same user."""
    host, repo = rig.remote
    rcmd = [".venv/bin/python", "-u", "scripts/stations/station_v0_03.py"] + cmd[2:]
    env = " ".join(f"{k}={shlex.quote(v)}" for k, v in sorted(remote_env().items()))
    launch, out, pid = logp + ".launch.sh", logp + ".remote.out", logp + ".pid"
    # The launcher records its own PID, then `exec`s the station INTO that PID: the station is
    # exactly the process `pid` names. Liveness and stopping use that PID, never a command-line
    # pattern -- a pattern also matches this ssh session's own shell (whose command line carries
    # the launcher text), which kept the watcher alive forever and let a stop kill the watcher
    # and orphan its `tail`, holding the ssh open (2026-10-02, weak-path run 1).
    body = (f"echo $$ > {shlex.quote(pid)}; cd {shlex.quote(repo)} && exec env {env} "
            f"{shlex.join(rcmd)} > {shlex.quote(out)} 2>&1\n")
    q = shlex.quote
    alive = f"kill -0 $(cat {q(pid)} 2>/dev/null) 2>/dev/null"
    sh = (f"mkdir -p {q(os.path.dirname(logp))} && rm -f {q(out)} {q(pid)} && "
          f"printf %s {q(body)} > {q(launch)} && "
          f"tmux new-window -d -t {q(TMUX_SESSION)} {q('/bin/zsh ' + launch)} && "
          # wait for the station to appear (up to 20 s), then stream its output until it exits;
          # the trap kills the tail however this shell ends, so the ssh can never be held open
          f"for i in $(seq 40); do {alive} && break; sleep 0.5; done; "
          f"touch {q(out)}; tail -n +1 -f {q(out)} & T=$!; trap 'kill $T 2>/dev/null' EXIT; "
          f"while {alive}; do sleep 1; done; sleep 1")
    return ssh_cmd(host, sh)


def remote_stop(rig: Rig, logp: str) -> None:
    """SIGTERM the remote station by the PID its launcher recorded, so its teardown runs there.
    Killing the local ssh would not reach it: the station runs under the remote tmux server. Never
    a command-line pattern: that also matches the watcher shell (see :func:`remote_launch`)."""
    host, _ = rig.remote
    pid = shlex.quote(logp + ".pid")
    subprocess.run(ssh_cmd(host, f"test -s {pid} && kill -TERM $(cat {pid})"),
                   capture_output=True, text=True, timeout=30)


def remote_pull(rig: Rig, logp: str) -> None:
    """Copy the remote station's forensic log and failed-receive dumps back beside the local
    `.out`. Filters, not a remote glob: a glob that matches nothing makes the remote zsh abort the
    whole transfer, which lost the log itself on the first two-machine run (2026-09-30)."""
    host, _ = rig.remote
    base = os.path.basename(logp)
    stem = base[:-len(".jsonl")] if base.endswith(".jsonl") else base
    r = subprocess.run(["rsync", "-a", "-e", " ".join(SSH), f"--include={base}",
                        f"--include={stem}_rxfail_*", "--exclude=*",
                        f"{host}:{os.path.dirname(logp)}/", os.path.dirname(logp) + "/"],
                       capture_output=True, text=True, timeout=600)
    if r.returncode != 0 or not os.path.exists(logp):
        print(f"  WARNING: could not copy {rig.name}'s log back from {host} (rc={r.returncode}): "
              f"{r.stderr.strip()[-300:]}")


def assert_remote_session(names) -> None:
    """Refuse unless each remote host has the tmux session a station must run in (see
    `remote_launch`): without it the station would record silence and fail as a plausible run."""
    for nm in names:
        rig = Rig(nm)
        if not rig.remote:
            continue
        host, _ = rig.remote
        r = subprocess.run(ssh_cmd(host, f"tmux has-session -t {shlex.quote(TMUX_SESSION)}"),
                           capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            sys.exit(f"{nm}: no tmux session {TMUX_SESSION!r} on {host}. Run ~/fractor-mic-setup.sh "
                     f"in Terminal ON {host} first: a station started over plain ssh records "
                     f"digital silence (macOS microphone permission)")


def assert_same_build(names) -> None:
    """Refuse a pair whose stations run different commits (or a remote with uncommitted edits)."""
    here = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                          cwd=REPO).stdout.strip()
    for nm in names:
        rig = Rig(nm)
        if not rig.remote:
            continue
        host, repo = rig.remote
        r = subprocess.run(ssh_cmd(host, f"cd {shlex.quote(repo)} && git rev-parse HEAD && "
                                         f"git status --porcelain --untracked-files=no | head -5"),
                           capture_output=True, text=True, timeout=30)
        lines = r.stdout.strip().splitlines()
        if r.returncode != 0 or not lines:
            sys.exit(f"{nm}: cannot read the remote checkout at {host}:{repo}: {r.stderr.strip()}")
        if lines[0] != here:
            sys.exit(f"{nm}: {host}:{repo} is at {lines[0][:12]} but this checkout is at "
                     f"{here[:12]} -- refusing to fly two different builds")
        if lines[1:]:
            sys.exit(f"{nm}: {host}:{repo} has uncommitted changes ({lines[1:]}) -- refusing")
        print(f"  {nm}: remote station on {host}:{repo} at {here[:12]} (clean)")


def audio_arg(rig: Rig) -> str:
    """The registry's codec NAME, which each station resolves per direction in its own process.

    Indices resolved here are only valid in this process: on 2026-09-14 a phone microphone left
    the CoreAudio table between this harness passing "3" / "2,1" and the stations opening them, and
    both stations opened the wrong devices. A name cannot go stale that way. It can be ambiguous,
    though -- the TX-500 and FTX-1F are both "USB Audio Device", which `Rig.codec()` separates by
    input count and a name cannot -- so refuse unless the name resolves, in each direction, to
    exactly the devices `codec()` pins.
    """
    i_in, _, i_out, _ = rig.codec()
    name = rig.cfg["codec"]
    got = []
    for kind in ("input", "output"):
        try:
            if rig.remote:     # resolved on the machine the station will run on
                got.append(rig.resolve_name(kind))
            else:
                import sounddevice as sd
                got.append(int(sd.query_devices(name, kind=kind)["index"]))
        except Exception as exc:
            raise SystemExit(f"{rig.name}: codec name {name!r} does not resolve uniquely as {kind} "
                             f"({exc}); a station cannot be pointed at it by name")
    if got != [i_in, i_out]:
        raise SystemExit(f"{rig.name}: codec name {name!r} resolves to in={got[0]} out={got[1]} but "
                         f"the registry pins in={i_in} out={i_out}; refusing an ambiguous name")
    return name


def build(name, role, msg, logp):
    rig = Rig(name)
    model, port, baud = cat_of(name)
    cmd = [PY, STATION, "--role", role, "--callsign", CALLS.get(name, "N0CALL"),
           "--session-id", SESSION_ID, "--audio-device", audio_arg(rig),
           "--rig-model", model, "--rig-port", port, "--rig-baud", baud,
           "--ptt-type", "rig", "--max-burst", MAX_BURST, "--max-keydowns", MAX_KEYDOWNS,
           # Tag the ACTUAL pair of this session, not the module-level INIT/RESP: the mirrored
           # direction would otherwise carry the first direction's label into its forensic log,
           # and a mislabelled log is worse than an unlabelled one.
           "--log", logp, "--tag", f"bench-x-{name}-{role[:4]}"]
    if name == "ic7300":
        cmd += ["--set-mode", "PKTUSB"]     # USB-D, so USB audio reaches the modulator
    if T2:
        cmd += ["--t2"]          # no-op since the 2026-09-13 gate made it the default; harmless
    if NO_T2:
        cmd += ["--no-t2"]       # the only way back to symbol-spaced now
    if TAPS:
        # Both ends, like --turnaround: the span is receiver-only and safe set at one end, but a
        # mirrored pair should be symmetric or the two directions are not comparable.
        cmd += ["--taps", TAPS]
    # BOTH ends. The ladder is what the rate loop selects from and what the receiver's pass
    # plan is built over; a pair with different ladders would have the commander asking for a
    # rung the listener never listens for. Both are station defaults since 2026-10-06, so the
    # env vars now only turn them OFF (=0); unset or =1 keeps the station default.
    if ALLOW_CROSS_FS_OFF:
        cmd += ["--no-allow-cross-fs"]
    if ROBUST_ESTABLISH_OFF:
        cmd += ["--no-robust-establish"]
    if WHITEN:
        cmd += ["--whiten"]
    if WHITEN_FALLBACK:
        cmd += ["--whiten-fallback"]
    if WHITEN_FALLBACK_TRIGGER:
        cmd += ["--whiten-fallback-trigger", WHITEN_FALLBACK_TRIGGER]
    if SCHEDULED_END == "1":
        cmd += ["--scheduled-end"]
    elif SCHEDULED_END == "0":
        cmd += ["--no-scheduled-end"]   # both ends, or the A/B is not symmetric
    if DETECTED_ACK == "1":
        cmd += ["--detected-ack"]      # PRD ack/IR 2026-09-29; both ends, or it negotiates off
    elif DETECTED_ACK == "0":
        cmd += ["--no-detected-ack"]   # the default is ON since 2026-09-30, so off must be explicit
    if TURNAROUND:
        # Set it at BOTH ends rather than relying on the negotiation to lift the slower one: the
        # two converge on max(mine, peer's), but only after a CONNECT decodes -- and a CONNECT_ACK
        # that misses the too-short window is exactly what stops the pair getting that far.
        cmd += ["--turnaround", TURNAROUND]
    if LISTEN_GUARD:
        # Both ends, necessarily: the guard is local and never negotiated, and it is the LISTENER
        # that needs the patience -- which is whichever station is waiting, and that swaps between
        # the two directions of a pair.
        cmd += ["--listen-guard", LISTEN_GUARD]
    if ACQ_GATE:
        # Skip demodulation on windows that carry no signal. Measured on the 2026-09-13 exchanges:
        # a window with nothing in it has a Schmidl-Cox peak/median ratio around 10 (peak 0.02-0.06
        # against a ~0.003 median), while a real burst sits near 260 (peak ~1.0). Most windows were
        # empty, and each one still paid a full turbo decode -- which is what pushes the turnaround
        # past the slot and desynchronises the half-duplex turn-taking. The flag's own doc says run
        # both ends gated or neither, and build() applies it to both. Audit on: the gate logs
        # whether it would have erred rather than being trusted blind.
        cmd += ["--acq-gate", ACQ_GATE]
        if ACQ_GATE_AUDIT:
            cmd += ["--acq-gate-audit", ACQ_GATE_AUDIT]
    # Transmit drive, PER RADIO. A single shared value is wrong here: the two rigs want very
    # different drive. The IC-7300 measured linear to 0.9 (tx_presence.py), while the TX-500 is
    # heavily ALC-limited -- its OOB-chosen clean point for this pair was 0.45, and its output is
    # nearly flat across a 25 dB drive range. Driving both at 0.9 would overdrive the TX-500 and
    # confound the result. TX_PEAK is the default; TX_PEAK_<RIG> overrides it for one radio.
    peak = os.environ.get(f"TX_PEAK_{name.upper()}") or TX_PEAK
    if peak:
        cmd += ["--tx-peak", peak]
    if role == "initiator":
        cmd += ["--message", msg]
    w = rig.power_w()
    if w is not None:
        cmd += ["--watts", f"{w:.1f}"]
    return cmd


def summarize(logp, label):
    """Pull the turnaround spans and the session outcome out of a forensic JSONL.

    Matched on the FIELDS a record carries rather than on an event-name key, so a rename in
    SessionLog cannot silently turn this into 'no timing records' -- which would read as a clean
    run that simply never measured anything.
    """
    if not os.path.exists(logp):
        print(f"  {label}: no log at {logp}")
        return
    # ONLY the current run's records. These logs use FIXED filenames and APPEND, so after six
    # runs the file holds six sessions -- and on 2026-09-25 a responder that was TERMINATED wrote
    # no session record, so the old "last delivered_bytes in the file" logic reported the
    # PREVIOUS run's 3072 B as that run's result. A failed session read as a clean delivery.
    # The boundary is a timestamp reset (t is monotonic within a session), which is field-based
    # like the rest of this function rather than keyed on an event name.
    recs = []
    for line in open(logp):
        try:
            recs.append(json.loads(line))
        except Exception:
            continue
    start = 0
    for i in range(1, len(recs)):
        if "t" in recs[i] and "t" in recs[i - 1] and recs[i]["t"] < recs[i - 1]["t"]:
            start = i
    recs = recs[start:]

    spans, tts, sess = [], [], None
    for d in recs:
        if "span_s" in d:
            spans.append(d)
        if "reply_latency_s" in d:
            tts.append(d)
        if "delivered_bytes" in d:
            sess = d
    if spans:
        slot = spans[0].get("slot_s") or 0.5
        over = [s for s in spans if not s.get("fits", True)]
        vals = sorted(s["span_s"] for s in spans)
        w, med = vals[-1], vals[len(vals) // 2]
        print(f"  {label}: {len(spans)} turnarounds, slot {slot}s, "
              f"worst {w:.3f}s, median {med:.3f}s, over slot {len(over)}/{len(spans)}")
        if over:
            # Do NOT call every overrun processing debt. The record measures record-end -> key-up,
            # so a span many times the slot is far more likely a listen/recovery window than decode
            # time: a responder logged 12.358 s against a 1.7 s KEEPALIVE, which no decoder spends.
            # The MEDIAN is the processing figure; the tail mixes in protocol waiting.
            print(f"    SLOT EXCEEDED on {len(over)}/{len(spans)} turns. Median {med:.3f}s is the "
                  f"processing figure against a {slot}s budget.")
            if w > 4 * slot:
                print(f"    Worst {w:.3f}s is >4x the slot -- read that as a listen/recovery window, "
                      f"NOT as decode time.")
    else:
        print(f"  {label}: NO timing records (session may not have keyed)")
    if tts:
        # The measured stages (station `turn_timing`, 2026-09-14). Medians per stage; they need not
        # sum to the reply latency, since each median is taken over its own turns.
        def med(key):
            v = sorted(t[key] for t in tts if t.get(key) is not None)
            return f"{v[len(v) // 2]:.3f}" if v else "n/a"
        print(f"    turn timing, median of {len(tts)} key-downs: reply latency {med('reply_latency_s')}s | "
              f"burst end->resolve {med('burst_end_to_resolve_s')}, localize {med('localize_s')}, "
              f"decode {med('decode_s')} ({med('decode_passes')} passes), stop {med('stop_s')}, "
              f"post-decode {med('after_decode_s')}, build {med('tx_build_s')}, PTT on {med('ptt_on_s')}")
        print(f"    key-down {med('keyed_s')}s vs airtime {med('airtime_s')}s: play overhead "
              f"{med('play_overhead_s')}s (first feed {med('first_feed_delay_s')}, DAC wait "
              f"{med('dac_wait_s')}), release {med('release_s')}s")
    if sess:
        print(f"    session: delivered={sess.get('delivered_bytes')}B done={sess.get('done')} "
              f"keydowns={sess.get('keydowns')} retx={sess.get('retransmits')} "
              # `rungs_used` exists only in the dry-run wiring test's record, not the live
              # session's -- asking for it here printed a bare None and looked like "no rungs".
              f"rung_changes={sess.get('rung_changes')} "
              f"tx_rung_final={sess.get('tx_rung_final')} peer_snr={sess.get('peer_snr_final')}")
    else:
        # A station that was terminated, crashed or timed out writes no session record. Say so
        # LOUDLY: the previous behaviour fell through to the last record in an appended file and
        # reported the PREVIOUS run's success as this one's (2026-09-25, session D).
        print(f"    session: *** NO SESSION RECORD -- this station did not complete "
              f"(terminated, crashed or timed out). Its result is UNKNOWN, not a success. ***")


def run_pair(a, b, msg, tag):
    """`a` initiates to `b`. Responder starts first: its start() transmits nothing, it listens."""
    os.makedirs(OUT, exist_ok=True)
    la = os.path.join(OUT, f"{tag}_{a}_init.jsonl")
    lb = os.path.join(OUT, f"{tag}_{b}_resp.jsonl")
    ca, cb = build(a, "initiator", msg, la), build(b, "responder", msg, lb)
    print(f"\n=== {tag}: {a} (initiator) -> {b} (responder) ===")
    for lbl, c in ((f"{b} responder", cb), (f"{a} initiator", ca)):
        shown = [x if len(x) < 60 else x[:57] + "..." for x in c]
        print(f"  {lbl}:\n    {' '.join(shlex.quote(x) for x in shown)}")
    ra, rb = Rig(a), Rig(b)
    if ra.remote:
        ca = remote_launch(ra, ca, la)
    if rb.remote:
        cb = remote_launch(rb, cb, lb)
    if DRY:
        for lbl, c, r in ((f"{b} responder", cb, rb), (f"{a} initiator", ca, ra)):
            if r.remote:
                print(f"  {lbl} runs on {r.remote[0]}:\n    {shlex.join(c)[:400]}")
        print("  DRY=1 -- not transmitting. Set DRY=0 to run.")
        return
    assert_same_build((a, b))
    assert_remote_session((a, b))
    for r in (ra, rb):
        r.assert_power_safe()
        if r.keyed():
            sys.exit(f"DANGER: {r.name} already keyed -- refusing to start")
    # CoreAudio indices MOVE. They shifted twice within minutes on 2026-09-13 as a pair of AirPods
    # connected and took indices 0/1, pushing every other device down. The commands above embed an
    # index resolved seconds earlier, and the station trusts it verbatim -- so a stale one has a
    # station transmit into the laptop speakers while its peer listens to the built-in microphone.
    # That fails as a plausible bad run rather than an obvious error, so re-resolve and refuse if
    # anything moved or does not name a USB codec.
    for nm in (a, b):
        rig = Rig(nm)
        now = audio_arg(rig)
        if now != rig.cfg["codec"]:
            sys.exit(f"DANGER: {nm}'s audio device moved between build and launch "
                     f"({rig.cfg['codec']} -> {now}); CoreAudio re-enumerated. Re-run -- and close "
                     f"whatever is attaching devices.")
        devs = rig.devices()
        i_in, _, i_out, _ = rig.codec()
        names = [devs[i_in]["name"], devs[i_out]["name"]]
        if any("USB Audio" not in n for n in names):
            sys.exit(f"DANGER: {nm} resolves to {names}, which is not a USB codec -- refusing to key.")
        where = f" on {rig.remote[0]}" if rig.remote else ""
        print(f"  {nm}: audio {now!r} = in {i_in} out {i_out} {names}{where} "
              f"(station resolves the name itself)")
    # AIRSPY CONTROL. An independent SDR recording of the whole exchange, so a failure can be
    # debugged from what was actually on the air rather than only from what each station believed
    # it heard. Direction A of the first run is the case in point: the initiator logged "decode
    # miss" on nearly every reply window, and only the pair of forensic logs together revealed the
    # reverse link was simply 18 dB weaker -- an SDR capture would have shown that directly.
    # Cost is real: complex64 at AIRSPY_FS is 8 bytes/sample, ~6.1 MB/s at 768 kHz. The rate is
    # recorded in the FILENAME because bench_rigs.airspy_audio() assumes 768000 when decoding.
    air = None
    # The AirSpy's tuning must be the rigs' dial (bench_rigs.airspy_audio decodes USB audio at
    # the tuned frequency). It was a hard-coded 28.580 MHz left from a 10 m bench, so every 40 m
    # control capture recorded the wrong band; now it must be given, and is skipped loudly if not.
    air_mhz = os.environ.get("AIRSPY_MHZ")
    if os.environ.get("AIRSPY", "1") == "1" and not air_mhz:
        print("  AirSpy SKIPPED: set AIRSPY_MHZ to the rigs' dial (MHz) for a control capture")
    if os.environ.get("AIRSPY", "1") == "1" and air_mhz:
        afs = int(os.environ.get("AIRSPY_FS", "768000"))
        apath = os.path.join(OUT, f"{tag}_{a}2{b}_airspy_fs{afs}.iq")
        nsamp = int(afs * (TIMEOUT_S + 60))
        try:
            air = subprocess.Popen(["airspyhf_rx", "-r", apath, "-f", air_mhz, "-a", str(afs),
                                    "-g", "off", "-n", str(nsamp)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1.5)
            if air.poll() is not None:
                print(f"  AirSpy exited immediately (rc={air.returncode}) -- continuing WITHOUT a "
                      f"control capture; the SDR may be busy or unplugged")
                air = None
            else:
                print(f"  AirSpy control -> {apath} ({afs/1000:.0f} kHz, ~{afs*8/1e6:.1f} MB/s)")
        except FileNotFoundError:
            print("  airspyhf_rx not found -- continuing WITHOUT a control capture")
    pr = subprocess.Popen(cb, stdout=open(lb + ".out", "w"), stderr=subprocess.STDOUT, cwd=REPO)
    # Let the responder open audio + CAT and start listening; ssh adds its own connection setup.
    time.sleep(8.0 if rb.remote else 4.0)
    pi = subprocess.Popen(ca, stdout=open(la + ".out", "w"), stderr=subprocess.STDOUT, cwd=REPO)
    t0 = time.monotonic()
    try:
        pi.wait(timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        print(f"  initiator exceeded {TIMEOUT_S:.0f}s -- terminating")
        _stop_station(pi, "initiator", ra, la)
    # The responder lingers after the close to re-answer a lost final ACK; on the robust rungs one
    # linger window is 27-47 s, so a fixed 60 s grace killed it mid-linger and lost its session
    # record (the only evidence of what it delivered) -- 2026-09-29, 0 dB robust-rung bench.
    grace = float(os.environ.get("RESP_GRACE_S", "300"))
    try:
        pr.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        print(f"  responder still running {grace:.0f}s after the initiator exited -- terminating")
        _stop_station(pr, "responder", rb, lb)
    if air is not None:
        # Stop the recorder as soon as the exchange is over. `-n` alone bounds it at
        # (TIMEOUT_S + 60) seconds of samples -- ~5.9 GB at 768 kHz -- so without this the capture
        # keeps growing after the radios go quiet, and the mirrored direction would start a SECOND
        # recorder while the first is still writing.
        air.terminate()
        try:
            air.wait(timeout=10)
        except subprocess.TimeoutExpired:
            air.kill()
        sz = os.path.getsize(apath) / 1e6 if os.path.exists(apath) else 0.0
        print(f"  AirSpy control captured {sz:.0f} MB -> {apath}")
    print(f"  wall {time.monotonic() - t0:.1f}s, initiator rc={pi.returncode} responder rc={pr.returncode}")
    for r in (Rig(a), Rig(b)):            # fail closed, same rule as every other bench harness
        if not r.unkey_verified():
            sys.exit(f"DANGER: {r.name} still keyed after the exchange")
    print("  PTT down: " + " ".join(f"{n}=ok" for n in (a, b)))
    for r, lp in ((ra, la), (rb, lb)):
        if r.remote:
            remote_pull(r, lp)
    summarize(la, f"{a} initiator"); summarize(lb, f"{b} responder")


if __name__ == "__main__":
    mf = os.environ.get("MSG_FILE")
    msg = open(mf).read() if mf else f"CQ CQ DE {CALLS.get(INIT,'N0CALL')} FRACTOR V0.03"
    print(f"payload {len(msg.encode())} bytes from {mf or '(built-in CQ)'}; "
          f"session {SESSION_ID}; t2={T2}; DRY={DRY}")
    run_pair(INIT, RESP, msg, "A")
    if BOTH:
        run_pair(RESP, INIT, msg, "B")    # mirrored: the other radio transmits the payload
    print("\nNote: SNR in these logs is UNCALIBRATED -- the Stage 2 calibration "
          "(AGC off, band-noise recording, calibration frame) was not run.")
