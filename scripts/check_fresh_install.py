#!/usr/bin/env python3
"""Fresh-clone install check, run on this laptop (BACKLOG T-ci; owner 2026-10-17: no hosted CI).

What a new operator does (README "Quickstart"), from the committed tree into a throwaway venv, then
the deployable on its mock loopback. The full suite cannot see this class of defect: it runs in the
dev venv, where a runtime dependency missing from `requirements.txt` is still installed. That is the
`sounddevice` defect that failed every long hosted-CI run from 2026-09-30 to 10-06 (fixed 2026-10-16,
O-pkg).

It installs `HEAD` (`git archive`), as a clone would, so uncommitted edits are not in it. It passes
when every step exits 0:
0. every file in the tree compiles under the interpreter checked (`--python python3.11` checks the floor);
1. a new venv and `pip install -r requirements.txt`; every runtime requirement imports;
2. `station_v0_03.py --dry-run` prints `WIRING OK`;
3. `pip install --no-deps -e .`, then the packages import from outside the checkout and resolve to it.

With `--installer` it runs the operator's install instead (O10, `prd_alpha_operator_ui_and_installer.md` F1):
`./install.sh --no-system --yes --doctor-no-hardware` in a fresh extract of `HEAD`, which builds `./.venv`
from the lock and ends on `fractor doctor`, then `./fractor doctor --no-hardware` once more on its own.

    python scripts/check_fresh_install.py                    # this interpreter
    python scripts/check_fresh_install.py --python python3.11
    python scripts/check_fresh_install.py --installer        # ./install.sh + fractor doctor
"""
from __future__ import annotations

import argparse
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent

# Each runtime requirement and the module it installs. The check imports all of them, so a requirement
# dropped from requirements.txt fails the fresh install; scripts/tests/test_check_fresh_install.py
# holds this table equal to requirements.txt, so neither side changes alone.
IMPORTS = {
    "numpy": "numpy",
    "scipy": "scipy",
    "matplotlib": "matplotlib",
    "pytest": "pytest",
    "sounddevice": "sounddevice",
    "pyserial": "serial",
    "nicegui": "nicegui",
}
PACKAGES = ("arq.frame", "modem.otalink", "radio.band_plan", "fec", "channel_sim", "net")


def requirements(path: Path = _REPO / "requirements.txt") -> list[str]:
    """The distribution names in a requirements file, without versions, comments or `-r` lines."""
    names = []
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line and not line.startswith("-"):
            names.append(re.split(r"[<>=!~\[; ]", line, maxsplit=1)[0].lower())
    return names


def _run(name: str, argv: list[str], cwd: Path, env: dict, expect: str | None = None) -> bool:
    print(f"  {name} ...", end=" ", flush=True)
    p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=1800)
    ok = p.returncode == 0 and (expect is None or expect in p.stdout)
    print("ok" if ok else f"FAILED (exit {p.returncode})")
    if not ok:
        sys.stdout.write((p.stdout + p.stderr)[-3000:] + "\n")
    return ok


def _extract_head(dest: Path) -> str:
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=_REPO, capture_output=True,
                          text=True, check=True).stdout.strip()
    tar = subprocess.run(["git", "archive", "--format=tar", "HEAD"], cwd=_REPO, capture_output=True,
                         check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        # `filter=` arrived in 3.11.4; Debian 12 ships 3.11.2 (the Pi 5, 2026-11-22), inside the
        # 3.11 floor. The archive is this repo's own HEAD, so the unfiltered extract is safe there.
        if hasattr(tarfile, "data_filter"):
            t.extractall(dest, filter="data")
        else:
            t.extractall(dest)
    return head


def check_installer(python: str) -> bool:
    """The operator's path: the installer from a clone, then the doctor it ends on (F1)."""
    env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
           "FRACTOR_PYTHON": python, "FRACTOR_DATA_DIR": ""}
    for k in ("PYTHONPATH", "VIRTUAL_ENV", "FRACTOR_CALLSIGN", "FRACTOR_ANTENNA_BAND"):
        env.pop(k, None)
    with tempfile.TemporaryDirectory(prefix="fractor-installer-") as tmp:
        src = Path(tmp) / "fractor"
        head = _extract_head(src)
        print(f"installer of {head} with {python}, in {tmp}")
        env["FRACTOR_DATA_DIR"] = str(Path(tmp) / "data")
        steps = [
            ("./install.sh --no-system --yes --doctor-no-hardware",
             ["bash", "install.sh", "--no-system", "--yes", "--doctor-no-hardware"], src, "fractor ui"),
            ("./fractor doctor --no-hardware", ["./fractor", "doctor", "--no-hardware"], src, "install OK"),
            ("./fractor version", ["./fractor", "version"], src, "frame"),
        ]
        for name, argv, cwd, expect in steps:
            if not _run(name, argv, cwd, env, expect):
                log = src / "install.log"
                if log.exists():
                    sys.stdout.write(log.read_text()[-3000:] + "\n")
                print("installer FAILS")
                return False
    print("installer PASSES")
    return True


def check(python: str) -> bool:
    env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    env.pop("PYTHONPATH", None)
    env.pop("VIRTUAL_ENV", None)
    with tempfile.TemporaryDirectory(prefix="fractor-install-") as tmp:
        tmp = Path(tmp)
        src, venv = tmp / "fractor", tmp / "venv"
        head = _extract_head(src)
        print(f"fresh install of {head} with {python}, in {tmp}")
        vpy = str(venv / "bin" / "python")
        mods = ", ".join(IMPORTS.values())
        pkg_check = (f"import {', '.join(PACKAGES)}, arq; from pathlib import Path; "
                     f"assert Path(arq.__file__).resolve().is_relative_to(Path({str(src)!r}).resolve())")
        steps = [
            # Every file parses under this interpreter: a newer-grammar f-string in one test failed the
            # suite's collection on Python 3.11 (2026-10-23), which the import steps below cannot see.
            ("every file compiles", [python, "-m", "compileall", "-q", "-x", r"/\.venv/", str(src)],
             tmp, None),
            ("venv", [python, "-m", "venv", str(venv)], tmp, None),
            ("pip install -r requirements.txt", [vpy, "-m", "pip", "install", "-q", "-r",
                                                 str(src / "requirements.txt")], tmp, None),
            (f"import {mods}", [vpy, "-c", f"import {mods}"], tmp, None),
            ("station dry-run prints WIRING OK", [vpy, "scripts/stations/station_v0_03.py", "--dry-run"],
             src, "WIRING OK"),
            ("pip install --no-deps -e .", [vpy, "-m", "pip", "install", "-q", "--no-deps", "-e", str(src)],
             tmp, None),
            ("packages import from outside the checkout", [vpy, "-c", pkg_check], tmp, None),
        ]
        for name, argv, cwd, expect in steps:
            if not _run(name, argv, cwd, env, expect):
                print("fresh install FAILS")
                return False
    print("fresh install PASSES")
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--python", default=sys.executable, help="the interpreter to build the venv from")
    ap.add_argument("--installer", action="store_true",
                    help="run ./install.sh and fractor doctor instead of the README's pip steps")
    args = ap.parse_args(argv)
    return 0 if (check_installer(args.python) if args.installer else check(args.python)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
