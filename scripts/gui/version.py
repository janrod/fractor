"""One version, read from one place: ``pyproject.toml``'s ``[project] version``.

`fractor version`, the UI footer and bug reports all read it here, so the alpha cannot
report two different versions of itself. The git commit is added when the install is a
checkout (it always is for the alpha: `prd_alpha_operator_ui_and_installer.md` §5.1).
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"


def package_version() -> str:
    try:
        import tomllib  # noqa: PLC0415 - 3.11+
        data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
        return str(data["project"]["version"])
    except Exception:  # noqa: BLE001
        return "unknown"


def git_commit() -> str:
    """The commit this install runs: a packaged app's, written into it at build time (``BUILD_COMMIT``), else the
    checkout's from git."""
    baked = REPO / "BUILD_COMMIT"
    if baked.is_file():
        return baked.read_text(encoding="utf-8").strip() or "unknown"
    try:
        r = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=5)
        commit = r.stdout.strip()
        d = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain",
                            "--untracked-files=no"], capture_output=True, text=True, timeout=5)
        return commit + ("+dirty" if d.stdout.strip() else "") if commit else "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def station_version() -> str:
    """The station's own STATION_VERSION, read from its source (no import: it drags the PHY)."""
    try:
        m = re.search(r'^STATION_VERSION\s*=\s*["\']([^"\']+)["\']',
                      STATION.read_text(encoding="utf-8"), re.M)
        return m.group(1) if m else "unknown"
    except OSError:
        return "unknown"


def frame_version() -> str:
    try:
        src = (REPO / "arq" / "frame.py").read_text(encoding="utf-8")
        m = re.search(r"^_?(?:FRAME_)?VERSION\s*=\s*(\d+)", src, re.M)
        return m.group(1) if m else "unknown"
    except OSError:
        return "unknown"


def log_schema_version() -> str:
    """The session log's `LOG_SCHEMA_VERSION` (docs/reference/station_v0_03.md "The session log")."""
    try:
        m = re.search(r"^LOG_SCHEMA_VERSION\s*=\s*(\d+)", STATION.read_text(encoding="utf-8"), re.M)
        return m.group(1) if m else "unknown"
    except OSError:
        return "unknown"


def summary() -> dict:
    return {"fractor": package_version(), "commit": git_commit(),
            "station": station_version(), "frame": frame_version(), "log": log_schema_version()}


def line() -> str:
    s = summary()
    return (f"Fractor {s['fractor']} · commit {s['commit']} · station {s['station']} · "
            f"frame v{s['frame']} · log schema {s['log']}")
