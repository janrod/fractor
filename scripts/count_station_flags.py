#!/usr/bin/env python3
"""Count the deployable station's command-line options, one per argparse action (an option's `--no-` form and
aliases count once). An instrument for the daily focus review (`docs/reference/focus_review.md`): the flag audit
(`docs/reference/prd_flag_audit_2026-10-21.md`) counted 79 at `8b3eea7` and proposes 63.

    python scripts/count_station_flags.py          # the count
    python scripts/count_station_flags.py --list   # every option with its default
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def station_parser() -> argparse.ArgumentParser:
    """The station's parser, captured at its `parse_args` call so nothing past argument parsing runs."""
    sys.path.insert(0, str(REPO))
    captured: dict[str, argparse.ArgumentParser] = {}
    original = argparse.ArgumentParser.parse_args

    def capture(self, args=None, namespace=None):
        captured["parser"] = self
        raise SystemExit(0)

    argparse.ArgumentParser.parse_args = capture
    try:
        spec = importlib.util.spec_from_file_location("station", REPO / "scripts" / "stations" / "station_v0_03.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        try:
            module.main([])
        except SystemExit:
            pass
    finally:
        argparse.ArgumentParser.parse_args = original
    return captured["parser"]


def options(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    return [a for a in parser._actions if a.option_strings and a.dest != "help"]


def main() -> int:
    acts = options(station_parser())
    if "--list" in sys.argv[1:]:
        for a in acts:
            print(f"{'/'.join(a.option_strings)}  default={a.default!r}")
    print(len(acts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
