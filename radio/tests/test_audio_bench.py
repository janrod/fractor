"""The audio-layer bench dry-run drives its full staged logic through a mock cable."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np

_spec = importlib.util.spec_from_file_location(
    "run_audio_bench",
    Path(__file__).resolve().parent.parent.parent / "scripts" / "run_audio_bench.py")
bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench)


def test_dry_run_all_stages_pass():
    # The mock cable is a clean, in-spec path -> every stage should pass, exit 0.
    assert bench.main(["--dry-run"]) == 0


def test_level_ramp_stops_on_clipping():
    # A hot output (high attenuation factor) drives the far-end input to the ADC rail at
    # high drive; the ramp must detect the clipping and stop instead of pushing higher.
    play_record, _ = bench._mock_transports(atten=4.0, clip_at=1.0)
    amp = bench.stage_level_ramp(play_record, 1500.0)
    assert amp is not None and amp < 0.5  # halted before the top of the ramp


def test_clock_offset_stage_recovers_injected_ppm(capsys):
    play_record, _ = bench._mock_transports(ppm=250.0)
    ok = bench.stage_clock_offset(play_record, 0.3, 1500.0, seconds=5.0)
    out = capsys.readouterr().out
    assert ok  # within +-1500 ppm
    assert "+250" in out or "+249" in out or "+251" in out


def test_noise_floor_flags_a_hot_input():
    # A loud "silence" recording (hum/ground loop) must not pass the quiet check.
    def record_silence(a_to_b, seconds):
        return 0.1 * np.random.default_rng(0).standard_normal(int(seconds * bench.FS))
    assert bench.stage_noise_floor(record_silence) is False
