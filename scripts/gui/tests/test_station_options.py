"""The Options tab: every station option, from the station's own parser, defaults untouched.

Pins: the list really is the station's (not a copy); nothing is emitted unless changed;
booleans that default ON are turned off with --no-X (the T/2 drift class); the console's own
flags cannot be set twice; and every switch/choice the tab can produce parses on the real
station parser.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

GUI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GUI))
sys.path.insert(0, str(GUI.parents[1]))

import station_cmd  # noqa: E402
import station_options as so  # noqa: E402
from config_store import StationConfig  # noqa: E402


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture(scope="module")
def spec(tmp_path_factory):
    import os
    old = os.environ.get("FRACTOR_DATA_DIR")
    os.environ["FRACTOR_DATA_DIR"] = str(tmp_path_factory.mktemp("spec"))
    try:
        return so.load_spec(use_cache=False)
    finally:
        if old is None:
            os.environ.pop("FRACTOR_DATA_DIR", None)
        else:
            os.environ["FRACTOR_DATA_DIR"] = old


SYNTH = [
    {"flag": "--pinned", "dest": "pinned", "kind": "store_true", "default": False},
    {"flag": "--t2", "dest": "t2", "kind": "bool_optional", "default": True},
    {"flag": "--scheduled-end", "dest": "scheduled_end", "kind": "bool_optional",
     "default": None},
    {"flag": "--known-bits", "dest": "known_bits", "kind": "choice", "default": "crawl",
     "choices": ["off", "crawl"]},
    {"flag": "--max-burst", "dest": "max_burst", "kind": "value", "default": 16},
    {"flag": "--callsign", "dest": "callsign", "kind": "value", "default": "N0CALL"},
]


def test_nothing_is_emitted_at_defaults():
    vals = {o["dest"]: so.default_value(o) for o in SYNTH}
    assert so.extra_argv(SYNTH, vals) == []
    assert so.extra_argv(SYNTH, {}) == []


def test_changed_values_become_station_flags():
    vals = {"pinned": True, "t2": False, "scheduled_end": "on", "known_bits": "off",
            "max_burst": "8", "callsign": "XX1XX"}
    # emission semantics, independent of which options the operator view shows (dev=True)
    out = so.extra_argv(SYNTH, vals, dev=True)
    assert out == ["--pinned", "--no-t2", "--scheduled-end", "--known-bits", "off",
                   "--max-burst", "8"]
    assert "--callsign" not in out, "an owned option must never come from the Options tab"
    assert so.extra_argv(SYNTH, {"scheduled_end": "off"}, dev=True) == ["--no-scheduled-end"]
    assert so.extra_argv(SYNTH, {"max_burst": "16"}, dev=True) == [], \
        "typing the default is no change"
    assert "--scheduled-end" not in so.extra_argv(SYNTH, vals), "bench-only: not sent"


def test_daemon_argv_refuses_options_that_clash_with_its_own_flags(tmp_path):
    cfg = StationConfig(callsign="JA1XYZ", antenna="dummy", ptt_method="vox")
    kw = dict(log_path=tmp_path / "l", inbox_dir=tmp_path / "in", drive_table=tmp_path / "d.json", answering=True)
    with pytest.raises(ValueError, match="--callsign"):
        station_cmd.daemon_argv(cfg, extra=["--callsign", "XX1XX"], **kw)
    argv = station_cmd.daemon_argv(cfg, extra=["--allow-cross-fs"], **kw)
    assert argv[-1] == "--allow-cross-fs"


# ------------------------------------------------------------------ against the real station
def test_the_list_is_the_stations_own(spec):
    flags = {o["flag"] for o in spec}
    for f in ("--allow-cross-fs", "--t2", "--known-bits", "--listen-before-talk",
              "--robust-establish", "--max-burst"):
        assert f in flags, f
    assert len(so.configurable(spec)) >= 30


def test_owned_options_cover_every_flag_the_console_sets_itself(spec):
    by_flag = {o["flag"]: o["dest"] for o in spec}
    missing = [f for f in station_cmd.OPERATOR_FLAGS if f not in by_flag]
    assert not missing, f"OPERATOR_FLAGS names flags the station no longer has: {missing}"
    not_owned = [f for f in station_cmd.OPERATOR_FLAGS if by_flag[f] not in so.OWNED]
    assert not not_owned, f"settable twice (Options tab and the console): {not_owned}"


def test_dev_mode_shows_every_configurable_option(spec):
    shown = {o["dest"] for _n, _b, opts in so.grouped(spec, dev=True) for o in opts}
    assert shown == {o["dest"] for o in so.configurable(spec)}


def test_operator_view_shows_exactly_the_catalogue(spec):
    shown = {o["dest"] for _n, _b, opts in so.grouped(spec) for o in opts}
    assert shown == set(so.CATALOG), set(so.CATALOG) ^ shown


def test_catalogue_names_only_options_the_station_has(spec):
    dests = {o["dest"] for o in spec}
    stale = sorted(set(so.CATALOG) - dests)
    assert not stale, f"the catalogue names options the station dropped: {stale}"


def test_no_bench_only_option_reaches_the_operator_view(spec):
    """Owner 2026-10-07: unshipped / bench-only flags are not operator options. The station's
    own help is the authority on which they are."""
    leaks = [o["flag"] for o in so.configurable(spec) if o["dest"] in so.CATALOG
             and any(m.lower() in o["help"].lower() for m in so.BENCH_MARKERS)]
    assert not leaks, f"bench-only options in the operator catalogue: {leaks}"
    for d in ("fade_hold_s", "ceiling_upshift", "whiten_fallback", "acq_gate", "anchor_slot_cap"):
        assert d not in so.CATALOG, d


def test_no_preflight_is_never_an_operator_option():
    """--no-preflight skips the rig preflight, and the band-plan check runs inside it
    (station_v0_03.py live(): the preflight branch is not entered), so it would let an
    operator key data off the band plan. Dev-only."""
    assert "no_preflight" not in so.CATALOG


def test_every_catalogue_entry_is_plain_language():
    for d, e in so.CATALOG.items():
        assert e["title"] and not e["title"].startswith("-"), d
        assert len(e["about"]) >= 20 and "_" not in e["title"], d
        assert e["group"] in {g for g, _ in so.OPERATOR_GROUPS}, d


def test_a_hidden_option_is_never_sent_from_the_operator_console(spec):
    vals = {"fade_hold_s": "60", "whiten_fallback": True, "max_burst": "8"}
    assert so.extra_argv(spec, vals) == ["--max-burst", "8"]
    assert set(so.extra_argv(spec, vals, dev=True)) >= {"--fade-hold-s", "--whiten-fallback",
                                                       "--max-burst"}


def test_groups_name_only_options_the_station_has(spec):
    dests = {o["dest"] for o in spec}
    stale = [d for _n, _b, ds in so.GROUPS for d in ds if d not in dests]
    assert not stale, f"GROUPS names options the station dropped: {stale}"


def test_every_switch_and_choice_flipped_at_once_parses_on_the_station(spec):
    vals = {}
    for o in so.configurable(spec):
        k = o["kind"]
        if k in ("store_true", "store_false"):
            vals[o["dest"]] = not bool(o["default"])
        elif k == "bool_optional":
            vals[o["dest"]] = "on" if o["default"] is None else (not o["default"])
        elif k == "choice":
            vals[o["dest"]] = next(c for c in o["choices"] if c != str(o["default"]))
    # --legacy-cat and --legacy-rx are mutually exclusive with other paths at RUN time, not
    # parse time; the parser is the judge here.
    extra = so.extra_argv(spec, vals, dev=True)
    assert len(extra) >= 15
    ok, err = so.validate(extra)
    assert ok, err


def test_value_options_with_a_default_reparse_at_that_default(spec):
    extra = []
    for o in so.configurable(spec):
        if o["kind"] == "value" and o["default"] not in (None, ""):
            extra += [o["flag"], str(o["default"])]   # (validate parses; no visibility rule)
    ok, err = so.validate(extra)
    assert ok, err


def test_a_bad_value_is_refused_with_the_stations_message():
    ok, err = so.validate(["--taps", "banana"])
    assert not ok and "taps" in err


def test_a_default_on_switch_turned_off_emits_the_negative_flag(spec):
    """The T/2 drift class: a switch the station defaults ON is turned off with --no-X."""
    assert so.extra_argv(spec, {"lbt": True}) == []
    assert so.extra_argv(spec, {"lbt": False}) == ["--no-listen-before-talk"]
    assert so.extra_argv(spec, {"calibrate_drive": False}) == ["--no-calibrate-drive"]


def test_inverted_switch_emits_the_negative_flag():
    """An `invert` entry shows a --no-X store_true the right way round: ON at the default (no
    flag); turning it OFF stores True and emits --no-X. No catalogued option needs it today."""
    synth = [{"flag": "--no-thing", "dest": "no_thing", "kind": "store_true", "default": False}]
    so.CATALOG["no_thing"] = dict(group="Receiver", title="Thing", about="A thing.", invert=True)
    try:
        assert so.extra_argv(synth, {"no_thing": False}) == []
        assert so.extra_argv(synth, {"no_thing": True}) == ["--no-thing"]
    finally:
        del so.CATALOG["no_thing"]


def test_a_failed_probe_shows_the_reason_not_the_traceback():
    """2026-12-07: a broken options file showed on the Options tab as the tail of a traceback, cut mid-line."""
    import station_options as so
    tb = ('Traceback (most recent call last):\n  File "x.py", line 3, in <module>\n'
          '    config_values = station_config.load(config_path) if config_path is not None else {}\n'
          'radio.station_config.ConfigError: /home/op/fractor.toml: not valid TOML: Invalid value (at line 5, column 18)\n')
    assert so.probe_failure(tb) == "/home/op/fractor.toml: not valid TOML: Invalid value (at line 5, column 18)"
    assert so.probe_failure("") == "options probe failed"
    assert so.probe_failure("plain message") == "plain message"
