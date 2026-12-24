#!/usr/bin/env python
"""`fractor` — the one command an operator needs. `prd_alpha_operator_ui_and_installer.md` §5.3.

    fractor ui [--dev] [--host H] [--port P] [--no-browser]   the operator console
    fractor doctor [--no-hardware] [--no-dry-run]               is this install able to run?
    fractor station ARGS...                                     the station CLI, unchanged
    fractor tnc ARGS...                                         the TNC for Pat (fractor_tnc.py), unchanged
    fractor update                                              git pull --ff-only + deps + doctor
    fractor version                                             version, commit, station, frame, log schema

The `./fractor` shell launcher at the repo root runs this with the install's own venv.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
GUI = REPO / "scripts" / "gui"
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"
TNC = REPO / "scripts" / "stations" / "fractor_tnc.py"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(GUI))

USAGE = __doc__.split("\n\n")[1]


def _update() -> int:
    dirty = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain",
                            "--untracked-files=no"], capture_output=True, text=True)
    if dirty.stdout.strip():
        print("fractor update: this checkout has local changes; commit or stash them first.\n"
              + dirty.stdout, file=sys.stderr)
        return 1
    if subprocess.run(["git", "-C", str(REPO), "pull", "--ff-only"]).returncode != 0:
        print("fractor update: git pull --ff-only failed (diverged branch, or offline).",
              file=sys.stderr)
        return 1
    reqs = REPO / "requirements.lock"
    if not reqs.exists():
        reqs = REPO / "requirements.txt"
    if subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(reqs)]
                      ).returncode != 0:
        return 1
    import doctor  # noqa: PLC0415
    return doctor.main([])


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print("usage:\n" + USAGE)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "ui":
        # exec, not import: NiceGUI's ui.run expects to be the __main__ script.
        os.execv(sys.executable, [sys.executable, str(GUI / "app.py"), *rest])
    if cmd == "doctor":
        import doctor  # noqa: PLC0415
        return doctor.main(rest)
    if cmd == "station":
        os.execv(sys.executable, [sys.executable, str(STATION), *rest])
    if cmd == "tnc":
        os.execv(sys.executable, [sys.executable, str(TNC), *rest])
    if cmd == "update":
        return _update()
    if cmd == "version":
        import version  # noqa: PLC0415
        for k, v in version.summary().items():
            print(f"{k:<8} {v}")
        return 0
    print(f"fractor: unknown command {cmd!r}\nusage:\n{USAGE}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
