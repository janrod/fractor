"""The frozen app's one entry point (spike, build/packaging).

The bundle carries the repository's scripts as files and runs them with ``runpy``, so the
frozen executable behaves like the venv's Python for this project's scripts: the UI's
``[sys.executable, ".../station_v0_03.py", ...]`` launch works unchanged. With no argument (a
double-click) it opens the operator UI.
"""
from __future__ import annotations

import multiprocessing
import os
import runpy
import sys
from pathlib import Path

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
COMMANDS = {
    "ui": "scripts/gui/app.py",
    "station": "scripts/stations/station_v0_03.py",
    "tnc": "scripts/stations/fractor_tnc.py",
    "doctor": "scripts/gui/doctor.py",
    "version": "scripts/fractor.py",
}


def main() -> None:
    # a child multiprocessing starts (NiceGUI's resource tracker) re-runs this executable with -c/-B
    multiprocessing.freeze_support()
    argv = sys.argv[1:]
    if argv[:1] == ["-m"] and len(argv) > 1:
        # `python -m MODULE`, as the station spawns its PTT guard ([sys.executable, "-m", "radio.ptt_guard", ...]):
        # without it the packaged app's guard exited 2 at once, so a hard kill could latch PTT (A6, 2026-12-16).
        sys.argv = [argv[1], *argv[2:]]
        sys.path[:0] = [str(ROOT)]
        os.environ.setdefault("FRACTOR_FROZEN", "1")
        runpy.run_module(argv[1], run_name="__main__", alter_sys=True)
        return
    if argv and argv[0].endswith(".py"):
        script, rest = Path(argv[0]), argv[1:]
    else:
        cmd = argv[0] if argv else "ui"
        if cmd not in COMMANDS:
            print(f"fractor: unknown command {cmd!r}; one of {', '.join(COMMANDS)}", file=sys.stderr)
            raise SystemExit(2)
        script, rest = ROOT / COMMANDS[cmd], argv[1:]
        if cmd == "version":
            rest = ["version", *rest]
    if not argv and sys.platform == "darwin":
        rest = ["--native"]                      # a double-click: the console in its own window
    # Elsewhere (the Linux package) no argument opens the console in the default browser: the native window needs
    # GTK's or Qt's WebKit, which the package does not carry (a later build may; the console is the same page).
    # The bundle's own Hamlib (`rigctld`, `rigctl`) first on PATH: an app opened from Finder gets only
    # /usr/bin:/bin:/usr/sbin:/sbin, and the station the console starts inherits this PATH.
    hamlib = ROOT / "hamlib"
    if hamlib.is_dir():
        os.environ["PATH"] = os.pathsep.join([str(hamlib), os.environ.get("PATH", "")])
    sys.argv = [str(script), *rest]
    sys.path[:0] = [str(script.parent), str(ROOT)]
    os.environ.setdefault("FRACTOR_FROZEN", "1")
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
