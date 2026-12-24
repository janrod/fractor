"""The config file reaches the station (`docs/reference/prd_station_ops_2026-11-25.md` §6, falsifiers 3 and 4): a value in
the file reaches the build, the environment beats the file, a flag beats both; with no file, or a file that sets every
protocol setting to its default, the station builds exactly as it does without one. The schema and the station's parser
are held to each other here (each destination exists, each closed list is the parser's)."""
from __future__ import annotations

import argparse

import pytest

import radio.station_config as sc

BASE = ["--dry-run", "--session-id", "7", "--callsign", "JA1ZZZ", "--role", "initiator", "--message", "hello"]


@pytest.fixture()
def st(monkeypatch):
    import scripts.stations.station_v0_03 as st
    # Hermetic: no `.env`, no operator file, no identity in the environment unless a test sets it.
    monkeypatch.setattr(st, "load_dotenv", lambda *a, **k: {})
    monkeypatch.delenv("FRACTOR_CONFIG", raising=False)
    for e in sc.SCHEMA:
        if e.env:
            monkeypatch.delenv(e.env, raising=False)
    monkeypatch.setattr(sc, "default_path", lambda repo_root=None: None)
    return st


class _Got(Exception):
    pass


def _built(st, monkeypatch, argv, config=None, tmp_path=None):
    """(args, link, session) the station's own main builds for ``argv`` under the config file text ``config``."""
    if config is not None:
        f = tmp_path / "fractor.toml"
        f.write_text(config, encoding="utf-8")
        monkeypatch.setattr(sc, "default_path", lambda repo_root=None: f)
    got = {}
    orig = st.build

    def cap(args, **kw):
        link, sess = orig(args, **kw)
        got.update(args=args, link=link, sess=sess)
        raise _Got()
    monkeypatch.setattr(st, "build", cap)
    with pytest.raises(_Got):
        st.main(argv)
    monkeypatch.setattr(st, "build", orig)
    return got["args"], got["link"], got["sess"]


def test_a_file_value_reaches_the_build_and_a_flag_beats_it(st, monkeypatch, tmp_path):
    """Falsifier 3, protocol settings: the file's value is the build's; the flag's beats it."""
    toml = "[protocol]\nmax_burst = 8\nanchor_slot_cap = 0\n"
    _a, _l, base = _built(st, monkeypatch, BASE)
    _a, link, sess = _built(st, monkeypatch, BASE, toml, tmp_path)
    assert base.cfg.max_burst_frames == 16 and sess.cfg.max_burst_frames == 8 and link.anchor_slot_cap is None
    _a, _l, sess = _built(st, monkeypatch, BASE + ["--max-burst", "4"], toml, tmp_path)
    assert sess.cfg.max_burst_frames == 4


def test_the_environment_beats_the_file_and_a_flag_beats_both(st, monkeypatch, tmp_path):
    """Falsifier 3, identity: file < environment < flag."""
    argv = [a for a in BASE if a not in ("--callsign", "JA1ZZZ")]
    toml = '[station]\ncallsign = "JA9AAA"\n'
    args, _l, _s = _built(st, monkeypatch, argv, toml, tmp_path)
    assert args.callsign == "JA9AAA"
    monkeypatch.setenv("FRACTOR_CALLSIGN", "JA8BBB")
    args, _l, _s = _built(st, monkeypatch, argv, toml, tmp_path)
    assert args.callsign == "JA8BBB"
    args, _l, _s = _built(st, monkeypatch, argv + ["--callsign", "JA7CCC"], toml, tmp_path)
    assert args.callsign == "JA7CCC"


def test_a_file_of_defaults_changes_nothing(st, monkeypatch, tmp_path):
    """Falsifier 4: the template (everything commented out) and a file that sets every protocol setting to its default
    both build what no file builds (a default in the schema that differed from the station's would show here)."""
    from scripts.tests.test_one_wiring import _snap
    _a, l0, s0 = _built(st, monkeypatch, BASE)
    ref = _snap(l0, s0)
    _a, l1, s1 = _built(st, monkeypatch, BASE, sc.render(), tmp_path)
    assert _snap(l1, s1) == ref
    every = {(e.section, e.key): e.default for e in sc.SCHEMA if e.section == "protocol" and e.default is not None}
    _a, l2, s2 = _built(st, monkeypatch, BASE, sc.render(every), tmp_path)
    assert _snap(l2, s2) == ref


def _station_parser(st) -> argparse.ArgumentParser:
    got = {}
    orig = argparse.ArgumentParser.parse_args

    def grab(self, *a, **k):
        got["p"] = self
        raise _Got()
    argparse.ArgumentParser.parse_args = grab
    try:
        with pytest.raises(_Got):
            st.main([])
    finally:
        argparse.ArgumentParser.parse_args = orig
    return got["p"]


def test_the_schema_and_the_station_parser_agree(st):
    """Every protocol entry defaults a real argument with the same default (fade_hold_s: unset is the turn layer's
    900 s, the parser's default), and every closed list is the parser's."""
    from arq.turn import TurnConfig
    acts = {a.dest: a for a in _station_parser(st)._actions}
    for e in sc.SCHEMA:
        if e.section != "protocol":
            continue
        assert e.dest in acts, e.key
        want = TurnConfig().fade_hold_s if (e.key == "fade_hold_s" and e.default is None) else e.default
        assert acts[e.dest].default == want, (e.key, acts[e.dest].default, want)
        if acts[e.dest].choices:
            assert tuple(sc._choices(e) or ()) == tuple(acts[e.dest].choices), e.key


def test_the_identity_keys_are_the_env_templates():
    """The `[station]` section and `.env.example` name the same variables until the bench machines move to the file."""
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / ".env.example").read_text()
    in_env = {ln.split("=", 1)[0].strip() for ln in text.splitlines() if ln.startswith("FRACTOR_")}
    assert in_env == {e.env for e in sc.SCHEMA if e.section == "station"}
