"""Hardware discovery for the station GUI: scan, rank, suggest.

The GUI's "Scan" sweeps three planes — audio devices, serial ports, Hamlib —
and returns a report with a *suggested* configuration, so the operator confirms
instead of picking blind. Ranking is heuristic (name/manufacturer patterns from
the bench notes: Digirig's CM108 enumerates as "Digirig"/"USB Audio CODEC",
its serial side as a CP210x; built-in Mac mics and Bluetooth ports are never
the radio). The heuristics are pure functions over plain data so they are
testable without hardware; the probe functions at the bottom touch devices.

This module is an instrument (ungated per CLAUDE.md design discipline): it
suggests, the operator confirms, and the station script does the flying.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #


@dataclass
class AudioPort:
    """One PortAudio device as the GUI sees it."""

    index: int
    name: str
    inputs: int
    outputs: int
    default_input: bool = False
    default_output: bool = False
    score: int = 0


@dataclass
class SerialPort:
    """One serial port candidate for CAT/PTT."""

    device: str
    description: str = ""
    manufacturer: str = ""
    score: int = 0


@dataclass
class RigModel:
    """One row of ``rigctl -l``."""

    number: int
    mfg: str
    model: str


@dataclass
class DiscoveryReport:
    """Everything one Scan found, plus the suggested picks."""

    audio: list[AudioPort] = field(default_factory=list)
    serial: list[SerialPort] = field(default_factory=list)
    rig_models: list[RigModel] = field(default_factory=list)
    rigctl_version: str | None = None
    suggested_audio_in: int | None = None
    suggested_audio_out: int | None = None
    suggested_serial: str | None = None
    notes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Ranking heuristics (pure — no hardware)
# --------------------------------------------------------------------------- #

_AUDIO_GOOD = [
    ("digirig", 100),        # the bench cable, by name
    ("usb audio codec", 80),  # CM108-class codec (Digirig, IC-7300's built-in)
    ("cm108", 80),
    ("usb audio", 60),
    ("irig", 50),
    ("usb pnp", 40),
]
_AUDIO_BAD = [
    ("macbook", -60), ("built-in", -60), ("microphone", -40), ("speakers", -40),
    ("iphone", -60), ("airpods", -60), ("bluetooth", -60),
    ("blackhole", -10), ("loopback", -10), ("aggregate", -10),  # virtual: possible but unusual
]

_SERIAL_GOOD = [
    ("cp210", 80), ("silicon labs", 80),  # Digirig's serial side is a CP2102
    ("usbserial", 60), ("ftdi", 50), ("usbmodem", 40), ("slab", 60),
]
_SERIAL_BAD = [("bluetooth", -100), ("debug-console", -100), ("wlan", -100)]


def _score(text: str, table: list[tuple[str, int]]) -> int:
    t = text.lower()
    return sum(pts for pat, pts in table if pat in t)


def score_audio(dev: AudioPort) -> int:
    return _score(dev.name, _AUDIO_GOOD) + _score(dev.name, _AUDIO_BAD)


def score_serial(port: SerialPort) -> int:
    text = " ".join((port.device, port.description, port.manufacturer))
    return _score(text, _SERIAL_GOOD) + _score(text, _SERIAL_BAD)


def suggest_audio(devices: list[AudioPort]) -> tuple[int | None, int | None, list[str]]:
    """Pick (input_index, output_index) by score, pairing split codecs.

    Mirrors ``station_v0_03.pick_audio``'s split-codec rule: the IC-7300 can
    enumerate its codec as separate in-only/out-only devices, so if the best
    input has no output channel, pair the *adjacent* output-capable device of
    the same family rather than falling back to built-in speakers.
    """
    notes: list[str] = []
    candidates = [d for d in devices if d.inputs >= 1]
    if not candidates:
        return None, None, ["no input-capable audio device found"]
    best = max(candidates, key=lambda d: (d.score, -d.index))
    if best.score <= 0:
        notes.append(
            "no radio-looking audio device — best guess is the system default; "
            "is the Digirig/USB codec plugged in?")
    in_idx = best.index
    out_idx = in_idx
    if best.outputs == 0:
        by_index = {d.index: d for d in devices}
        for j in (in_idx - 1, in_idx + 1):
            adj = by_index.get(j)
            if adj and adj.outputs > 0 and _same_family(best.name, adj.name):
                out_idx = j
                notes.append(f"split codec: input dev {in_idx}, output dev {j}")
                break
        else:
            out_idx = None
            notes.append("input-only codec and no adjacent output — pick output manually")
    return in_idx, out_idx, notes


def _same_family(a: str, b: str) -> bool:
    """Same-family test for split-codec pairing (both 'USB Audio …', etc.)."""
    key_a = re.sub(r"\d+", "", a.lower()).strip()
    key_b = re.sub(r"\d+", "", b.lower()).strip()
    return key_a[:12] == key_b[:12]


def suggest_serial(ports: list[SerialPort]) -> str | None:
    """Best CAT/PTT port, or None when nothing outranks the junk tier."""
    live = [p for p in ports if p.score > 0]
    return max(live, key=lambda p: p.score).device if live else None


@dataclass
class RigCaps:
    """The subset of ``rigctl --dump-caps`` the GUI acts on: which controls the
    selected model actually supports, plus the Icom CI-V default if any."""

    can_set_freq: bool = False
    can_set_mode: bool = False
    can_set_ptt: bool = False
    civ_default: int | None = None
    modes: list[str] = field(default_factory=list)
    serial_max: int | None = None      # top of "Serial speed: 4800..115200 baud"
    serial_min: int | None = None


def parse_caps(text: str) -> RigCaps:
    """Parse ``rigctl -m <model> --dump-caps`` into a RigCaps."""
    def flag(label: str) -> bool:
        m = re.search(rf"Can set {re.escape(label)}:\s*(\w)", text)
        return bool(m and m.group(1).upper() == "Y")

    caps = RigCaps(can_set_freq=flag("Frequency"), can_set_mode=flag("Mode"),
                   can_set_ptt=flag("PTT"))
    civ = re.search(r"CI-V.*?(0x[0-9A-Fa-f]+|\b\d{1,3}\b)", text)
    if civ:
        try:
            caps.civ_default = int(civ.group(1), 0)
        except ValueError:
            pass
    speed = re.search(r"Serial speed:\s*(\d+)\.\.(\d+)", text)
    if speed:
        caps.serial_min, caps.serial_max = int(speed.group(1)), int(speed.group(2))
    mode_line = re.search(r"^Mode list:\s*(.+)$", text, re.MULTILINE)
    if mode_line:
        caps.modes = [m for m in mode_line.group(1).split() if m.isupper()]
    return caps


def dump_caps(model: str) -> RigCaps | None:
    """Ask Hamlib what ``model`` can do. None if rigctl is missing or errors."""
    if not RIGCTL:
        return None
    try:
        r = subprocess.run([RIGCTL, "-m", str(model), "--dump-caps"],
                           capture_output=True, text=True, timeout=8)
    except Exception:
        return None
    return parse_caps(r.stdout) if r.returncode == 0 or r.stdout else None


def parse_rigctl_list(text: str) -> list[RigModel]:
    """Parse ``rigctl -l`` output (columns split by 2+ spaces; header skipped)."""
    models: list[RigModel] = []
    for line in text.splitlines():
        cols = re.split(r"\s{2,}", line.strip())
        if len(cols) >= 3 and cols[0].isdigit():
            models.append(RigModel(number=int(cols[0]), mfg=cols[1], model=cols[2]))
    return models


# --------------------------------------------------------------------------- #
# Probes (touch hardware / spawn rigctl)
# --------------------------------------------------------------------------- #

RIGCTL = shutil.which("rigctl")


def scan_audio() -> list[AudioPort]:
    import sounddevice as sd  # noqa: PLC0415 — lazy, hardware-only

    try:
        din, dout = sd.default.device
    except Exception:
        din, dout = -1, -1
    out = []
    for i, d in enumerate(sd.query_devices()):
        p = AudioPort(index=i, name=d["name"],
                      inputs=int(d.get("max_input_channels", 0)),
                      outputs=int(d.get("max_output_channels", 0)),
                      default_input=(i == din), default_output=(i == dout))
        p.score = score_audio(p)
        out.append(p)
    return out


def scan_serial() -> list[SerialPort]:
    from serial.tools import list_ports  # noqa: PLC0415

    out = []
    for p in list_ports.comports():
        sp = SerialPort(device=p.device, description=p.description or "",
                        manufacturer=p.manufacturer or "")
        sp.score = score_serial(sp)
        out.append(sp)
    return sorted(out, key=lambda s: -s.score)


def scan_rigctl() -> tuple[str | None, list[RigModel]]:
    if not RIGCTL:
        return None, []
    try:
        ver = subprocess.run([RIGCTL, "--version"], capture_output=True, text=True,
                             timeout=5).stdout.strip().splitlines()[0]
        lst = subprocess.run([RIGCTL, "-l"], capture_output=True, text=True, timeout=10)
        return ver, parse_rigctl_list(lst.stdout)
    except Exception as e:  # rigctl present but sick — report, don't crash the scan
        return f"rigctl error: {e}", []


def scan_all() -> DiscoveryReport:
    """One full sweep. Fast (no recording) — signal probes are separate buttons."""
    rep = DiscoveryReport()
    try:
        rep.audio = scan_audio()
    except Exception as e:
        rep.notes.append(f"audio scan failed: {e}")
    try:
        rep.serial = scan_serial()
    except Exception as e:
        rep.notes.append(f"serial scan failed: {e}")
    rep.rigctl_version, rep.rig_models = scan_rigctl()
    if rep.rigctl_version is None:
        rep.notes.append("rigctl not found on PATH — CAT PTT unavailable (brew install hamlib)")
    rep.suggested_audio_in, rep.suggested_audio_out, notes = suggest_audio(rep.audio)
    rep.notes += notes
    rep.suggested_serial = suggest_serial(rep.serial)
    if rep.serial and rep.suggested_serial is None:
        rep.notes.append("serial ports exist but none looks like a rig cable")
    return rep


def probe_input_rms(index: int, seconds: float = 1.0, fs: int = 48000) -> float | None:
    """Record ``seconds`` on device ``index`` and return RMS (None on error).

    The signal-based pick from station v0.01: the codec that actually hears the
    radio has energy on it; a dead cable reads near zero.
    """
    import numpy as np  # noqa: PLC0415
    import sounddevice as sd  # noqa: PLC0415

    try:
        r = sd.rec(int(seconds * fs), samplerate=fs, channels=1, dtype="float32",
                   device=index)
        sd.wait()
        return float(np.sqrt(np.mean(r[:, 0] ** 2)))
    except Exception:
        return None


def _rigctl_args(model: str, port: str, baud: int | None = None,
                 ptt_type: str | None = None, ptt_port: str | None = None,
                 civaddr: int | None = None) -> list[str]:
    args = [RIGCTL or "rigctl", "-m", str(model), "-r", port]
    if baud:
        args += ["-s", str(baud)]
    if ptt_type and ptt_type.upper() != "RIG":
        args += ["-P", ptt_type.upper(), "-p", ptt_port or port]
    if civaddr is not None:
        args += ["-c", str(civaddr)]
    return args


def probe_cat(model: str, port: str, baud: int | None = None,
              civaddr: int | None = None) -> dict:
    """Ask the rig its frequency and mode over CAT. Returns {ok, freq_hz, mode, detail}."""
    try:
        r = subprocess.run(_rigctl_args(model, port, baud, civaddr=civaddr) + ["f", "m"],
                           capture_output=True, text=True, timeout=8)
    except Exception as e:
        return {"ok": False, "detail": str(e)}
    if r.returncode != 0:
        return {"ok": False, "detail": (r.stderr or r.stdout).strip()}
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    freq = int(lines[0]) if lines and lines[0].strip().isdigit() else None
    mode = lines[1].strip() if len(lines) > 1 else None
    return {"ok": True, "freq_hz": freq, "mode": mode, "detail": r.stdout.strip()}


def set_freq_cat(model: str, port: str, hz: int, baud: int | None = None,
                 civaddr: int | None = None) -> str | None:
    """Set the rig's dial over CAT (rigctl ``F``). ``None`` on success, error text on failure. Nothing keys; the
    caller clears ``hz`` through the antenna interlock and the band plan first (`readiness.set_dial`)."""
    try:
        r = subprocess.run(_rigctl_args(model, port, baud, civaddr=civaddr) + ["F", str(int(hz))],
                           capture_output=True, text=True, timeout=8)
    except Exception as e:                       # noqa: BLE001
        return str(e)
    if r.returncode != 0:
        return (r.stderr or r.stdout).strip() or "rigctl F failed"
    return None


def ptt_pulse_cat(model: str, port: str, baud: int | None = None,
                  ptt_type: str | None = None, ptt_port: str | None = None,
                  civaddr: int | None = None, seconds: float = 0.5) -> str | None:
    """Key PTT via Hamlib for ``seconds`` — CAT (ptt_type RIG) or a hardware line
    (RTS/DTR/CM108). Returns None on success, error text on failure.

    KEYS THE TRANSMITTER — callers must confirm with the operator first.
    """
    base = _rigctl_args(model, port, baud, ptt_type, ptt_port, civaddr)
    for state in ("1", "0"):
        try:
            r = subprocess.run(base + ["T", state],
                               capture_output=True, text=True, timeout=8)
        except Exception as e:
            return str(e)
        if r.returncode != 0:
            return (r.stderr or r.stdout).strip() or f"rigctl T {state} failed"
        if state == "1":
            time.sleep(seconds)
    return None


def ptt_pulse_serial(port: str, line: str = "rts", seconds: float = 0.5) -> str | None:
    """Key PTT by raising RTS/DTR for ``seconds`` (Digirig-style). None on success."""
    import serial  # noqa: PLC0415

    try:
        s = serial.Serial(port)
        try:
            setattr(s, line, True)
            time.sleep(seconds)
            setattr(s, line, False)
        finally:
            s.close()
    except Exception as e:
        return str(e)
    return None
