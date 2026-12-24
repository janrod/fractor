"""Station identity and wiring from a local `.env`, kept out of the repository.

**Why this exists.** A station's callsign, its rig's serial port and its sound-card
indices are *operator* facts, not project facts. They differ per person and per
machine, they change when a USB device re-enumerates, and a callsign is
personally identifying — so they do not belong in committed source. Until now
they lived as hardcoded defaults (`--rig-port` defaulted to the author's own serial
device, removed 2026-12-08) or had to be retyped on every invocation.

**Precedence, and why this way round.** An explicit command-line flag beats the
environment, and a real environment variable beats `.env`. So `load_dotenv`
**never overwrites a variable that is already set** — the file is a default of
last resort, which is what makes it safe to load unconditionally at start-up. A
loader that clobbered the environment would silently override the operator's own
`FRACTOR_CALLSIGN=... python ...`, and on a transmitting station that is the
wrong direction to be silent in.

No dependency: this reads a handful of `KEY=VALUE` lines. `python-dotenv` would
be a new install for the Raspberry Pi target to carry for thirty lines of parsing.

Format — a deliberately small subset, because anything more invites a file that
behaves like a shell script and then does not:

    # comments and blank lines are ignored
    FRACTOR_CALLSIGN=N0CALL
    FRACTOR_RIG_PORT=/dev/ttyUSB0
    FRACTOR_GRID="FN31pr"          # surrounding quotes are stripped

There is no interpolation, no `export`, no multi-line value and no escaping.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

__all__ = ["DOTENV_NAME", "CONFIG_NAME", "config_path", "data_dir", "load_dotenv", "parse_dotenv",
           "station_default", "station_default_int"]

#: Looked for beside the repository root in a clone. Git-ignored; `.env.example` is the
#: committed template that documents the keys.
DOTENV_NAME = ".env"
#: The configuration's name in the data directory: the packaged app's home for it, and a clone's
#: when it has no `.env` (owner 2026-12-07: the configuration moves to the data directory).
CONFIG_NAME = "station.env"


def data_dir() -> Path:
    """The per-user data directory: ``FRACTOR_DATA_DIR``, else ``~/Library/Application Support/Fractor``
    on macOS, ``$XDG_DATA_HOME/fractor`` (default ``~/.local/share/fractor``) elsewhere. Not created here."""
    override = os.environ.get("FRACTOR_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Fractor"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / "fractor"


def config_path() -> Path:
    """The station's configuration file, the one file both the station and the operator UI read.

    ``FRACTOR_ENV`` names it outright; else a clone's ``.env`` beside the repository root, when one
    exists (the bench, stack-sim and every developer setup read it there); else ``station.env`` in
    :func:`data_dir` -- always in the packaged app, whose code sits inside a bundle an update replaces.
    """
    # Not FRACTOR_CONFIG: that names the station's TOML options file (`radio.station_config.default_path`), and one
    # name for two files broke whichever was not meant (2026-12-07: the UI's Options read a .env as TOML).
    override = os.environ.get("FRACTOR_ENV", "").strip()
    if override:
        return Path(override).expanduser()
    repo_env = Path(__file__).resolve().parents[1] / DOTENV_NAME
    if not getattr(sys, "frozen", False) and repo_env.is_file():
        return repo_env
    return data_dir() / CONFIG_NAME


def parse_dotenv(text: str) -> dict[str, str]:
    """`KEY=VALUE` lines -> a mapping. Malformed lines are skipped, not raised on.

    Skipped rather than fatal on purpose: this file is hand-edited at a radio,
    often in a hurry, and a stray line should not stop a station from starting
    with its remaining settings and its command-line flags.
    """
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key:
            continue
        # A trailing comment is only a comment when it follows whitespace, so a
        # value that legitimately contains '#' survives.
        value = value.strip()
        if not (value[:1] in ("'", '"')):
            for i, ch in enumerate(value):
                if ch == "#" and i and value[i - 1].isspace():
                    value = value[:i]
                    break
            value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        out[key] = value
    return out


def load_dotenv(path: str | os.PathLike[str] | None = None) -> dict[str, str]:
    """Load the configuration (:func:`config_path`) into `os.environ` **without overwriting anything already set**.

    Returns only the keys this call actually set, so a caller can report what
    came from the file rather than guessing. A missing file is not an error: the
    overwhelmingly common case is a developer machine with no radio attached.
    """
    p = Path(path) if path is not None else config_path()
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    applied = {}
    for key, value in parse_dotenv(text).items():
        if key not in os.environ:
            os.environ[key] = value
            applied[key] = value
    return applied


def station_default_int(key: str, fallback: int | None = None) -> int | None:
    """Integer form of :func:`station_default`, tolerant of a bad value.

    A malformed entry falls back rather than raising, for the same reason
    :func:`parse_dotenv` skips a malformed line: this file is hand-edited at a
    radio, and `FRACTOR_RIG_BAUD=nineteen thousand` should cost the operator a
    default, not a station that will not start. An empty value — which
    `.env.example` ships for every optional key — is "unset", not zero.
    """
    raw = os.environ.get(key)
    if raw is None or not raw.strip():
        return fallback
    try:
        return int(raw.strip(), 0)
    except ValueError:
        return fallback


def station_default(key: str, fallback: str | None = None) -> str | None:
    """An argparse `default=` that reads the environment after `.env` is loaded.

    Call `load_dotenv()` before building the parser; this is the accessor the
    flags use so that the precedence documented above holds at one place rather
    than at every call site.
    """
    return os.environ.get(key, fallback)
