"""What the installed Hamlib's Dummy rig (model 1) can do, for tests that drive it through rigctld.

Hamlib 4.5.4's Dummy has no CAT PTT: ``set_ptt`` returns "Invalid parameter" and ``get_ptt`` "Feature
not available", with or without ``-P RIG``. That is Debian 12's and Raspberry Pi OS (bookworm)'s
Hamlib; 4.7.2 (Homebrew) keys it. Found running the suite on Linux, 2026-10-23 (T-ci). A test that
needs the Dummy to key skips there with the reason named, rather than failing on the rig model.
"""
from __future__ import annotations

import functools
import shutil
import subprocess

import pytest


@functools.cache
def dummy_has_cat_ptt() -> bool:
    if shutil.which("rigctl") is None:
        return False
    try:
        p = subprocess.run(["rigctl", "-m", "1", "T", "1"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    out = (p.stdout + p.stderr).lower()
    return p.returncode == 0 and "invalid parameter" not in out and "error" not in out


needs_dummy_ptt = pytest.mark.skipif(
    shutil.which("rigctld") is None or not dummy_has_cat_ptt(),
    reason="this Hamlib's Dummy rig has no CAT PTT (4.5.x; 4.7 keys it)")
