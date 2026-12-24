"""A model number the installed Hamlib gives to another radio is refused before rigctld starts (A6, 2026-12-14).

Ubuntu 26.04's Hamlib 4.6.5 lists model 1051 as the Guohe Q900; 4.7.0 made 1051 the FTX-1. rigctld -m 1051 on 4.6.5
starts without complaint, so "Unknown rig num" never names the cure, and the FTX-1F would be driven by the Q900's backend.
"""
import os
import stat

import pytest

import radio.hardware as hw
from radio.hardware import HamlibRig, HamlibTooOld, RigError


def _fake_rigctld(tmp_path, version_line: str):
    """A rigctld that only answers --version; any other launch records itself and exits."""
    p = tmp_path / "rigctld"
    p.write_text("#!/bin/sh\n"
                 f'if [ "$1" = "--version" ]; then echo "{version_line}"; exit 0; fi\n'
                 f'echo launched >> "{tmp_path}/launches"; exit 1\n')
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


@pytest.fixture(autouse=True)
def _fresh_version_cache(monkeypatch):
    monkeypatch.setattr(hw, "_HAMLIB_VERSIONS", {})


def test_the_ftx1_on_hamlib_4_6_5_is_refused_before_anything_launches(tmp_path):
    r = HamlibRig(model="1051", device="/dev/null")
    r.rigctld = _fake_rigctld(tmp_path, "rigctld Hamlib 4.6.5 2025-09-05T19:49:48Z SHA=8a6bd5 64-bit")
    with pytest.raises(RigError, match=r"needs Hamlib 4\.7 or later; the installed rigctld is Hamlib 4\.6\.5"):
        r.start()
    assert not os.path.exists(tmp_path / "launches")
    assert r._proc is None


def test_the_ftx1_on_hamlib_4_7_passes_the_check(tmp_path):
    r = HamlibRig(model="1051", device="/dev/null")
    r.rigctld = _fake_rigctld(tmp_path, "rigctld Hamlib 4.7.2 2026-06-21T13:07:37Z SHA=40f63488f 64-bit")
    r._check_hamlib_has_model()                       # no raise


def test_other_models_and_an_unreadable_version_are_not_checked(tmp_path):
    r = HamlibRig(model="3073", device="/dev/null")
    r.rigctld = _fake_rigctld(tmp_path, "rigctld Hamlib 4.6.5")
    r._check_hamlib_has_model()                       # the IC-7300 is 3073 in both
    r2 = HamlibRig(model="1051", device="/dev/null")
    r2.rigctld = _fake_rigctld(tmp_path, "rigctld: something else")
    r2._check_hamlib_has_model()                      # unreadable proceeds


def test_a_hamlib_with_no_such_model_is_refused_in_words_true_there(tmp_path):
    """Ubuntu 24.04's 4.5.5 has no model 1051 at all (A6 on linux-box, 2026-12-16): the refusal must not say it has another."""
    r = HamlibRig(model="1051", device="/dev/null")
    r.rigctld = _fake_rigctld(tmp_path, "rigctld Hamlib 4.5.5 Apr 05 11:43:08Z 2023 SHA=6eecd3")
    with pytest.raises(HamlibTooOld, match=r"Hamlib 4\.5\.5, which has another radio or none at model 1051") as ei:
        r.start()
    assert isinstance(ei.value, RigError)             # every existing RigError handler still catches it
    assert not os.path.exists(tmp_path / "launches")


def test_the_station_refuses_an_old_hamlib_in_one_line_with_exit_2(tmp_path):
    """On linux-box (Ubuntu 24.04, Hamlib 4.5.5, 2026-12-16) the packaged station reached the operator with a 24-line
    traceback and exit 1. A start refusal is one ``*** REFUSED`` line and exit 2, which the console shows as the
    station's own reason; rigctld is never launched."""
    import subprocess
    import sys
    from pathlib import Path
    _fake_rigctld(tmp_path, "rigctld Hamlib 4.5.5 Apr 05 11:43:08Z 2023 SHA=6eecd3")
    (tmp_path / "s.env").write_text("FRACTOR_JURISDICTION=JA\nFRACTOR_ANTENNA_BAND=dummy\n")
    repo = Path(__file__).resolve().parents[2]
    env = {k: v for k, v in os.environ.items() if not k.startswith("FRACTOR_")}
    env.update(PATH=f"{tmp_path}{os.pathsep}{env.get('PATH', '')}", FRACTOR_ENV=str(tmp_path / "s.env"),
               HOME=str(tmp_path), XDG_DATA_HOME=str(tmp_path))
    p = subprocess.run([sys.executable, str(repo / "scripts/stations/station_v0_03.py"), "--role", "responder",
                        "--callsign", "JA1CALL", "--rig-model", "1051", "--rig-port", os.devnull, "--session-id", "1"],
                       capture_output=True, text=True, env=env, cwd=tmp_path, timeout=120)
    assert p.returncode == 2, p.stdout + p.stderr
    assert "Traceback" not in p.stdout + p.stderr
    assert "*** REFUSED: rig model 1051 needs Hamlib 4.7 or later" in p.stderr
    assert not os.path.exists(tmp_path / "launches")
