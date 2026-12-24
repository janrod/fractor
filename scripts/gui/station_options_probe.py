#!/usr/bin/env python
"""Read the station's command-line options FROM THE STATION — and check an argv against them.

The station builds its argparse parser inside ``main()``. This probe captures that parser
object (``ArgumentParser.parse_args`` is patched to grab ``self`` and stop, so nothing after
it runs: no rig, no sound card, no keying), then either

    --describe          prints every option as JSON (flag, dest, kind, default, choices, help)
    --validate ARGS...  parses ARGS with the real parser; prints {"ok": bool, "error": str}

Run as a subprocess: importing the station drags numpy and the PHY, and the UI process is
deliberately import-light. This is what makes the operator console's option panel
drift-proof — a flag added to the station appears in the UI with no UI edit, and a flag
renamed there can never be emitted here (`prd_alpha_operator_ui_and_installer.md` §4.3).
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"


class _Captured(Exception):
    pass


def station_parser() -> argparse.ArgumentParser:
    sys.path.insert(0, str(REPO))
    spec = importlib.util.spec_from_file_location("_fractor_station_for_options", STATION)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    got: dict = {}
    original = argparse.ArgumentParser.parse_args

    def grab(self, args=None, namespace=None):
        got["parser"] = self
        raise _Captured

    argparse.ArgumentParser.parse_args = grab
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            mod.main([])
    except _Captured:
        pass
    finally:
        argparse.ArgumentParser.parse_args = original
    if "parser" not in got:
        raise RuntimeError("the station's main() did not reach parse_args")
    return got["parser"]


def _kind(a: argparse.Action) -> str:
    if isinstance(a, argparse.BooleanOptionalAction):
        return "bool_optional"
    if isinstance(a, argparse._StoreTrueAction):  # noqa: SLF001 - argparse has no public name
        return "store_true"
    if isinstance(a, argparse._StoreFalseAction):  # noqa: SLF001
        return "store_false"
    if a.choices is not None:
        return "choice"
    if isinstance(a, argparse._StoreAction):  # noqa: SLF001
        return "value"
    return "other"


def _numeric(a: argparse.Action) -> str | None:
    """"int" / "float" if the option takes a number, else None — so the UI can offer a
    number input with a step. Decided by the option's own type: plain int/float, a default
    of that type, or a custom validator that turns a sample numeral into an int/float."""
    if _kind(a) != "value":
        return None
    if a.type in (int, float):
        return a.type.__name__
    if isinstance(a.default, bool):
        return None
    if isinstance(a.default, (int, float)) and a.type is None:
        return type(a.default).__name__
    if callable(a.type):
        for sample in ("1", "2", "4", "8", "16", "0.5", "0.1", "0"):
            try:
                v = a.type(sample)
            except Exception:  # noqa: BLE001 - a validator refusing a sample is expected
                continue
            if isinstance(v, bool):
                return None
            if isinstance(v, int):
                return "int"
            if isinstance(v, float):
                return "float"
            return None
    return None


def describe(parser: argparse.ArgumentParser) -> list[dict]:
    out = []
    for a in parser._actions:  # noqa: SLF001
        if isinstance(a, argparse._HelpAction) or not a.option_strings:  # noqa: SLF001
            continue
        default = a.default
        if not isinstance(default, (str, int, float, bool, type(None))):
            default = str(default)
        help_text = (a.help or "")
        try:
            help_text = help_text % {"default": a.default, "prog": parser.prog}
        except (TypeError, ValueError, KeyError):
            pass
        flag = next((o for o in a.option_strings if o.startswith("--")), a.option_strings[0])
        out.append({
            "flag": flag, "aliases": [o for o in a.option_strings if o != flag],
            "dest": a.dest, "kind": _kind(a), "default": default,
            "choices": [str(c) for c in a.choices] if a.choices is not None else None,
            "metavar": a.metavar if isinstance(a.metavar, str) else None,
            "numeric": _numeric(a),
            "help": " ".join(help_text.split()),
        })
    return out


def validate(parser: argparse.ArgumentParser, args: list[str]) -> dict:
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            parser.parse_args(args)
    except SystemExit:
        lines = [ln for ln in err.getvalue().strip().splitlines() if ln.strip()]
        return {"ok": False, "error": lines[-1] if lines else "rejected"}
    return {"ok": True, "error": ""}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = station_parser()
    if argv[:1] == ["--describe"]:
        print(json.dumps(describe(parser)))
        return 0
    if argv[:1] == ["--validate"]:
        print(json.dumps(validate(parser, argv[1:])))
        return 0
    print("usage: station_options_probe.py --describe | --validate ARGS...", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
