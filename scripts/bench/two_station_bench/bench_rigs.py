"""Bench radio registry: Hamlib CAT + USB-codec discovery + fail-closed keyed playback/capture,
so every two-station harness runs any TX -> RX pair by name (TX=ftx1f RX=tx500, IC-7300 swaps, ...).

Codecs are found by name + input-channel count, never by index (indices shift every session:
AirPods, re-plugs). The TX-500 and FTX-1F both enumerate as "USB Audio Device" (1 vs 2 inputs); the
IC-7300 as "USB Audio CODEC" (override with IC7300_CODEC; its CAT port with IC7300_PORT).
"""
from __future__ import annotations
import json, os, shlex, subprocess, sys, threading, time
import numpy as np

# The antenna interlock (radio.antenna) reads FRACTOR_ANTENNA_BAND from the environment; load the
# station's .env the way the station does, so a bench run sees the operator's declaration.
sys.path.insert(0, str(next(p for p in __import__("pathlib").Path(__file__).resolve().parents
                            if (p / "pyproject.toml").exists())))
from radio.station_env import load_dotenv  # noqa: E402
load_dotenv()

# .../<repo>/scripts/bench/two_station_bench/bench_rigs.py -> four levels up is the repo root.
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

FS = 48000
# The ladder's measured 99% occupied bandwidth (CLAUDE.md / run_rolloff_sweep). Used for the
# band-plan interlock below; pass the real figure if a harness transmits something else.
OBW_HZ = 2648.0
# scale_w: watts at Hamlib RFPOWER 1.0. cap_w: bench ceiling -- a rig with a cap is checked before
# every key-down and refuses to transmit above it, or if its power cannot be read (fail closed).
# The IC-7300 is a 100 W radio on a bench built for <=10 W into dummy loads; that is the whole point
# of the cap. The TX-500's power is front-panel only (Hamlib RFPOWER is rejected by its firmware),
# so it has no readable power and therefore no cap to enforce.
RIGS = {
    "tx500":  {"cat": ["rigctl", "-m", "2050", "-r", "/dev/cu.usbserial-0003", "-s", "9600"],
               "codec": "USB Audio Device", "nin": 1, "scale_w": None, "cap_w": None},
    # FTX-1F: scale_w DEPENDS ON THE POWER SOURCE and CAT cannot tell you which is fitted --
    # 6 W on the internal battery, 10 W on an external supply, both at RFPOWER 1.0. The default
    # below is the INTERNAL (conservative for the cap, optimistic for reporting): on 2026-09-24
    # a whole session was reported as "4.98 W" from RFPOWER 0.83 x 6.0 while the external pack
    # was fitted and the radio was actually making 8.3 W, which the owner spotted on the meter.
    # Set FTX1F_SCALE_W=10 when running from external power so logged watts mean something.
    "ftx1f":  {"cat": ["rigctl", "-m", "1051", "-r", "/dev/cu.usbserial-0002", "-s", "38400"],
               "codec": "USB Audio Device", "nin": 2,
               "scale_w": float(os.environ.get("FTX1F_SCALE_W", "6.0")), "cap_w": 10.0},
    "ic7300": {"cat": ["rigctl", "-m", "3073", "-r", os.environ.get("IC7300_PORT", "/dev/cu.usbserial-0003"),
                       "-s", os.environ.get("IC7300_BAUD", "115200")],
               "codec": os.environ.get("IC7300_CODEC", "USB Audio CODEC"), "nin": None,
               "scale_w": 100.0, "cap_w": 10.0},
    # IC-705 (bench from 2026-10-17, on the bench-b): CAT is the first of its two USB serial ports
    # (`usbmodem1201` answered at 115200; `1203` did not). 10 W at RFPOWER 1.0 on external 13.8 V,
    # 5 W on its battery -- like the FTX-1F, CAT cannot tell which, so IC705_SCALE_W=5 on battery.
    "ic705":  {"cat": ["rigctl", "-m", "3085", "-r", os.environ.get("IC705_PORT", "/dev/cu.usbmodem1201"),
                       "-s", os.environ.get("IC705_BAUD", "115200")],
               "codec": os.environ.get("IC705_CODEC", "USB Audio CODEC"), "nin": None,
               "scale_w": float(os.environ.get("IC705_SCALE_W", "10.0")), "cap_w": 10.0},
}


# TWO-MACHINE BENCH (2026-09-30). A rig plugged into ANOTHER Mac is named by
# REMOTE_<RIG>=host:repo (e.g. REMOTE_FTX1F=bench-a.local:Dev/fractor-bench; a relative repo
# is under the remote home). Its CAT and codec lookup then run over ssh on that machine -- the
# same rigctl command and the same name + input-count match, so every fail-closed check here
# (power cap, read-back dial, band plan, antenna interlock, un-key verification) still guards
# the remote transmitter. Keyed LOCAL audio (`keyed_capture`) refuses a remote rig: its codec is
# not on this machine. ssh runs non-interactively with BatchMode, and PATH is set explicitly
# because a non-login shell on macOS does not see Homebrew's rigctl.
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
REMOTE_PATH = "export PATH=/opt/homebrew/bin:/usr/local/bin:$PATH; "


def remote_of(name: str):
    """(host, repo) for a rig on another machine, or None when it is on this one."""
    v = os.environ.get(f"REMOTE_{name.upper()}")
    if not v:
        return None
    host, sep, repo = v.partition(":")
    if not host or not sep or not repo:
        raise SystemExit(f"REMOTE_{name.upper()}={v!r}: expected host:repo")
    return host, repo


def ssh_cmd(host: str, remote_shell: str) -> list[str]:
    """The local argv that runs `remote_shell` on `host` (a single string, already quoted)."""
    return SSH + [host, REMOTE_PATH + remote_shell]


_DEVICE_LIST_PY = ("import json, sounddevice as sd; print(json.dumps([[d['name'], "
                   "d['max_input_channels'], d['max_output_channels']] for d in sd.query_devices()]))")


class Rig:
    def __init__(self, name: str):
        if name not in RIGS:
            raise SystemExit(f"unknown rig {name!r}; known: {sorted(RIGS)}")
        self.name, self.cfg = name, RIGS[name]
        self.remote = remote_of(name)
        if name == "ic7300" and not self.cfg["cat"][4]:
            raise SystemExit("set IC7300_PORT to the IC-7300's CAT serial device")

    def cat_argv(self, *a) -> list[str]:
        """The rigctl argv for this rig -- wrapped in ssh when the rig is on another machine."""
        argv = self.cfg["cat"] + [str(x) for x in a]
        return ssh_cmd(self.remote[0], shlex.join(argv)) if self.remote else argv

    def rc(self, *a, t=6):
        # ssh adds a connection setup (~0.3 s on a LAN); the budget grows so a slow link reads as
        # slow rather than as a rig that refused (which every fail-closed check would act on).
        t = t + 8 if self.remote else t
        try:
            return subprocess.run(self.cat_argv(*a), capture_output=True, text=True, timeout=t)
        except Exception as e:
            return subprocess.CompletedProcess(self.cat_argv(*a), 1, "", str(e))

    def q(self, *a) -> str:
        s = self.rc(*a, t=4).stdout.strip()
        return "rej" if (not s or s.startswith("error")) else s.splitlines()[0]

    def power_w(self):
        """Transmit power in watts from Hamlib RFPOWER, or None if this rig won't report it."""
        s = self.q("l", "RFPOWER")
        if s == "rej" or self.cfg.get("scale_w") is None:
            return None
        try:
            return float(s) * float(self.cfg["scale_w"])
        except ValueError:
            return None

    def assert_power_safe(self):
        """Fail closed before keying: a capped rig must report power at or below its bench ceiling."""
        cap = self.cfg.get("cap_w")
        if cap is None:
            return
        w = self.power_w()
        if w is None:
            raise SystemExit(f"{self.name}: cannot read transmit power over CAT, and it is capped at "
                             f"{cap:.0f} W on this bench -- refusing to key")
        if w > cap:
            raise SystemExit(f"{self.name}: transmit power reads {w:.1f} W, above the {cap:.0f} W bench "
                             f"ceiling -- refusing to key; lower it on the radio")

    def dial_hz(self):
        """The dial the rig READS BACK, not one a caller intended. None if CAT won't say."""
        s = self.q("f")
        try:
            return float(s)
        except ValueError:
            return None

    def assert_dial_legal(self, obw_hz: float = OBW_HZ, emission_mode: str | None = None):
        """Fail closed before keying: the read-back dial must pass `radio.band_plan`.

        This exists because the registry's `ptt()` is a bare CAT command, and a bench harness
        calling it directly is exactly the "one-off script that bypasses the interlock" that
        keyed 14.050 and 14.300 on 2026-09-21. Every key-down in this directory goes through
        here, on the frequency the radio reports -- a guard that validates a number the caller
        passed in is validating a number, not a transmitter.
        """
        from radio.band_plan import check_transmit, declared_jurisdiction
        f = self.dial_hz()
        if f is None:
            raise SystemExit(f"{self.name}: cannot read the dial over CAT -- refusing to key")
        problems = check_transmit(f, obw_hz, emission_mode=emission_mode,
                                  jurisdiction=declared_jurisdiction())
        if problems:
            raise SystemExit(f"{self.name}: band plan refuses {f / 1e6:.4f} MHz at {obw_hz:.0f} Hz -- "
                             + "; ".join(problems))
        # The antenna interlock (owner gate 2026-09-28): this bench keys into dummy loads, so
        # FRACTOR_ANTENNA_BAND=dummy is what passes here; unset refuses like everywhere else.
        from radio.antenna import AntennaGuard
        try:
            AntennaGuard().before_key(self, f)
        except RuntimeError as e:
            raise SystemExit(f"{self.name}: {e}") from e
        return f

    def tune(self):
        """The rig's ATU tune (Hamlib vfo op TUNE) -- used only for a `multiband` antenna."""
        r = self.rc("G", "TUNE", t=30)
        if r.returncode != 0 or "error" in (r.stdout + r.stderr).lower():
            raise RuntimeError(f"tune failed: {(r.stdout + r.stderr).strip() or r.returncode}")

    def ptt(self, on: bool):
        self.rc("T", "1" if on else "0")

    def keyed(self) -> bool:
        return self.rc("t").stdout.strip() == "1"

    def unkey_verified(self) -> bool:
        if self.keyed():
            self.ptt(False)
        return not self.keyed()

    def codec(self):
        """(in_dev, n_in, out_dev, n_out) for this rig's USB codec.

        The capture and playback sides may be different CoreAudio devices: the IC-7300 enumerates
        as two "USB Audio CODEC" entries (one 2-in/0-out, one 0-in/2-out), while the TX-500 and
        FTX-1F each present one device with both directions. Matching is by name (+ input count
        where the registry pins it, which is what separates the TX-500 from the FTX-1F).
        """
        devs = list(enumerate(self.devices()))
        named = [(i, d) for i, d in devs if self.cfg["codec"] in d["name"]]
        ins = [(i, d) for i, d in named if d["max_input_channels"] > 0
               and (self.cfg["nin"] is None or d["max_input_channels"] == self.cfg["nin"])]
        outs = [(i, d) for i, d in named if d["max_output_channels"] > 0
                and (self.cfg["nin"] is None or d["max_input_channels"] in (0, self.cfg["nin"]))]
        if len(ins) != 1 or len(outs) != 1:
            want = "" if self.cfg["nin"] is None else f" with {self.cfg['nin']} inputs"
            raise SystemExit(
                f"{self.name}: need one capture and one playback device matching {self.cfg['codec']!r}{want}; "
                f"found capture {[(i, d['name']) for i, d in ins]} playback {[(i, d['name']) for i, d in outs]}")
        (i_in, d_in), (i_out, d_out) = ins[0], outs[0]
        return i_in, d_in["max_input_channels"], i_out, d_out["max_output_channels"]

    def devices(self) -> list[dict]:
        """The CoreAudio device table of the machine this rig is plugged into, as
        ``{name, max_input_channels, max_output_channels}`` dicts in index order."""
        if not self.remote:
            import sounddevice as sd
            return [dict(d) for d in sd.query_devices()]
        host, repo = self.remote
        r = subprocess.run(ssh_cmd(host, f"cd {shlex.quote(repo)} && .venv/bin/python -c "
                                         + shlex.quote(_DEVICE_LIST_PY)),
                           capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            raise SystemExit(f"{self.name}: cannot list audio devices on {host}: "
                             f"{(r.stderr or r.stdout).strip()[-300:]}")
        return [{"name": n, "max_input_channels": i, "max_output_channels": o}
                for n, i, o in json.loads(r.stdout.strip().splitlines()[-1])]

    def resolve_name(self, kind: str) -> int:
        """The index `sounddevice` would resolve this rig's codec NAME to, as a station does
        (`sd.query_devices(name, kind=...)`: a substring match that must be unique among devices
        with channels in that direction). Raises ValueError when it is missing or ambiguous."""
        key = "max_input_channels" if kind == "input" else "max_output_channels"
        hits = [i for i, d in enumerate(self.devices())
                if self.cfg["codec"] in d["name"] and d[key] > 0]
        if len(hits) != 1:
            raise ValueError(f"{len(hits)} {kind} devices match {self.cfg['codec']!r}")
        return hits[0]


def keyed_capture(tx: Rig, rx: Rig, sig: np.ndarray, pad_s: float = 6.0, pre_s: float = 1.8,
                  airspy_path: str | None = None, obw_hz: float = OBW_HZ):
    """Key `tx`, play `sig` into its codec, record `rx`'s codec (channel 0) concurrently -- separate
    InputStream/OutputStream objects, never sd.play/sd.rec (they share one global stream and the
    playback kills the recording). Optionally record the AirSpy alongside. PTT is dropped in a
    `finally` and verified. Returns (rx_audio, airspy_iq_path or None)."""
    import sounddevice as sd
    for r in (tx, rx):
        if r.remote:
            raise SystemExit(f"{r.name} is on {r.remote[0]}: keyed_capture plays and records on THIS "
                             f"machine's codecs, so it cannot drive a remote rig")
    tx.assert_power_safe()
    tx.assert_dial_legal(obw_hz=obw_hz)
    _, _, tdev, tout = tx.codec(); rdev, rin, _, _ = rx.codec()
    secs = sig.size / FS + pad_s
    air = None
    if airspy_path:
        air = subprocess.Popen(["airspyhf_rx", "-r", airspy_path, "-f", "28.580", "-a", "768000", "-g", "off",
                                "-n", str(int(768000 * secs))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    buf = []
    ins = sd.InputStream(device=rdev, channels=rin, samplerate=FS, dtype="float32",
                         callback=lambda i, n, t, s: buf.append(i[:, 0].copy()))
    out = np.ascontiguousarray(np.repeat(sig.astype(np.float32).reshape(-1, 1), tout, axis=1))

    def play():
        time.sleep(pre_s); tx.ptt(True); time.sleep(0.25)
        try:
            o = sd.OutputStream(device=tdev, channels=tout, samplerate=FS, dtype="float32")
            o.start(); o.write(out); o.stop(); o.close()
        finally:
            time.sleep(0.15); tx.ptt(False)
    ins.start(); th = threading.Thread(target=play); th.start()
    time.sleep(secs); th.join(); ins.stop(); ins.close()
    if air is not None:
        try: air.wait(timeout=8)
        except Exception: air.kill()
    if not tx.unkey_verified():
        raise SystemExit(f"DANGER: {tx.name} still keyed after capture")
    return np.concatenate(buf).astype(float), airspy_path


REMOTE_TMUX = os.environ.get("REMOTE_TMUX", "fractor")


def keyed_play(tx: Rig, sig: np.ndarray, obw_hz: float = OBW_HZ, read_during: tuple | None = None,
               read_at_s: float = 0.5):
    """Key a LOCAL ``tx`` and play ``sig`` (48 kHz mono) on its codec; nothing is captured here.

    For a harness whose receiver is elsewhere (an SDR, another machine). The safety sequence is
    ``keyed_capture``'s: the power cap and the READ-BACK dial through the band plan and the antenna
    interlock before anything keys, the rig must read unkeyed, PTT is dropped in a ``finally`` and
    verified, and a rig still keyed is a SystemExit. Returns the dial it keyed on, in Hz.

    ``read_during`` (a CAT query, e.g. ``("l", "ALC")``) is sent once, ``read_at_s`` into the
    playback, from a thread: the port is idle between the key and the release, so it cannot collide
    with a PTT command. It needs the playback to outlast the query (2 s on the FTX-1F). With it the
    return value is ``(dial_hz, reading)``.
    """
    import threading
    got: list = []
    if read_during is not None:
        def _read():
            time.sleep(read_at_s)
            got.append(tx.q(*read_during))
        reader = threading.Thread(target=_read, daemon=True)
    import sounddevice as sd
    if tx.remote:
        raise SystemExit("keyed_play keys a LOCAL transmitter")
    tx.assert_power_safe()
    f = tx.assert_dial_legal(obw_hz=obw_hz)
    if tx.keyed():
        raise SystemExit(f"DANGER: {tx.name} already keyed -- refusing")
    _, _, dev, nout = tx.codec()
    out = np.ascontiguousarray(np.repeat(np.asarray(sig, np.float32).reshape(-1, 1), nout, axis=1))
    try:
        tx.ptt(True); time.sleep(0.25)
        o = sd.OutputStream(device=dev, channels=nout, samplerate=FS, dtype="float32")
        o.start()
        if read_during is not None:
            reader.start()
        o.write(out); o.stop(); o.close()
        if read_during is not None:
            reader.join(timeout=10)          # never release PTT over a CAT query still in flight
    finally:
        time.sleep(0.15); tx.ptt(False)
    if not tx.unkey_verified():
        raise SystemExit(f"DANGER: {tx.name} still keyed after playback")
    return f if read_during is None else (f, got[0] if got else None)


def _remote_sh(rig: Rig, cmd: str, t: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(ssh_cmd(rig.remote[0], cmd), capture_output=True, text=True, timeout=t)


def remote_record_cmd(rx: Rig, seconds: float, stem: str) -> str:
    """The shell line that records ``rx``'s codec on its own machine (``remote_record.py``)."""
    _, repo = rx.remote
    argv = [".venv/bin/python", "scripts/bench/two_station_bench/remote_record.py",
            "--codec", rx.cfg["codec"], "--seconds", f"{seconds:.2f}", "--out", stem]
    if rx.cfg.get("nin") is not None:
        argv += ["--nin", str(rx.cfg["nin"])]
    return f"cd {shlex.quote(repo)} && {shlex.join(argv)}"


def keyed_remote_capture(tx: Rig, rx: Rig, sig: np.ndarray, stem: str, pad_s: float = 4.0,
                         pre_s: float = 1.8, obw_hz: float = OBW_HZ,
                         start_timeout_s: float = 25.0) -> np.ndarray:
    """``keyed_capture`` for a receiving rig on ANOTHER machine: key ``tx`` here, record ``rx`` there.

    The safety sequence is ``keyed_capture``'s, step for step: the transmitter's power cap and its
    READ-BACK dial through the band plan and the antenna interlock before anything keys; both rigs
    must read unkeyed; PTT is dropped in a ``finally`` and verified, and a rig still keyed is a
    SystemExit. What differs is only the receive half: ``remote_record.py`` runs inside the remote
    tmux session (a plain-ssh process records silence on macOS), keying waits for its ``.started``
    marker so the capture cannot begin after the burst, and the capture comes back by rsync to the
    same absolute ``stem`` path (both machines are the same user). Returns the capture, channel 0.
    """
    import sounddevice as sd
    if tx.remote or not rx.remote:
        raise SystemExit("keyed_remote_capture keys a LOCAL transmitter into a REMOTE receiver")
    tx.assert_power_safe()
    tx.assert_dial_legal(obw_hz=obw_hz)
    for r in (tx, rx):
        if r.keyed():
            raise SystemExit(f"DANGER: {r.name} already keyed -- refusing")
    _, _, tdev, tout = tx.codec()
    secs = sig.size / FS + pre_s + pad_s
    q = shlex.quote
    rec = remote_record_cmd(rx, secs, stem)
    r = _remote_sh(rx, f"mkdir -p {q(os.path.dirname(stem))} && rm -f {q(stem)}.npy {q(stem)}.started "
                       f"{q(stem)}.done {q(stem)}.err && tmux new-window -d -t {q(REMOTE_TMUX)} {q(rec)}")
    if r.returncode != 0:
        raise SystemExit(f"{rx.name}: could not start the remote recorder: {r.stderr.strip()}")
    t0 = time.monotonic()
    while True:
        st = _remote_sh(rx, f"test -f {q(stem)}.started && echo S; test -f {q(stem)}.err && cat {q(stem)}.err")
        if "S" in st.stdout.split():
            break
        if st.stdout.strip():
            raise SystemExit(f"{rx.name}: remote recorder failed: {st.stdout.strip()}")
        if time.monotonic() - t0 > start_timeout_s:
            raise SystemExit(f"{rx.name}: remote recorder did not start within {start_timeout_s:.0f} s")
        time.sleep(0.5)
    out = np.ascontiguousarray(np.repeat(sig.astype(np.float32).reshape(-1, 1), tout, axis=1))
    time.sleep(pre_s)
    try:
        tx.ptt(True); time.sleep(0.25)
        o = sd.OutputStream(device=tdev, channels=tout, samplerate=FS, dtype="float32")
        o.start(); o.write(out); o.stop(); o.close()
    finally:
        time.sleep(0.15); tx.ptt(False)
    if not tx.unkey_verified():
        raise SystemExit(f"DANGER: {tx.name} still keyed after capture")
    t1 = time.monotonic()
    while True:
        st = _remote_sh(rx, f"test -f {q(stem)}.done && echo D; test -f {q(stem)}.err && cat {q(stem)}.err")
        if "D" in st.stdout.split():
            break
        if st.stdout.strip():
            raise SystemExit(f"{rx.name}: remote recorder failed: {st.stdout.strip()}")
        if time.monotonic() - t1 > pad_s + 30.0:
            raise SystemExit(f"{rx.name}: remote capture did not finish")
        time.sleep(0.5)
    os.makedirs(os.path.dirname(stem), exist_ok=True)
    cp = subprocess.run(["rsync", "-a", "-e", " ".join(SSH), f"{rx.remote[0]}:{stem}.npy",
                         f"{stem}.npy"], capture_output=True, text=True, timeout=300)
    if cp.returncode != 0:
        raise SystemExit(f"{rx.name}: could not copy the capture back: {cp.stderr.strip()}")
    return np.load(f"{stem}.npy").astype(float)


def airspy_audio(path: str, tune_hz: float | None = None) -> np.ndarray:
    import importlib.util
    # Anchor on THIS file, not the cwd. The old repo-relative literal only resolved when the caller
    # happened to run from the repo root; run_direction.py runs from this directory, so it became
    # two_station_bench/docs/bench_results/... and every AirSpy control decode threw FileNotFoundError
    # -- silently costing the SDR control leg of a whole direction on 2026-09-13.
    # scripts/bench/two_station_bench/ -> scripts/ (the bench reorganisation moved this file two
    # levels below the decoder; the one-level walk looked in scripts/bench/ and threw).
    _scd = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "sdr_capture_decode.py")
    spec = importlib.util.spec_from_file_location("scd", _scd)
    scd = importlib.util.module_from_spec(spec); spec.loader.exec_module(scd)
    tune = float(os.environ.get("TUNE", "-35")) if tune_hz is None else tune_hz
    return np.asarray(scd.sdr_iq_to_audio(np.fromfile(path, np.complex64), 768000, FS, tune_hz=tune, usb=True), float)
