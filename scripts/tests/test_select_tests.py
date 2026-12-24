"""The blast-radius selector's import closure (`scripts/select_tests.py`)."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import select_tests as st  # noqa: E402


def test_a_relative_import_is_followed():
    """2026-12-06 (release-qualification rehearsal): relative imports were skipped, so a change to `channel_sim/awgn.py`
    (2m's label fix) never selected `modem/tests/test_excision_qam.py` (deleted 2026-12-07; `test_known_bits_phy.py`
    has the same shape), which reached it only through `channel_sim.profiles`'s `from .awgn import ...`; the full
    suite caught the moved bound instead."""
    c = st.closure("modem/tests/test_known_bits_phy.py")
    assert "channel_sim/profiles.py" in c and "channel_sim/awgn.py" in c


def test_a_package_init_resolves_its_relative_imports_against_itself():
    # channel_sim/__init__.py imports its own modules relatively (`from .profiles import ...`).
    assert "channel_sim/profiles.py" in st.edges("channel_sim/__init__.py")
