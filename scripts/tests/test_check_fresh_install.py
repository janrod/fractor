"""The fresh-install check keeps pace with requirements.txt (BACKLOG T-ci)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent.parent / "check_fresh_install.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_fresh_install", _SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_import_table_matches_requirements_txt():
    """Every runtime requirement is imported by the check, and nothing it imports was dropped."""
    m = _load()
    reqs = set(m.requirements())
    assert reqs - set(m.IMPORTS) == set(), "requirements.txt gained a package; add it to IMPORTS"
    assert set(m.IMPORTS) - reqs == set(), "IMPORTS names a package requirements.txt no longer installs"


def test_requirements_parser_drops_versions_comments_and_includes(tmp_path):
    m = _load()
    f = tmp_path / "r.txt"
    f.write_text("# comment\n-r other.txt\nnumpy>=1.26\nPySerial >= 3.5  # serial PTT\n\nscipy\n")
    assert m.requirements(f) == ["numpy", "pyserial", "scipy"]
