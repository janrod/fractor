"""The bench tone check's SNR reader (``scripts/bench/tone_snr4k.py``) against synthesised captures.

The synthesis puts a tone at a known SNR (dB in 4 kHz, white noise of known density) and a steady spur at
1472 Hz, the IC-7300's, at -15 dB@4k: the case that made the old finder read nan on 2026-12-13's bench.
Numerical: the reading against the synthesised SNR.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

_PATH = Path(__file__).resolve().parents[1] / "bench" / "tone_snr4k.py"
_spec = importlib.util.spec_from_file_location("tone_snr4k", _PATH)
ts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ts)


@pytest.mark.parametrize("snr_db", [-18.0, -15.0, -12.0, -6.0, 0.0, 10.0])
def test_reads_the_synthesised_snr_with_the_spur_present(snr_db):
    """Median of 5 seeds within 1 dB of the synthesised SNR, every seed within 2 dB, the tone's bin found."""
    reads = []
    for seed in range(1, 6):
        hz, snr, _ = ts.snr4k(ts.synth(snr_db, seed=seed))
        assert abs(hz - 1490.0) <= 2.0, (seed, hz)
        reads.append(snr)
    reads = np.array(reads)
    assert abs(np.median(reads) - snr_db) <= 1.0, reads
    assert np.all(np.abs(reads - snr_db) <= 2.0), reads


def test_a_strong_spur_is_not_read_as_the_tone():
    """A spur 10 dB above the tone (-5 against -15 dB@4k) never rises, so the tone is still the reading."""
    hz, snr, _ = ts.snr4k(ts.synth(-15.0, spur_db=-5.0, seed=3))
    assert abs(hz - 1490.0) <= 2.0
    assert abs(snr - -15.0) <= 2.0


def test_no_tone_in_noise_alone():
    """Noise and the spur with no key-down: nan on every seed (the detector's false-alarm guard)."""
    for seed in range(1, 21):
        x = ts.synth(-100.0, seed=seed)                  # tone 100 dB under: absent
        hz, snr, span = ts.snr4k(x)
        assert np.isnan(snr) and np.isnan(hz) and np.isnan(span[0]), (seed, hz, snr)


def test_the_key_down_span_is_found():
    """The 2 s key-down at 5 s reads within one 0.5 s block at each end."""
    _, _, (t0, t1) = ts.snr4k(ts.synth(-12.0, t0=5.0, dur=2.0, seed=2))
    assert abs(t0 - 5.0) <= 0.5 and abs(t1 - 7.0) <= 0.5, (t0, t1)


def test_a_short_capture_reads_nan():
    """Under six blocks (3 s) there is no off-key reference: nan, not a number."""
    assert np.isnan(ts.snr4k(ts.synth(0.0, t0=0.5, dur=1.0, seconds=2.0))[1])
