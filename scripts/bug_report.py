#!/usr/bin/env python3
"""Bundle what a developer needs to act on a problem report into one zip (BACKLOG O-bug).

    python scripts/bug_report.py                 # newest session log under results/
    python scripts/bug_report.py --log FILE ...  # the session logs you name
    python scripts/bug_report.py --worked        # a session that delivered, for an alpha session report

The zip holds:
* ``about.json``: the package version, the git commit, the platform, the Python version and the
  versions of numpy, scipy, sounddevice (with its PortAudio) and pyserial;
* ``station_env.json``: the station's own ``FRACTOR_*`` settings from ``.env`` and the environment
  (callsign, rig model, port, audio device, antenna band). Nothing else from the environment is read;
* ``logs/``: the session JSONL files, whose records carry their ``schema`` version
  (`docs/reference/station_v0_03.md` "The session log").

It never opens the rig, the sound card or the network. Everything it collects is shown on screen
before you send it anywhere.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import platform
import subprocess
import sys
import time
import zipfile
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))


def _version(mod: str) -> str | None:
    try:
        m = __import__(mod)
    except Exception:                                       # absent or unloadable: report, never fail
        return None
    return str(getattr(m, "__version__", "unknown"))


def about() -> dict:
    """Versions and platform; never touches hardware."""
    try:
        from importlib.metadata import version
        pkg = version("fractor")
    except Exception:
        pkg = None
    try:
        commit = subprocess.run(["git", "-C", str(_REPO), "rev-parse", "--short", "HEAD"],
                                capture_output=True, text=True, timeout=10).stdout.strip() or None
    except Exception:
        commit = None
    sd = _version("sounddevice")
    portaudio = None
    if sd is not None:
        try:
            import sounddevice
            portaudio = sounddevice.get_portaudio_version()[1]
        except Exception:
            portaudio = None
    return {"package": pkg, "commit": commit, "platform": platform.platform(),
            "machine": platform.machine(), "python": platform.python_version(),
            "numpy": _version("numpy"), "scipy": _version("scipy"), "sounddevice": sd,
            "portaudio": portaudio, "pyserial": _version("serial"),
            "created": time.strftime("%Y-%m-%dT%H:%M:%S%z")}


def station_env(root: Path | None = None, environ: dict | None = None) -> dict[str, str]:
    """The ``FRACTOR_*`` settings only: the station's configuration file (``radio.station_env.config_path``, or
    ``.env`` under ``root`` when given), then the environment."""
    from radio.station_env import DOTENV_NAME, config_path, parse_dotenv
    env = os.environ if environ is None else environ
    out: dict[str, str] = {}
    p = config_path() if root is None else Path(root) / DOTENV_NAME
    if p.is_file():
        out.update({k: v for k, v in parse_dotenv(p.read_text()).items() if k.startswith("FRACTOR_")})
    out.update({k: v for k, v in env.items() if k.startswith("FRACTOR_")})
    return out


def newest_logs(root: Path = _REPO, n: int = 1) -> list[Path]:
    """The ``n`` newest session logs the station wrote under ``results/``."""
    files = sorted(glob.glob(str(Path(root) / "results" / "field_*.jsonl")), key=os.path.getmtime)
    return [Path(f) for f in files[-n:]]


def build(out_dir: Path, logs: list[Path], root: Path = _REPO, environ: dict | None = None,
          worked: bool = False) -> Path:
    """Write the zip. ``worked``: the session delivered, and the name says so, so a tester's report of a session that
    worked is never read as a bug (the tester protocol, `docs/reference/prd_tester_protocol_2026-12-06.md` §2)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = "fractor_session_worked" if worked else "fractor_report"
    path = out_dir / f"{stem}_{time.strftime('%Y%m%d-%H%M%S')}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("about.json", json.dumps(about(), indent=1))
        z.writestr("station_env.json", json.dumps(station_env(None if Path(root) == _REPO else root, environ), indent=1))
        for f in logs:
            z.write(f, f"logs/{Path(f).name}")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", action="append", default=[], help="a session JSONL to include (repeatable)")
    ap.add_argument("--last", type=int, default=1, help="with no --log: how many newest logs to include")
    ap.add_argument("--out", default="results", help="where to write the zip")
    ap.add_argument("--worked", action="store_true",
                    help="the session delivered: name the zip as a session report, not a bug report")
    args = ap.parse_args(argv)
    logs = [Path(x) for x in args.log] or newest_logs(n=args.last)
    path = build(Path(args.out), logs, worked=args.worked)
    print(json.dumps({"about": about(), "station_env": station_env(), "logs": [str(x) for x in logs]},
                     indent=1))
    print(f"\nwrote {path}: check what is above before you send it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
