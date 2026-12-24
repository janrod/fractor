"""The flag counter reads the station's real parser: one action per option, `--no-` forms and aliases once."""
from __future__ import annotations

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "count_station_flags.py"


def _module():
    spec = importlib.util.spec_from_file_location("count_station_flags", _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_counts_each_station_option_once():
    m = _module()
    acts = m.options(m.station_parser())
    names = [a.option_strings[0] for a in acts]
    assert len(names) == len(set(names))
    assert "--callsign" in names and "--help" not in names
    # A BooleanOptionalAction is one action carrying both spellings.
    t2 = next(a for a in acts if "--t2" in a.option_strings)
    assert "--no-t2" in t2.option_strings
