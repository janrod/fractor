"""Tests for the git-ignored station `.env` loader.

The property that matters is **precedence**, and it matters because this file
configures a transmitter: a loader that overwrote the environment would silently
override an operator's own `FRACTOR_CALLSIGN=... python station...`, and the
callsign is the one field JA rules require to be right.

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest radio/tests/test_station_env.py -o addopts=
"""
import os
from pathlib import Path

import pytest

from radio.station_env import load_dotenv, parse_dotenv, station_default


def test_dotenv_never_overwrites_an_already_set_variable(tmp_path, monkeypatch):
    """An explicit environment variable wins. This is the safety property."""
    env = tmp_path / ".env"
    env.write_text("FRACTOR_CALLSIGN=FROMFILE\nFRACTOR_GRID=PM95tq\n")
    monkeypatch.setenv("FRACTOR_CALLSIGN", "FROMENV")
    monkeypatch.delenv("FRACTOR_GRID", raising=False)

    applied = load_dotenv(env)

    assert os.environ["FRACTOR_CALLSIGN"] == "FROMENV"
    assert os.environ["FRACTOR_GRID"] == "PM95tq"
    # Only what it actually set comes back, so a caller can report it truthfully.
    assert applied == {"FRACTOR_GRID": "PM95tq"}


def test_a_missing_dotenv_is_not_an_error(tmp_path):
    """The common case is a developer machine with no radio and no `.env`."""
    assert load_dotenv(tmp_path / "does-not-exist") == {}


def test_a_malformed_line_does_not_lose_the_rest_of_the_file():
    """Hand-edited at a radio, often in a hurry.

    A stray line must not stop a station from starting with its other settings.
    """
    parsed = parse_dotenv(
        "FRACTOR_CALLSIGN=JA1CALL\n"
        "this line has no equals sign\n"
        "=novalue\n"
        "FRACTOR_GRID=PM95tq\n"
    )
    assert parsed == {"FRACTOR_CALLSIGN": "JA1CALL", "FRACTOR_GRID": "PM95tq"}


def test_comments_blanks_export_and_quotes():
    parsed = parse_dotenv(
        "# a comment\n"
        "\n"
        "   \n"
        "export FRACTOR_RIG_MODEL=3073\n"
        'FRACTOR_GRID="PM95tq"\n'
        "FRACTOR_CALLSIGN='JA1CALL'\n"
        "FRACTOR_RIG_PORT=/dev/cu.usbserial-0001   # trailing comment\n"
    )
    assert parsed == {
        "FRACTOR_RIG_MODEL": "3073",
        "FRACTOR_GRID": "PM95tq",
        "FRACTOR_CALLSIGN": "JA1CALL",
        "FRACTOR_RIG_PORT": "/dev/cu.usbserial-0001",
    }


def test_a_hash_inside_a_value_is_not_a_comment():
    """Only a `#` that follows whitespace starts a comment.

    Serial device names and passwords legitimately contain one, and silently
    truncating a rig port produces a station that cannot key with no clue why.
    """
    assert parse_dotenv("K=abc#def\n") == {"K": "abc#def"}
    assert parse_dotenv('K="abc # def"\n') == {"K": "abc # def"}
    assert parse_dotenv("K=abc # def\n") == {"K": "abc"}


def test_an_empty_value_reads_as_empty_not_as_missing(tmp_path, monkeypatch):
    """`.env.example` ships keys with empty values; they must not become "".

    A station flag whose default is `""` is not the same as one that is unset —
    `--rig-port ''` would be passed to rigctld. The call sites therefore write
    `station_default(...) or <fallback>`, and this pins the behaviour they rely on.
    """
    env = tmp_path / ".env"
    env.write_text("FRACTOR_RIG_PORT=\n")
    monkeypatch.delenv("FRACTOR_RIG_PORT", raising=False)
    load_dotenv(env)
    assert os.environ["FRACTOR_RIG_PORT"] == ""
    assert (station_default("FRACTOR_RIG_PORT") or "/dev/fallback") == "/dev/fallback"


def test_station_default_falls_back_when_unset(monkeypatch):
    monkeypatch.delenv("FRACTOR_NOT_SET_ANYWHERE", raising=False)
    assert station_default("FRACTOR_NOT_SET_ANYWHERE", "N0CALL") == "N0CALL"
    assert station_default("FRACTOR_NOT_SET_ANYWHERE") is None


def test_the_committed_example_documents_every_key_the_code_reads():
    """`.env.example` is the only documentation of these keys, so it must be complete.

    A key that the station reads but the template never mentions is invisible to
    an operator setting up a new machine.
    """
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    example = (root / ".env.example").read_text()
    read_keys = set()
    for src in [(root / "scripts" / "stations" / "station_v0_03.py"),
                (root / "scripts" / "run_active_sounding.py")]:
        for node in ast.walk(ast.parse(src.read_text())):
            if (isinstance(node, ast.Call)
                    and getattr(node.func, "id", None) == "station_default"
                    and node.args
                    and isinstance(node.args[0], ast.Constant)):
                read_keys.add(node.args[0].value)
    assert read_keys, "no station_default() call sites found — did they move?"
    missing = sorted(k for k in read_keys if k not in example)
    assert not missing, f".env.example does not document: {missing}"


def test_the_real_dotenv_is_git_ignored():
    """The whole point: a callsign is personally identifying and must not be committed."""
    import pathlib
    import shutil
    import subprocess

    root = pathlib.Path(__file__).resolve().parents[2]
    if not (root / ".git").exists() or shutil.which("git") is None:
        # A tarball or `git archive` tree (the Linux check, 2026-10-23), or no git, commits nothing.
        pytest.skip("not a git checkout")
    r = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=root)
    assert r.returncode == 0, ".env is NOT git-ignored"


def test_no_station_help_string_has_an_unescaped_percent():
    """`--help` crashed at HEAD for want of a doubled `%`.

    argparse runs every help string through `%`-formatting, so a literal percent
    must be written `%%`. A help string reading "the equalizer is only 5-7.7% of
    a decode" parses `% o` as a format spec — space flag, octal conversion — and
    raises `TypeError: %o format: an integer is required, not dict`. The whole
    of `--help` dies, on the deployable, and no test noticed.

    Checked across every `add_argument(help=...)` in the station rather than the
    one that broke, because the next person to write "50% duty" in a help string
    will reintroduce it.
    """
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    targets = [root / "scripts" / "stations" / "station_v0_03.py",
               root / "scripts" / "run_active_sounding.py"]
    offenders = []
    for src in targets:
        for node in ast.walk(ast.parse(src.read_text())):
            if not (isinstance(node, ast.Call)
                    and getattr(node.func, "attr", None) == "add_argument"):
                continue
            for kw in node.keywords:
                if kw.arg != "help":
                    continue
                try:
                    text = ast.literal_eval(kw.value)
                except (ValueError, TypeError):
                    continue          # a computed help string; not checkable here
                if not isinstance(text, str):
                    continue
                i = 0
                while i < len(text):
                    if text[i] == "%":
                        if text[i:i + 2] in ("%%",) or text[i:i + 2] == "%(":
                            i += 2
                            continue
                        offenders.append((src.name, node.lineno,
                                          text[max(0, i - 30):i + 10]))
                        break
                    i += 1
    assert not offenders, (
        "unescaped '%' in an argparse help string — write '%%' for a literal "
        f"percent, or --help raises: {offenders}")


def test_the_station_help_actually_renders():
    """The end-to-end version of the above: build the parser and format its help.

    A static check can miss a computed help string, so this exercises the real
    argparse path that crashed.
    """
    import subprocess
    import sys
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2]
    r = subprocess.run(
        [sys.executable, str(root / "scripts" / "stations" / "station_v0_03.py"),
         "--help"],
        capture_output=True, text=True, cwd=root, timeout=180)
    assert r.returncode == 0, f"--help exited {r.returncode}:\n{r.stderr[-2000:]}"
    assert "--callsign" in r.stdout


def test_station_default_int_tolerates_a_hand_edited_mistake(monkeypatch):
    """A bad value costs a default, not a station that will not start.

    Same reason `parse_dotenv` skips a malformed line: this file gets edited at a
    radio. An empty value — which `.env.example` ships for every optional key —
    is "unset", not zero.
    """
    from radio.station_env import station_default_int

    monkeypatch.setenv("FRACTOR_RIG_BAUD", "nineteen thousand")
    assert station_default_int("FRACTOR_RIG_BAUD", 19200) == 19200
    monkeypatch.setenv("FRACTOR_RIG_BAUD", "")
    assert station_default_int("FRACTOR_RIG_BAUD", 19200) == 19200
    assert station_default_int("FRACTOR_RIG_BAUD") is None
    monkeypatch.setenv("FRACTOR_RIG_BAUD", " 38400 ")
    assert station_default_int("FRACTOR_RIG_BAUD") == 38400
    monkeypatch.setenv("FRACTOR_RIG_BAUD", "0x2580")      # bases accepted
    assert station_default_int("FRACTOR_RIG_BAUD") == 9600


# --------------------------------------------------------------------------- #
# Where the configuration lives (owner 2026-12-07: it moves to the data directory)
# --------------------------------------------------------------------------- #
def test_config_path_prefers_the_override_then_a_clones_env_then_the_data_dir(tmp_path, monkeypatch):
    import sys as _sys

    import radio.station_env as se
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("FRACTOR_ENV", raising=False)
    repo_env = Path(se.__file__).resolve().parents[1] / se.DOTENV_NAME
    expected_default = repo_env if repo_env.is_file() else tmp_path / "data" / se.CONFIG_NAME
    assert se.config_path() == expected_default
    # A frozen app never reads a .env that happens to sit beside its code.
    monkeypatch.setattr(_sys, "frozen", True, raising=False)
    assert se.config_path() == tmp_path / "data" / "station.env"
    monkeypatch.setenv("FRACTOR_ENV", str(tmp_path / "mine.env"))
    assert se.config_path() == tmp_path / "mine.env"


def test_load_dotenv_reads_the_resolved_configuration(tmp_path, monkeypatch):
    import radio.station_env as se
    conf = tmp_path / "station.env"
    conf.write_text("FRACTOR_CALLSIGN=JA1ZZZ\n")
    monkeypatch.setenv("FRACTOR_ENV", str(conf))
    monkeypatch.delenv("FRACTOR_CALLSIGN", raising=False)
    assert se.load_dotenv() == {"FRACTOR_CALLSIGN": "JA1ZZZ"}


def test_the_ui_data_dir_is_the_stations(tmp_path, monkeypatch):
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "gui"))
    import datadir

    import radio.station_env as se
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path))
    assert datadir.root() == se.data_dir() == tmp_path


def test_the_env_file_override_and_the_options_file_override_are_different_names(tmp_path, monkeypatch):
    """2026-12-07: `FRACTOR_CONFIG` named both the TOML options file and the identity file, so the UI's Options read a
    .env as TOML (a traceback on the tab). Each file has its own override now."""
    import radio.station_config as sc
    import radio.station_env as se
    monkeypatch.setenv("FRACTOR_CONFIG", str(tmp_path / "opts.toml"))
    monkeypatch.setenv("FRACTOR_ENV", str(tmp_path / "id.env"))
    assert se.config_path() == tmp_path / "id.env"
    assert sc.default_path() == tmp_path / "opts.toml"


def test_the_packaged_app_reads_its_options_file_from_the_data_directory(tmp_path, monkeypatch):
    import sys as _sys

    import radio.station_config as sc
    monkeypatch.delenv("FRACTOR_CONFIG", raising=False)
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(_sys, "frozen", True, raising=False)
    assert sc.default_path() is None
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / sc.CONFIG_NAME).write_text("")
    assert sc.default_path() == tmp_path / "data" / sc.CONFIG_NAME
