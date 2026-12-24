"""The operator UI's configuration home is the station's own `.env` — one file, two readers.

Why not a GUI settings file: the station already reads `.env` (`radio/station_env.py`,
precedence flag > environment > file), so a setting the UI saves there is the station's
default from a terminal too, and a setting an operator types into `.env` by hand shows up in
the UI. Two config homes would be two places to disagree about the callsign or the antenna,
and those two are interlocks (`prd_alpha_operator_ui_and_installer.md` §4.1).

The writer edits the file **in place**: it replaces the value on an existing `KEY=` line,
appends a new key at the end, and leaves every comment, blank line and unknown key alone. The
file is hand-edited at a radio and carries the operator's notes; a writer that re-rendered it
from a dict would delete them. Reading goes through `radio.station_env.parse_dotenv` so the UI
can never parse a line differently from the station.

Keys the station reads (`.env.example`): FRACTOR_CALLSIGN, FRACTOR_ANTENNA_BAND, FRACTOR_JURISDICTION,
FRACTOR_LICENCE_CLASS, FRACTOR_GRID, FRACTOR_RIG_MODEL, FRACTOR_RIG_PORT, FRACTOR_RIG_BAUD, FRACTOR_PTT_PORT,
FRACTOR_AUDIO_DEVICE, FRACTOR_INBOX.
Keys only the UI reads (the station ignores unknown keys, and the UI turns them into flags):
FRACTOR_PTT_METHOD, FRACTOR_CIVADDR, FRACTOR_SET_MODE, FRACTOR_TX_PEAK.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, fields
from pathlib import Path

from radio.station_env import config_path, parse_dotenv

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / ".env.example"


def dotenv_path() -> Path:
    """The configuration file the station reads (`radio.station_env.config_path`): a clone's `.env`, or
    `station.env` in the data directory. Resolved per call, so a test's or an operator's override holds."""
    return config_path()

#: Station-facing config, field name -> .env key. Order is the order new keys are appended.
KEYS: dict[str, str] = {
    "callsign": "FRACTOR_CALLSIGN",
    "grid": "FRACTOR_GRID",
    "antenna": "FRACTOR_ANTENNA_BAND",
    "jurisdiction": "FRACTOR_JURISDICTION",
    "licence_class": "FRACTOR_LICENCE_CLASS",
    "rig_model": "FRACTOR_RIG_MODEL",
    "rig_port": "FRACTOR_RIG_PORT",
    "rig_baud": "FRACTOR_RIG_BAUD",
    "ptt_port": "FRACTOR_PTT_PORT",
    "audio_device": "FRACTOR_AUDIO_DEVICE",
    "inbox": "FRACTOR_INBOX",
    "ptt_method": "FRACTOR_PTT_METHOD",
    "civaddr": "FRACTOR_CIVADDR",
    "set_mode": "FRACTOR_SET_MODE",
    "tx_peak": "FRACTOR_TX_PEAK",
}

_KEY_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")
# A value that would change meaning if written bare: whitespace, '#', or quotes.
_NEEDS_QUOTES = re.compile(r"[\s#'\"]")


@dataclass
class StationConfig:
    """Everything the operator UI needs to build a station command line. All strings: an
    empty string is "unset", exactly as `.env.example` ships every optional key."""

    callsign: str = ""
    grid: str = ""
    antenna: str = ""
    jurisdiction: str = ""        # JA | US | CA | AU | DE; "" = only where all five allow
    licence_class: str = ""       # required outside JA (radio/jurisdictions.py)
    rig_model: str = ""
    rig_port: str = ""
    rig_baud: str = ""
    ptt_port: str = ""
    audio_device: str = ""        # "" = the station's signal-based auto-resolve
    inbox: str = ""               # "" = the UI's data dir inbox (datadir.path("inbox"))
    ptt_method: str = "rig"       # rig | rts | dtr | cm108 | serial-rts | serial-dtr | vox
    civaddr: str = ""
    set_mode: str = ""            # e.g. PKTUSB; the station sets it at bring-up
    tx_peak: str = ""             # --tx-peak; "" = the modem's natural peak

    def __setattr__(self, name, value) -> None:
        # Every field is a string, always. UI widgets bound to these fields write None (a
        # select whose options are empty) or numbers (ui.number); coercing here keeps every
        # consumer — argv, the .env writer, signatures — free of None checks.
        super().__setattr__(name, "" if value is None else str(value).strip()
                            if not isinstance(value, str) else value)

    @property
    def needs_wizard(self) -> bool:
        """The station refuses to key without a callsign or an antenna declaration, so the
        UI does not let an operator reach the Contact view without both."""
        return not (self.callsign.strip() and self.antenna.strip())


def _fmt(value: str) -> str:
    value = value.replace("\n", " ").strip()
    if value and _NEEDS_QUOTES.search(value):
        if '"' in value:
            value = value.replace('"', "'")
        return f'"{value}"'
    return value


def read_text(path: Path | None = None) -> str:
    path = dotenv_path() if path is None else path
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def load(path: Path | None = None) -> StationConfig:
    """`.env` -> config. A missing file is an empty config, as it is for the station."""
    values = parse_dotenv(read_text(path))
    cfg = StationConfig()
    for f in fields(cfg):
        key = KEYS[f.name]
        if key in values:
            setattr(cfg, f.name, values[key])
    if not cfg.ptt_method:
        cfg.ptt_method = "rig"
    return cfg


def update_text(text: str, updates: dict[str, str]) -> str:
    """Return `text` with each KEY set to its value — in place, comments preserved.

    Every line naming a key is rewritten (a duplicated key must not leave a stale line that
    `parse_dotenv`, which keeps the LAST occurrence, would still read). Keys not present are
    appended in the order given.
    """
    lines = text.splitlines()
    seen: set[str] = set()
    for i, line in enumerate(lines):
        m = _KEY_LINE.match(line)
        if m and m.group(1) in updates:
            key = m.group(1)
            lines[i] = f"{key}={_fmt(updates[key])}"
            seen.add(key)
    missing = [k for k in updates if k not in seen]
    if missing:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append("# --- written by the Fractor operator UI ---")
        lines.extend(f"{k}={_fmt(updates[k])}" for k in missing)
    return "\n".join(lines) + "\n"


def save(cfg: StationConfig, path: Path | None = None, example: Path = EXAMPLE) -> None:
    """Write every field of `cfg` into `.env`, creating it from `.env.example` if absent.

    Atomic (temp file + rename), so a crash mid-write cannot leave a half file that the
    station would then read as "no callsign" — or worse, as a truncated one.
    """
    path = dotenv_path() if path is None else path
    base = read_text(path) if path.exists() else read_text(example)
    updates = {KEYS[f.name]: str(getattr(cfg, f.name) or "") for f in fields(cfg)}
    out = update_text(base, updates)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(out)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def station_env(cfg: StationConfig) -> dict[str, str]:
    """The environment a station subprocess is started with: the saved config wins over
    whatever the UI process inherited, because the operator just confirmed it on screen.
    Only non-empty values — an empty FRACTOR_ANTENNA_BAND must stay *unset* to the station."""
    return {KEYS[f.name]: str(getattr(cfg, f.name)).strip()
            for f in fields(cfg) if str(getattr(cfg, f.name)).strip()}
