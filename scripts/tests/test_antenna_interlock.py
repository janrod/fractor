"""The antenna interlock (`radio.antenna`, owner gate 2026-09-28).

Written from the 2026-09-27 incident it exists for: a session moved a rig on a single-band
15 m whip to 10 m and keyed it; every band-plan check passed and the rig's SWR (read after its
internal tuner) said 1.00. The tests pin the owner's rule:

* unset -> refuse to tune or key;
* one band -> that band only, refused BEFORE the rig is even retuned;
* ``multiband`` -> any band, with an ATU tune before the first key-down on each band, and a
  failed or impossible tune refuses the key;
* ``dummy`` -> any band, no tune (the bench).
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from radio.antenna import (ANTENNA_ENV, AntennaGuard, band_of,  # noqa: E402
                           check_antenna)


# --------------------------------------------------------------------------- #
# The rule
# --------------------------------------------------------------------------- #

def test_unset_refuses_every_dial(monkeypatch):
    monkeypatch.delenv(ANTENNA_ENV, raising=False)
    for dial in (21_080_000, 14_118_000, 28_130_000, 7_055_000):
        problems = check_antenna(dial)
        assert problems and ANTENNA_ENV in problems[0]


def test_empty_counts_as_unset(monkeypatch):
    monkeypatch.setenv(ANTENNA_ENV, "   ")
    assert check_antenna(21_080_000)


def test_one_band_admits_only_that_band(monkeypatch):
    monkeypatch.setenv(ANTENNA_ENV, "15m")
    assert check_antenna(21_080_000) == []
    assert check_antenna(21_449_999) == []
    # the incident: a 15 m whip keyed on 10 m (28.130 SWR tone, 28.074 FT8)
    assert check_antenna(28_130_000)
    assert check_antenna(28_074_000)
    assert check_antenna(14_118_000)
    assert check_antenna(21_450_000), "the band's upper edge is exclusive"


def test_setting_is_case_and_space_insensitive(monkeypatch):
    monkeypatch.setenv(ANTENNA_ENV, " 15M ")
    assert check_antenna(21_080_000) == []


def test_unknown_setting_is_refused_not_guessed(monkeypatch):
    for bad in ("15", "15 m", "hf", "all", "yes", "10m,6m"):
        monkeypatch.setenv(ANTENNA_ENV, bad)
        assert check_antenna(21_080_000), bad


def test_multiband_and_dummy_admit_any_band_but_not_off_band(monkeypatch):
    for s in ("multiband", "dummy"):
        monkeypatch.setenv(ANTENNA_ENV, s)
        for dial in (7_055_000, 14_118_000, 21_080_000, 28_130_000, 50_330_000):
            assert check_antenna(dial) == [], (s, dial)
        assert check_antenna(12_000_000), f"{s}: 12 MHz is on no amateur band"


def test_band_table():
    assert band_of(21_080_000) == "15m"
    assert band_of(28_074_000) == "10m"
    assert band_of(50_330_000) == "6m"
    assert band_of(12_000_000) is None


# --------------------------------------------------------------------------- #
# multiband: tune on band change
# --------------------------------------------------------------------------- #

class _TuneRig:
    def __init__(self, fail: bool = False):
        self.tunes: list[str] = []
        self.fail = fail

    def tune(self):
        if self.fail:
            raise RuntimeError("RPRT -11")
        self.tunes.append("tune")


def test_multiband_tunes_once_per_band_and_again_on_change(monkeypatch):
    monkeypatch.setenv(ANTENNA_ENV, "multiband")
    g, rig = AntennaGuard(), _TuneRig()
    g.before_key(rig, 21_080_000)
    g.before_key(rig, 21_130_000)          # same band: no second tune
    assert g.tunes == 1
    g.before_key(rig, 28_130_000)          # band change: tune again
    g.before_key(rig, 21_080_000)          # and back
    assert g.tunes == 3 and len(rig.tunes) == 3


def test_multiband_refuses_when_the_tune_fails_or_cannot_run(monkeypatch):
    monkeypatch.setenv(ANTENNA_ENV, "multiband")
    with pytest.raises(RuntimeError, match="tune"):
        AntennaGuard().before_key(_TuneRig(fail=True), 21_080_000)
    with pytest.raises(RuntimeError, match="cannot tune"):
        AntennaGuard().before_key(object(), 21_080_000)
    g = AntennaGuard()
    with pytest.raises(RuntimeError):
        g.before_key(_TuneRig(fail=True), 21_080_000)
    assert g.tuned_band is None, "a failed tune must not mark the band as tuned"


def test_single_band_and_dummy_never_tune(monkeypatch):
    for s, dial in (("15m", 21_080_000), ("dummy", 28_130_000)):
        monkeypatch.setenv(ANTENNA_ENV, s)
        rig = _TuneRig()
        AntennaGuard().before_key(rig, dial)
        assert rig.tunes == []


# --------------------------------------------------------------------------- #
# The sounding harness (and ft8_probe, which keys through it)
# --------------------------------------------------------------------------- #

class _FakeRig:
    """Records every CAT call; reads back exactly what was set."""

    def __init__(self, dial=21_080_000):
        self.calls: list[tuple] = []
        self._dial = dial
        self._mode = "PKTUSB"

    def set_frequency(self, hz):
        self.calls.append(("F", hz))
        self._dial = int(hz)

    def set_mode(self, mode, passband=None):
        self.calls.append(("M", mode))
        self._mode = mode

    def get_frequency(self):
        return self._dial

    def get_mode(self):
        return self._mode

    def ptt(self, on):
        self.calls.append(("T", on))

    def tune(self):
        self.calls.append(("TUNE",))


class _Dev:
    def play(self, audio, fs):
        pass


def test_harness_refuses_before_commanding_the_dial(monkeypatch):
    import run_active_sounding as ras
    monkeypatch.setattr(ras, "ANTENNA_GUARD", AntennaGuard())
    monkeypatch.setenv(ANTENNA_ENV, "15m")
    rig = _FakeRig()
    with pytest.raises(RuntimeError, match="antenna interlock"):
        ras.tune_and_verify(rig, 28_130_000, 3000.0)
    assert rig.calls == [], "the rig must not even be retuned to a band its antenna is not for"


def test_harness_refuses_when_unset(monkeypatch):
    import run_active_sounding as ras
    monkeypatch.setattr(ras, "ANTENNA_GUARD", AntennaGuard())
    monkeypatch.delenv(ANTENNA_ENV, raising=False)
    rig = _FakeRig()
    with pytest.raises(RuntimeError, match=ANTENNA_ENV):
        ras.tune_and_verify(rig, 21_080_000, 3000.0)
    assert rig.calls == []


def test_harness_checks_the_read_back_dial_too(monkeypatch):
    """A rig that lands somewhere other than asked is caught by the dial tolerance first;
    this pins that the antenna check also runs on the read-back value on the happy path."""
    import run_active_sounding as ras
    g = AntennaGuard()
    seen = []
    orig = g.before_tune
    g.before_tune = lambda d: (seen.append(d), orig(d))[1]
    monkeypatch.setattr(ras, "ANTENNA_GUARD", g)
    monkeypatch.setenv(ANTENNA_ENV, "15m")
    ras.tune_and_verify(_FakeRig(), 21_080_000, 3000.0)
    assert len(seen) == 2 and seen[1] == 21_080_000


def test_harness_multiband_tunes_before_the_first_key_down_on_each_band(monkeypatch):
    import run_active_sounding as ras
    monkeypatch.setattr(ras, "ANTENNA_GUARD", AntennaGuard())
    monkeypatch.setenv(ANTENNA_ENV, "multiband")
    rig = _FakeRig(dial=21_080_000)
    audio = np.zeros(10)
    ras._key_and_play(rig, _Dev(), audio, fs=8000.0)
    ras._key_and_play(rig, _Dev(), audio, fs=8000.0)
    rig._dial = 28_130_000
    ras._key_and_play(rig, _Dev(), audio, fs=8000.0)
    order = [c[0] for c in rig.calls]
    assert order.count("TUNE") == 2
    assert order[0] == "TUNE", "the tune precedes the first key-down"
    assert order.index("TUNE", 1) < len(order) - 2, "retuned before the key-down on the new band"


def test_harness_multiband_failed_tune_keys_nothing(monkeypatch):
    import run_active_sounding as ras
    monkeypatch.setattr(ras, "ANTENNA_GUARD", AntennaGuard())
    monkeypatch.setenv(ANTENNA_ENV, "multiband")

    class NoTuner(_FakeRig):
        def tune(self):
            raise RuntimeError("RPRT -11")

    rig = NoTuner()
    with pytest.raises(RuntimeError, match="tune"):
        ras._key_and_play(rig, _Dev(), np.zeros(10), fs=8000.0)
    assert ("T", True) not in rig.calls


# --------------------------------------------------------------------------- #
# Every maintained keying path references the interlock
# --------------------------------------------------------------------------- #

#: Maintained modules that key a rig and must reference the interlock.
GUARDED = [
    "scripts/run_active_sounding.py",           # also carries ft8_probe's keying
    "scripts/stations/station_v0_03.py",
    "scripts/bench/two_station_bench/bench_rigs.py",
]

#: Keying modules that predated the 2026-09-21 band-plan interlock and keyed with neither it
#: nor the antenna check. All RETIRED 2026-09-28 (owner: "retire if legacy ... so our agents
#: don't latch on old code") -- deleted, recoverable from git (see
#: docs/reference/station_versions.md "Retired 2026-09-28"). Kept empty on purpose: any
#: keying module without the interlock now fails `test_no_new_unguarded_keying_module`.
KNOWN_UNGUARDED: set[str] = set()


@pytest.mark.parametrize("path", GUARDED)
def test_maintained_keying_paths_reference_the_interlock(path):
    src = (ROOT / path).read_text()
    assert "radio.antenna" in src or "ANTENNA_GUARD" in src, path


def _keys(src: str) -> bool:
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name == "run_transaction":
                return True
            if name == "ptt" and node.args and isinstance(node.args[0], ast.Constant) \
                    and node.args[0].value is True:
                return True
    return False


def test_no_new_unguarded_keying_module():
    offenders = []
    for p in sorted((ROOT / "scripts").rglob("*.py")):
        rel = p.relative_to(ROOT).as_posix()
        if "/tests/" in rel or rel in KNOWN_UNGUARDED:
            continue
        src = p.read_text()
        if _keys(src) and "radio.antenna" not in src and "ANTENNA_GUARD" not in src \
                and "run_active_sounding" not in src:
            offenders.append(rel)
    # Sims drive `run_transaction` with fake rigs and key nothing.
    offenders = [o for o in offenders if o not in {"scripts/run_station_sim.py"}]
    assert offenders == [], f"keying modules with no antenna interlock: {offenders}"
