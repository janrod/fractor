"""The station's one config file: human-editable, its own documentation (owner 2026-11-25, `docs/reference/
prd_station_ops_2026-11-25.md` §2a and §6).

The owner's words: "one human-editable config file which is its own documentation, with comments; a UI for the settings
that edits the config file." This module holds the file's one schema, renders the file (every setting with its comment,
its type and its default, so the file explains itself) and loads it. `fractor.example.toml` at the repository root is the
committed, generated template; the operator's copy is `fractor.toml` (git-ignored) or the path in `FRACTOR_CONFIG`.

Two kinds of entry:

* **station identity** (`[station]`): the operator's and the machine's facts that `.env` holds today (callsign, antenna,
  jurisdiction, rig wiring, audio). Loaded into the environment where nothing is already set, so every existing reader
  (`radio.station_env.station_default`, `radio.antenna.antenna_setting`, the sounding tools) sees them unchanged.
* **protocol settings** (`[protocol]`): every field of :class:`arq.stack.StackSettings`, documented from the dataclass
  itself. They become the station's argument defaults, so a flag still wins.

Precedence, the station's existing one extended: a flag beats the environment, the environment (and `.env`) beats this
file, this file beats the built-in default. Format: TOML, read with the standard library's `tomllib`; written by
:func:`render`, never by a general TOML writer, so the comments are always the schema's.
"""
from __future__ import annotations

import inspect
import os
import sys
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

__all__ = ["Entry", "SCHEMA", "render", "load", "apply_identity", "apply_protocol", "ConfigError", "default_path",
           "EXAMPLE_NAME", "CONFIG_NAME"]

EXAMPLE_NAME = "fractor.example.toml"
CONFIG_NAME = "fractor.toml"


class ConfigError(ValueError):
    """A config file the station will not half-read: an unknown key, a wrong type, bad TOML."""


@dataclass(frozen=True)
class Entry:
    section: str            #: "station" or "protocol"
    key: str                #: the key in the file
    type: type              #: str, int, float or bool
    default: object         #: the built-in default ("" or None means unset)
    doc: str                #: the comment the file carries, one or more lines
    env: str | None = None  #: the environment variable a station-identity entry fills
    dest: str | None = None  #: the station argument a protocol entry defaults
    optional: bool = False  #: None (unset) is a legal value


_STATION: tuple[Entry, ...] = (
    Entry("station", "callsign", str, "N0CALL",
          "Your callsign. JA rules require identification, and an unattended --serve must not transmit as N0CALL.",
          env="FRACTOR_CALLSIGN"),
    Entry("station", "antenna_band", str, "",
          "The antenna connected to the rig right now. Empty: the station refuses to tune or key. One band (15m, 40m, "
          "...) keys only that band; multiband (a tuned random wire) forces an ATU tune before the first key-down on "
          "each band; dummy (a dummy load, bench) keys any band with no tune. Update it every time the antenna changes.",
          env="FRACTOR_ANTENNA_BAND"),
    Entry("station", "jurisdiction", str, "",
          "Whose band plan the keying interlock applies: JA, US, CA, AU or DE (the jurisdiction survey). Empty: the "
          "station keys only where all five plans allow data. Any other code refuses to key.", env="FRACTOR_JURISDICTION"),
    Entry("station", "licence_class", str, "",
          "Required outside JA: US extra/advanced/general/technician/novice, CA basic/basic_honours/basic_morse/advanced, "
          "AU foundation/standard/advanced, DE a/e/n.", env="FRACTOR_LICENCE_CLASS"),
    Entry("station", "grid", str, "", "Maidenhead locator; the sounding tools rank public receivers by distance from it.",
          env="FRACTOR_GRID"),
    Entry("station", "rig_model", str, "",
          "Hamlib rig model number (rigctl -l): 3073 IC-7300, 1051 FTX-1/FTX-1F (Hamlib 4.7+), 1035 FT-991, 2 NET rigctl, 1 dummy.",
          env="FRACTOR_RIG_MODEL"),
    Entry("station", "rig_port", str, "", "Serial port for CAT (it re-enumerates when the USB device is replugged).",
          env="FRACTOR_RIG_PORT"),
    Entry("station", "rig_baud", int, None, "CAT baud rate; unset keeps Hamlib's default for the model.",
          env="FRACTOR_RIG_BAUD", optional=True),
    Entry("station", "ptt_port", str, "", "Separate serial port for hardware PTT (a Y-cable); empty uses the CAT port.",
          env="FRACTOR_PTT_PORT"),
    Entry("station", "audio_device", str, "",
          "Sound-card index, or \"IN,OUT\" for a split codec that enumerates capture and playback separately "
          "(the IC-7300 does); a device name also works.", env="FRACTOR_AUDIO_DEVICE"),
    Entry("station", "inbox", str, "", "Directory where received messages and files are written; empty: none.",
          env="FRACTOR_INBOX"),
    Entry("station", "sounding_freq_hz", int, None,
          "Dial frequency for an active sounding session, in Hz (docs/reference/runbook_active_sounding.md). No "
          "default on purpose: the wrong one is an out-of-band emission.", env="FRACTOR_SOUNDING_FREQ_HZ", optional=True),
)

#: StackSettings field -> the station argument whose default it sets (`scripts/stations/station_v0_03.stack_settings`
#: maps them back; `scripts/tests/test_station_config.py` holds the two maps to each other).
_DEST = {"t2": "t2", "taps": "taps", "ceiling_upshift_db": "ceiling_upshift", "allow_cross_fs": "allow_cross_fs",
         "acq_gate_k": "acq_gate", "acq_gate_audit_n": "acq_gate_audit", "robust_establish": "robust_establish",
         "whiten": "whiten", "whiten_fallback": "whiten_fallback", "whiten_fallback_trigger": "whiten_fallback_trigger",
         "known_bits": "known_bits", "robust_dd_retry": "robust_dd_retry", "max_burst": "max_burst",
         "turnaround_s": "turnaround", "listen_guard_s": "listen_guard", "fade_hold_s": "fade_hold_s",
         "no_progress_s": "no_progress_s", "detected_ack": "detected_ack", "reply_sized_search": "reply_sized_search",
         "anchor_slot_cap": "anchor_slot_cap"}


def _field_docs(cls) -> dict[str, str]:
    """The ``#:`` comments above each field of a dataclass, read from its source: the one place each is written."""
    src = inspect.getsource(cls).splitlines()
    docs, pending = {}, []
    for line in src:
        s = line.strip()
        if s.startswith("#:"):
            pending.append(s[2:].strip())
            continue
        if ":" in s and not s.startswith(("#", "@", "class", "def", '"', "return")) and pending:
            name = s.split(":", 1)[0].strip()
            if name.isidentifier():
                docs[name] = " ".join(pending)
        if s and not s.startswith("#:"):
            pending = []
    return docs


def _protocol_entries() -> tuple[Entry, ...]:
    from arq.stack import StackSettings
    docs = _field_docs(StackSettings)
    out = []
    for f in fields(StackSettings):
        ann = f.type if isinstance(f.type, str) else getattr(f.type, "__name__", str(f.type))
        optional = "None" in ann
        base = ann.split("|")[0].strip()
        typ = {"bool": bool, "int": int, "float": float, "str": str}[base]
        out.append(Entry("protocol", f.name, typ, f.default, docs.get(f.name, ""), dest=_DEST[f.name], optional=optional))
    return tuple(out)


def _schema() -> tuple[Entry, ...]:
    return _STATION + _protocol_entries()


SCHEMA: tuple[Entry, ...] = _schema()


def _toml_value(e: Entry, v) -> str:
    if v is None:
        return ""
    if e.type is bool:
        return "true" if v else "false"
    if e.type in (int, float):
        return repr(e.type(v))
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _wrap(text: str, width: int = 116) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}" if cur else w
    return lines + ([cur] if cur else [])


def render(values: dict | None = None) -> str:
    """The commented config file for ``values`` (``{(section, key): value}``). A setting in ``values`` is written live;
    every other is written commented out with its default, so the file shows every setting and how to set it, and a
    copied template pins nothing: a default changed in a later release still reaches an operator who never set it."""
    values = values or {}
    head = ["# Fractor station configuration. This file is its own documentation: each setting below says what it does",
            "# and its default. It holds the station's identity and wiring and every protocol setting; the remaining",
            "# station options move here with the settings clean-up (prd_station_ops_2026-11-25.md). Uncomment a line",
            "# to set it. Copy fractor.example.toml to fractor.toml (git-ignored) or point FRACTOR_CONFIG at your copy.",
            "# A command-line flag beats the environment, the environment (and .env) beats this file, this file beats",
            "# the built-in default. Generated by radio/station_config.py; an unknown setting, a wrong type or a value",
            "# outside its list refuses to start, by name.",
            ""]
    out = list(head)
    for section, title in (("station", "Station identity and wiring: your facts and your machine's."),
                           ("protocol", "Protocol settings: the station's defaults. Change one only for a reason.")):
        out += [f"[{section}]", f"# {title}", ""]
        for e in (x for x in SCHEMA if x.section == section):
            out += [f"# {line}" for line in _wrap(e.doc)]
            choices = _choices(e)
            if choices:
                out.append("# one of: " + ", ".join(_toml_value(e, c) for c in choices))
            out.append(f"# default: {_toml_value(e, e.default) or 'unset'}")
            if (section, e.key) in values and values[(section, e.key)] is not None:
                out.append(f"{e.key} = {_toml_value(e, values[(section, e.key)])}")
            else:
                shown = _toml_value(e, e.default)
                out.append(f"# {e.key} = {shown}" if shown else f"# {e.key} =")
            out.append("")
    return "\n".join(out).rstrip() + "\n"


#: Settings with a closed set of values, checked on load (argparse's ``choices`` do not apply to a parser default). The
#: station's parser holds the same lists; `scripts/tests/test_station_config.py` holds the two to each other.
_CHOICES = {("protocol", "known_bits"): ("off", "crawl", "structural", "session"),
            ("protocol", "whiten_fallback_trigger"): ("any", "none")}


def _choices(e: Entry):
    return _CHOICES.get((e.section, e.key))


def load(path: str | os.PathLike) -> dict:
    """``{(section, key): value}`` from a config file; refuses an unknown section or key, or a wrong type, by name."""
    try:
        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: not valid TOML: {e}") from e
    except (OSError, UnicodeDecodeError) as e:
        # FRACTOR_CONFIG naming a file that is not there ended the station on a bare FileNotFoundError (2026-12-11)
        raise ConfigError(f"{path}: cannot be read ({getattr(e, 'strerror', None) or e})") from e
    known = {(e.section, e.key): e for e in SCHEMA}
    out = {}
    for section, table in data.items():
        if not isinstance(table, dict) or section not in ("station", "protocol"):
            raise ConfigError(f"{path}: unknown section [{section}]")
        for key, v in table.items():
            e = known.get((section, key))
            if e is None:
                raise ConfigError(f"{path}: unknown setting [{section}] {key}")
            ok = (isinstance(v, bool) if e.type is bool else
                  isinstance(v, (int, float)) and not isinstance(v, bool) if e.type is float else
                  isinstance(v, int) and not isinstance(v, bool) if e.type is int else isinstance(v, str))
            if not ok:
                raise ConfigError(f"{path}: [{section}] {key} must be {e.type.__name__}, got {type(v).__name__}")
            if _choices(e) and v not in _choices(e):
                raise ConfigError(f"{path}: [{section}] {key} must be one of {list(_choices(e))}, got {v!r}")
            out[(section, key)] = e.type(v)
    return out


def default_path(repo_root: Path | None = None) -> Path | None:
    """`FRACTOR_CONFIG` if set; else `fractor.toml` at the repository root (a clone, not the packaged app, whose code
    sits inside a bundle an update replaces); else `fractor.toml` in the data directory
    (`radio.station_env.data_dir`, beside `station.env`); ``None`` when there is no file."""
    p = os.environ.get("FRACTOR_CONFIG")
    if p:
        return Path(p)
    if repo_root is not None or not getattr(sys, "frozen", False):
        q = (repo_root or Path(__file__).resolve().parents[1]) / CONFIG_NAME
        if q.exists():
            return q
        if repo_root is not None:
            return None
    from .station_env import data_dir
    q = data_dir() / CONFIG_NAME
    return q if q.exists() else None


def apply_identity(values: dict) -> dict:
    """Station identity into the environment where nothing is already set, so a real variable and `.env` (loaded first)
    win. Called before the station's parser is built, because its defaults read the environment. Returns what it set."""
    applied = {}
    for e in SCHEMA:
        v = values.get((e.section, e.key))
        if e.section == "station" and e.env and v not in (None, "") and e.env not in os.environ:
            os.environ[e.env] = str(v)
            applied[e.env] = str(v)
    return applied


def apply_protocol(values: dict, parser) -> dict:
    """Protocol settings as ``parser``'s defaults, so a flag still wins. Refuses a destination the parser does not have
    (the schema and the station have drifted). Returns what it set."""
    known = {a.dest for a in parser._actions}
    defaults = {}
    for e in SCHEMA:
        if e.section != "protocol" or (e.section, e.key) not in values:
            continue
        if e.dest not in known:
            raise ConfigError(f"[protocol] {e.key}: the station has no argument {e.dest!r} (schema and station drifted)")
        defaults[e.dest] = values[(e.section, e.key)]
    if defaults:
        parser.set_defaults(**defaults)
    return defaults


def main(argv=None) -> int:
    """``python -m radio.station_config`` prints the template; ``--write`` regenerates `fractor.example.toml`;
    ``--check PATH`` loads a file and prints what it sets (or why it refuses)."""
    import argparse
    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("--write", action="store_true", help=f"regenerate {EXAMPLE_NAME} at the repository root")
    ap.add_argument("--check", metavar="PATH", help="load a config file and print its settings")
    a = ap.parse_args(argv)
    if a.check:
        try:
            values = load(a.check)
        except ConfigError as e:
            print(f"refused: {e}")
            return 1
        for (section, key), v in sorted(values.items()):
            print(f"[{section}] {key} = {v!r}")
        return 0
    text = render()
    if a.write:
        (Path(__file__).resolve().parents[1] / EXAMPLE_NAME).write_text(text, encoding="utf-8")
        return 0
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
