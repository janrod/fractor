"""M0, the installer and the `fractor` command (`prd_alpha_operator_ui_and_installer.md` §5, F1).

None of these touch a sound card, a serial port or a rig, and none runs the installer itself: the
fresh-install leg of `scripts/check_fresh_install.py` does that from `git archive HEAD`. These pin the
pieces the installer and the doctor stand on, so a rename on main breaks a test here first.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

GUI = Path(__file__).resolve().parents[1]
REPO = GUI.parents[1]
sys.path.insert(0, str(GUI))
sys.path.insert(0, str(REPO))

import doctor  # noqa: E402
import version  # noqa: E402


def _requirement_names(text: str) -> set[str]:
    names = set()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith(("-", "--")):
            continue
        names.add(re.split(r"[<>=!~;\[ ]", line, maxsplit=1)[0].lower().replace("_", "-"))
    return names


# --------------------------------------------------------------------------- requirements
def test_the_ui_is_a_runtime_requirement_of_the_one_install():
    """§8.4: one install carries the UI; pyproject and requirements.txt name the same runtime set."""
    req = _requirement_names((REPO / "requirements.txt").read_text())
    assert "nicegui" in req
    import tomllib
    deps = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["dependencies"]
    runtime = {re.split(r"[<>=!~; ]", d, maxsplit=1)[0].lower() for d in deps}
    assert runtime <= req, f"pyproject runtime deps missing from requirements.txt: {runtime - req}"


def test_the_lock_pins_every_requirement_with_hashes():
    """The installer installs the lock when present, so it must cover requirements.txt, hash every
    pin (pip then runs in require-hashes mode), and resolve for the 3.11 floor."""
    lock = (REPO / "requirements.lock").read_text()
    pinned = {m.group(1).lower().replace("_", "-")
              for m in re.finditer(r"^([A-Za-z0-9_.\-]+)==", lock, re.M)}
    missing = _requirement_names((REPO / "requirements.txt").read_text()) - pinned
    assert not missing, f"re-run the compile command at the top of requirements.lock: {missing}"
    blocks = re.split(r"\n(?=[A-Za-z0-9])", lock.split("\n", 2)[2])
    assert all("--hash=sha256:" in b for b in blocks if "==" in b)
    assert "--python-version 3.11" in lock.splitlines()[1]


# --------------------------------------------------------------------------- install.sh
def test_install_script_names_files_that_exist():
    text = (REPO / "install.sh").read_text()
    for name in ("requirements.txt", "requirements.lock", ".env.example", "fractor"):
        assert name in text and (REPO / name).exists(), name
    assert "requirements-station" not in text


def test_install_script_never_overwrites_an_env():
    text = (REPO / "install.sh").read_text()
    assert re.search(r'if \[ ! -f \.env \]; then\s+cp \.env\.example \.env', text)


def test_install_script_passes_bash_syntax_check():
    assert subprocess.run(["bash", "-n", str(REPO / "install.sh")]).returncode == 0


# --------------------------------------------------------------------------- fractor
def _fractor(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(REPO / "scripts" / "fractor.py"), *args],
                          capture_output=True, text=True, timeout=60, cwd=str(REPO))


def test_fractor_help_lists_every_subcommand():
    out = _fractor("--help").stdout
    for cmd in ("ui", "doctor", "station", "tnc", "update", "version"):
        assert re.search(rf"^\s+fractor {cmd}\b", out, re.M), cmd


def test_fractor_unknown_command_exits_2():
    assert _fractor("fly").returncode == 2


def test_fractor_passthroughs_point_at_the_deployables():
    import fractor  # noqa: PLC0415
    assert fractor.STATION.is_file() and fractor.STATION.name == "station_v0_03.py"
    assert fractor.TNC.is_file() and fractor.TNC.name == "fractor_tnc.py"


def test_version_reads_each_number_from_its_one_home():
    s = version.summary()
    import tomllib
    assert s["fractor"] == tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["version"]
    from arq.frame import FRAME_VERSION
    assert s["frame"] == str(FRAME_VERSION)
    src = (REPO / "scripts" / "stations" / "station_v0_03.py").read_text()
    assert s["log"] == re.search(r"^LOG_SCHEMA_VERSION\s*=\s*(\d+)", src, re.M).group(1)
    assert s["station"] == re.search(r'^STATION_VERSION\s*=\s*"([^"]+)"', src, re.M).group(1)
    assert "unknown" not in version.line()


# --------------------------------------------------------------------------- doctor
def test_doctor_dry_run_argv_parses_on_the_station():
    """The doctor's proof is the station's own dry run; a flag deleted on main must fail here, not
    on an operator's first install."""
    import station_options_probe  # noqa: PLC0415
    parser = station_options_probe.station_parser()
    src = Path(doctor.__file__).read_text()
    flags = re.findall(r'"(--[a-z0-9-]+)"', src.split("def _dry_run", 1)[1].split("def run", 1)[0])
    known = {s for a in parser._actions for s in a.option_strings}
    assert set(flags) <= known, set(flags) - known


def test_doctor_report_fails_only_on_required_checks():
    ok = doctor.Check("a", True, "fine")
    warn = doctor.Check("b", False, "meh", required=False, fix="do x")
    bad = doctor.Check("c", False, "broken", fix="do y")
    assert "install OK" in doctor.report([ok, warn], color=False)
    text = doctor.report([ok, warn, bad], color=False)
    assert "1 required check(s) failed" in text and "→ do y" in text and "→ do x" in text


def test_doctor_without_hardware_or_dry_run_touches_no_device(monkeypatch):
    """`--no-hardware` is how the doctor runs beside a live station: no PortAudio, no serial."""
    def boom(*a, **k):
        raise AssertionError("touched hardware")
    monkeypatch.setattr(doctor, "_audio", boom)
    monkeypatch.setattr(doctor, "_serial", boom)
    checks = doctor.run(hardware=False, dry_run=False)
    names = {c.name for c in checks}
    assert {"version", "Python", "import nicegui", "callsign", "antenna declared"} <= names
