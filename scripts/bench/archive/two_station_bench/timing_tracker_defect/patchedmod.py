"""Load the scratch copy otalink_patched.py AS modem.otalink (sys.modules injection) so the exact
proposed diff -- not the monkeypatch -- is what the tests and re-decodes exercise. Import this
first (pytest: -p patchedmod)."""
import importlib.util, os, sys
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
import modem  # the package, so relative imports inside otalink resolve
_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "otalink_patched.py")
_spec = importlib.util.spec_from_file_location("modem.otalink", _p)
_mod = importlib.util.module_from_spec(_spec)
sys.modules["modem.otalink"] = _mod
_spec.loader.exec_module(_mod)
modem.otalink = _mod
assert hasattr(_mod.OTALinkConfig, "track_slope_t_min")
