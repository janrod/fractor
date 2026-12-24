"""Guard test for the HackRF OTA validation script (scripts/run_hackrf_ota_validation)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "run_hackrf_ota_validation",
    Path(__file__).resolve().parent.parent.parent / "scripts" / "run_hackrf_ota_validation.py",
)
ota = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ota)


def test_main_passes_at_comfortable_snr():
    # Robust rung 4 floors near -12 dB@4k; at -6 dB one frame must decode over the RF path.
    assert ota.main(["--rung", "4", "--snr4k", "-6", "-n", "1"]) == 0
