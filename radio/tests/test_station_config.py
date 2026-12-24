"""The station's config file (`docs/reference/prd_station_ops_2026-11-25.md` §6, falsifiers 1 and 2): it is its own
documentation, the committed template is the generator's output, and a hand-edited file round-trips or refuses by name."""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

import radio.station_config as sc
from arq.stack import StackSettings

REPO = Path(__file__).resolve().parents[2]


def test_the_template_is_the_generators_output():
    """Falsifier 1: `fractor.example.toml` is committed and equals `render()`; regenerate with
    ``python -m radio.station_config --write``."""
    assert (REPO / sc.EXAMPLE_NAME).read_text(encoding="utf-8") == sc.render()


def test_every_setting_is_documented_in_the_file():
    """Falsifier 1: every schema entry appears with its comment and its default, and every `StackSettings` field is in
    the schema (a field added to the one wiring without a line here fails)."""
    text = sc.render()
    assert {e.key for e in sc.SCHEMA if e.section == "protocol"} == set(StackSettings.field_names())
    for e in sc.SCHEMA:
        assert e.doc and len(e.doc) > 20, e.key
        assert f"# {e.key} =" in text, e.key
        first_words = " ".join(e.doc.split()[:4])
        assert first_words in " ".join(text.split()), (e.key, first_words)
    keys = [(e.section, e.key) for e in sc.SCHEMA]
    assert len(keys) == len(set(keys))


def _non_defaults() -> dict:
    """A non-default value of every entry's type, so the round trip covers str, int, float and bool."""
    out = {}
    for e in sc.SCHEMA:
        if sc._choices(e):
            v = next(c for c in sc._choices(e) if c != e.default)
        elif e.type is bool:
            v = not e.default
        elif e.type is int:
            v = 7 if e.default != 7 else 8
        elif e.type is float:
            v = 2.5 if e.default != 2.5 else 3.5
        else:
            v = 'a "quoted" value \\ with a backslash'
        out[(e.section, e.key)] = v
    return out


@pytest.mark.parametrize("which", ["defaults", "non-defaults", "none"])
def test_the_file_round_trips(tmp_path, which):
    """Falsifier 2: loading the rendered file returns the values rendered."""
    if which == "defaults":
        values = {(e.section, e.key): e.default for e in sc.SCHEMA if e.default is not None}
    elif which == "non-defaults":
        values = _non_defaults()
    else:
        values = {}
    f = tmp_path / "fractor.toml"
    f.write_text(sc.render(values), encoding="utf-8")
    assert sc.load(f) == values


@pytest.mark.parametrize("body, named", [
    ("[protocol]\nmax_bursts = 8\n", "max_bursts"),                     # a typo
    ("[protocl]\nmax_burst = 8\n", "protocl"),                          # a section typo
    ("[protocol]\nmax_burst = \"8\"\n", "max_burst"),                   # a string for an int
    ("[protocol]\nmax_burst = true\n", "max_burst"),                    # a bool is not an int
    ("[protocol]\nt2 = 1\n", "t2"),                                     # an int is not a bool
    ("[protocol]\nknown_bits = \"crawlx\"\n", "known_bits"),            # outside its list
    ("[station]\ncallsign = 7\n", "callsign"),
    ("[protocol\nmax_burst = 8\n", "not valid TOML"),
])
def test_a_bad_file_refuses_by_name(tmp_path, body, named):
    """Falsifier 2: a hand-edited file is never half-read in silence."""
    f = tmp_path / "fractor.toml"
    f.write_text(body, encoding="utf-8")
    with pytest.raises(sc.ConfigError, match=named):
        sc.load(f)


def test_a_file_that_is_not_there_refuses_by_name(tmp_path):
    """FRACTOR_CONFIG naming a missing file ended the station on a bare FileNotFoundError (2026-12-11)."""
    with pytest.raises(sc.ConfigError, match="nothere.toml: cannot be read"):
        sc.load(tmp_path / "nothere.toml")


def test_an_int_is_a_legal_float():
    e = next(e for e in sc.SCHEMA if e.key == "ceiling_upshift_db")
    assert e.type is float
    assert sc.load(_write(e, "ceiling_upshift_db = 3")) == {("protocol", "ceiling_upshift_db"): 3.0}


def _write(e, line):
    import tempfile
    f = Path(tempfile.mkdtemp()) / "c.toml"
    f.write_text(f"[{e.section}]\n{line}\n", encoding="utf-8")
    return f


def test_identity_fills_only_what_nothing_else_set(monkeypatch):
    """Precedence below the environment: a real variable (or `.env`, loaded first) wins; the file fills the rest."""
    monkeypatch.setenv("FRACTOR_CALLSIGN", "JA8BBB")
    monkeypatch.delenv("FRACTOR_GRID", raising=False)
    got = sc.apply_identity({("station", "callsign"): "JA9AAA", ("station", "grid"): "PM95"})
    import os
    assert os.environ["FRACTOR_CALLSIGN"] == "JA8BBB" and os.environ["FRACTOR_GRID"] == "PM95"
    assert got == {"FRACTOR_GRID": "PM95"}
    monkeypatch.delenv("FRACTOR_GRID", raising=False)


def test_the_default_path_is_the_environments_then_the_repositorys(monkeypatch, tmp_path):
    monkeypatch.setenv("FRACTOR_CONFIG", str(tmp_path / "x.toml"))
    assert sc.default_path() == tmp_path / "x.toml"
    monkeypatch.delenv("FRACTOR_CONFIG")
    assert sc.default_path(tmp_path) is None
    (tmp_path / sc.CONFIG_NAME).write_text("")
    assert sc.default_path(tmp_path) == tmp_path / sc.CONFIG_NAME


def test_the_schema_types_match_the_dataclass():
    for f in dataclasses.fields(StackSettings):
        e = next(x for x in sc.SCHEMA if x.section == "protocol" and x.key == f.name)
        assert e.default == f.default and e.type.__name__ in str(f.type), f.name
