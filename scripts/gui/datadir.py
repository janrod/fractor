"""Where the operator UI keeps an operator's data — not in the repository.

`results/` is this project's research corpus (session logs that back published claims). An
operator's inbox, sent messages, contact logs and bug reports are theirs, so they live in a
per-user directory (`prd_alpha_operator_ui_and_installer.md` §5.3):

* macOS: ``~/Library/Application Support/Fractor``
* Linux: ``$XDG_DATA_HOME/fractor`` (default ``~/.local/share/fractor``)

``FRACTOR_DATA_DIR`` overrides both, which is what the tests use.

``ui_state.json`` holds the UI's own memory that is not station configuration: when the PTT
test last passed, when the two-way link check last passed. Those are facts about *this* rig
setup that the readiness panel shows with their age; they do not belong in `.env`.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

SUBDIRS = ("inbox", "sent", "sessions", "reports")


def root() -> Path:
    """The data directory; one home for the rule, `radio.station_env.data_dir` (the station's configuration lives
    there too in the packaged app)."""
    from radio.station_env import data_dir  # noqa: PLC0415
    return data_dir()


def ensure() -> Path:
    r = root()
    for sub in SUBDIRS:
        (r / sub).mkdir(parents=True, exist_ok=True)
    return r


def path(sub: str) -> Path:
    if sub not in SUBDIRS:
        raise ValueError(f"unknown data subdirectory {sub!r}")
    p = ensure() / sub
    return p


def _state_file() -> Path:
    return ensure() / "ui_state.json"


def load_state() -> dict:
    try:
        return json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(**updates) -> dict:
    state = load_state()
    state.update(updates)
    f = _state_file()
    fd, tmp = tempfile.mkstemp(dir=str(f.parent), prefix=".ui_state.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1, sort_keys=True)
    os.replace(tmp, f)
    return state
