"""`fractor doctor` — is this install able to run a station? Answered without a radio.

`prd_alpha_operator_ui_and_installer.md` §5.3. Each check prints one green/red line with
what to do about a red one; the exit code is 0 only if every *required* check passes, so the
installer can gate "installed" on it. Nothing here keys a transmitter or opens a rig's
serial port. With ``--no-hardware`` it does not touch PortAudio or enumerate serial ports
either, which is how it runs beside a live station (and in CI).

The last check is the one that matters: a **station dry run** — the whole v0.03 stack (ladder,
turn protocol, PTT logic) on a mock loopback, which must report ``WIRING OK``. That is what
"your install works" means here: the code that will fly ran end to end on this machine.
"""
from __future__ import annotations

import argparse
import importlib
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

MIN_PY = (3, 11)
#: Hamlib's NET rigctl protocol and `\set_cache` (which HamlibRig relies on for a fresh PTT
#: readback) are 4.x; 3.x is not supported.
MIN_HAMLIB_MAJOR = 4


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    required: bool = True
    fix: str = ""


def _py() -> Check:
    v = sys.version_info
    ok = (v.major, v.minor) >= MIN_PY
    return Check("Python", ok, f"{v.major}.{v.minor}.{v.micro} ({sys.executable})",
                 fix="" if ok else "install Python 3.11 or newer and re-run ./install.sh")


def _imports() -> list[Check]:
    out = []
    for mod, why in (("numpy", "DSP"), ("scipy", "DSP"), ("nicegui", "operator UI"),
                     ("serial", "PTT over serial (pyserial)"),
                     ("sounddevice", "sound card I/O")):
        try:
            m = importlib.import_module(mod)
            out.append(Check(f"import {mod}", True,
                             f"{getattr(m, '__version__', 'ok')} — {why}"))
        except OSError as e:          # sounddevice installed but PortAudio missing
            out.append(Check(f"import {mod}", False, f"{e}",
                             fix="install PortAudio: brew install portaudio / "
                                 "sudo apt install libportaudio2"))
        except Exception as e:  # noqa: BLE001
            out.append(Check(f"import {mod}", False, f"{type(e).__name__}: {e}",
                             fix="re-run ./install.sh (pip install -r requirements.txt)"))
    return out


def _hamlib() -> list[Check]:
    out = []
    for tool in ("rigctl", "rigctld"):
        path = shutil.which(tool)
        out.append(Check(tool, bool(path), path or "not on PATH",
                         fix="" if path else "install Hamlib: brew install hamlib / "
                                             "sudo apt install libhamlib-utils"))
    path = shutil.which("rigctl")
    if path:
        try:
            r = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10)
            text = (r.stdout or r.stderr).strip().splitlines()[0] if (r.stdout or r.stderr) else ""
            major = None
            for tok in text.replace("Hamlib", " ").split():
                if tok[:1].isdigit():
                    try:
                        major = int(tok.split(".")[0])
                    except ValueError:
                        pass
                    break
            ok = major is not None and major >= MIN_HAMLIB_MAJOR
            out.append(Check("Hamlib version", ok, text or "unknown",
                             fix="" if ok else f"Hamlib {MIN_HAMLIB_MAJOR}.x or newer is needed"))
        except Exception as e:  # noqa: BLE001
            out.append(Check("Hamlib version", False, str(e)))
    return out


def _audio() -> Check:
    try:
        import sounddevice as sd  # noqa: PLC0415
        devs = sd.query_devices()
        ins = [d for d in devs if d.get("max_input_channels", 0) > 0]
        outs = [d for d in devs if d.get("max_output_channels", 0) > 0]
        ok = bool(ins and outs)
        return Check("audio devices", ok, f"{len(ins)} input / {len(outs)} output",
                     fix="" if ok else "no sound card with both directions — plug in the "
                                       "rig's USB audio or interface", required=False)
    except Exception as e:  # noqa: BLE001
        return Check("audio devices", False, str(e), required=False)


def _serial() -> Check:
    try:
        from serial.tools import list_ports  # noqa: PLC0415
        ports = [p.device for p in list_ports.comports()]
        return Check("serial ports", bool(ports), ", ".join(ports[:6]) or "none found",
                     required=False,
                     fix="" if ports else "plug in the rig's USB/CAT cable" +
                         ("; on Linux also check you are in the 'dialout' group"
                          if sys.platform.startswith("linux") else ""))
    except Exception as e:  # noqa: BLE001
        return Check("serial ports", False, str(e), required=False)


def _dialout() -> Check | None:
    if not sys.platform.startswith("linux") or os.geteuid() == 0:
        return None                     # root opens any port; nothing to add it to
    try:
        import getpass  # noqa: PLC0415
        import grp  # noqa: PLC0415
        members = grp.getgrnam("dialout").gr_mem
        user = os.environ.get("USER", "") or getpass.getuser()
        ok = user in members or "dialout" in [grp.getgrgid(g).gr_name for g in os.getgroups()]
        return Check("dialout group", ok, user, required=False,
                     fix="" if ok else f"sudo usermod -aG dialout {user}  (then log out and in)")
    except KeyError:
        return None


def _config() -> list[Check]:
    from config_store import dotenv_path, load  # noqa: PLC0415
    from radio.station_id import NoCallsignError, normalise_callsign  # noqa: PLC0415
    cfg = load()
    conf = dotenv_path()
    out = [Check("configuration", conf.exists(), str(conf), required=False,
                 fix="" if conf.exists() else "run `fractor ui` and complete Station setup")]
    try:
        out.append(Check("callsign", True, normalise_callsign(cfg.callsign), required=False))
    except NoCallsignError as e:
        out.append(Check("callsign", False, str(e), required=False,
                         fix="set it in `fractor ui` → Station → Identity"))
    out.append(Check("antenna declared", bool(cfg.antenna.strip()),
                     cfg.antenna or "not set — the station will refuse to key",
                     required=False, fix="" if cfg.antenna.strip()
                     else "set it in `fractor ui` → Station → Antenna"))
    return out


def _dry_run(timeout: float) -> Check:
    """The station on a mock loopback. Pinned BLAS threads, so it never fights a real one."""
    env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
           "MKL_NUM_THREADS": "1", "PYTHONUNBUFFERED": "1"}
    argv = [sys.executable, str(STATION), "--dry-run", "--dry-run-snr", "25",
            "--vox", "--session-id", "5", "--callsign", "DR1RUN", "--no-log",
            "--message", "fractor doctor"]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                           cwd=str(REPO), env=env)
    except subprocess.TimeoutExpired:
        return Check("station dry run", False, f"did not finish in {timeout:.0f} s",
                     fix="re-run on an idle machine; if it persists, file a bug report")
    ok = r.returncode == 0 and "WIRING OK" in r.stdout
    tail = (r.stdout.strip().splitlines() or [""])[-1] if ok else \
        ((r.stderr or r.stdout).strip()[-300:])
    return Check("station dry run", ok, tail,
                 fix="" if ok else "the station could not run on a mock loopback — see above")


def run(hardware: bool = True, dry_run: bool = True, timeout: float = 300.0) -> list[Check]:
    from version import line  # noqa: PLC0415
    checks = [Check("version", True, line(), required=False), _py()]
    checks += _imports()
    checks += _hamlib()
    if hardware:
        checks.append(_audio())
        checks.append(_serial())
    d = _dialout()
    if d:
        checks.append(d)
    checks += _config()
    if dry_run:
        checks.append(_dry_run(timeout))
    return checks


def report(checks: list[Check], color: bool = True) -> str:
    g, r, a, z = ("\033[32m", "\033[31m", "\033[33m", "\033[0m") if color else ("", "", "", "")
    lines = []
    for c in checks:
        mark = f"{g}PASS{z}" if c.ok else (f"{r}FAIL{z}" if c.required else f"{a}WARN{z}")
        lines.append(f"  {mark}  {c.name:<18} {c.detail}")
        if not c.ok and c.fix:
            lines.append(f"        → {c.fix}")
    bad = [c for c in checks if c.required and not c.ok]
    lines.append("")
    lines.append(f"{g}doctor: install OK{z}" if not bad
                 else f"{r}doctor: {len(bad)} required check(s) failed{z}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="fractor doctor", description=__doc__.split("\n\n")[0])
    ap.add_argument("--no-hardware", action="store_true",
                    help="skip PortAudio and serial enumeration (CI, or beside a live station)")
    ap.add_argument("--no-dry-run", action="store_true",
                    help="skip the station dry run (fast, but proves much less)")
    ap.add_argument("--timeout", type=float, default=300.0)
    a = ap.parse_args(argv)
    checks = run(hardware=not a.no_hardware, dry_run=not a.no_dry_run, timeout=a.timeout)
    print(report(checks, color=sys.stdout.isatty()))
    return 0 if all(c.ok for c in checks if c.required) else 1


if __name__ == "__main__":
    raise SystemExit(main())
