"""The validation table must not repeat the three ways its hand-built ancestor lied.

On 2026-09-23 the on-air validation table was rebuilt by grepping saved logs. It got
three things wrong, and each is pinned here against the generator that replaced it:

1. a rung whose proving session was not among the logs to hand showed **zero decodes**;
2. receivers that captured nothing were invisible, so roster attrition was unmeasurable;
3. ``snr4k_inburst_db`` was read off failed blocks, where it reports the BAND rather than
   this station -- which would make a rung's "deepest decode" an artefact of the noise.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO / "scripts" / "validation_table.py"


def _session(root: Path, name: str, receivers: list[dict]) -> None:
    d = root / name
    d.mkdir(parents=True)
    (d / "decodes.json").write_text(json.dumps({
        "session": name, "freq_hz": 21080000.0, "receivers": receivers,
        "summary": {},
    }))


def _block(rung, *, bit_exact, snr, status=None):
    return {
        "rung": rung,
        "status": status or ("decoded" if bit_exact else "no_decode"),
        "bit_exact": bit_exact,
        "repeat_index": 0 if bit_exact else None,
        "snr4k_inburst_db": snr,
        "drive": 1.0, "repeats": 1, "airtime_s": 14.6,
        "utc_key_on": "2026-09-23T11:49:53.235+00:00", "watts_mean": 47.7,
    }


def _run(root: Path) -> str:
    out = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root)],
        capture_output=True, text=True, cwd=str(REPO),
    )
    assert out.returncode == 0, out.stderr
    return out.stdout


def test_a_rung_proven_in_one_session_is_not_reported_as_zero(tmp_path):
    """The original defect: the proving session was simply absent from the scan."""
    _session(tmp_path, "20260921T052017Z", [
        {"receiver": "halfmoonbay", "capture": "a.wav", "capture_s": 300.0,
         "blocks": [_block(18, bit_exact=True, snr=-19.5)]},
    ])
    _session(tmp_path, "20260923T114847Z", [
        {"receiver": "portugal", "capture": "b.wav", "capture_s": 261.0,
         "blocks": [_block(18, bit_exact=False, snr=-24.4)]},
    ])
    text = _run(tmp_path)
    row = next(line for line in text.splitlines() if line.startswith("6 "))
    assert "1/2" in row, row
    assert "18" not in text.split("never decoded on air:")[1] if "never decoded" in text else True


def test_the_deepest_decode_ignores_failed_blocks_because_they_read_the_band(tmp_path):
    """A failed block's snr4k_inburst is the BAND. Letting it set 'deepest' would
    manufacture a record out of noise -- here a -40 dB failure must not beat a -12 decode."""
    _session(tmp_path, "20260923T000000Z", [
        {"receiver": "daegu", "capture": "a.wav", "capture_s": 300.0,
         "blocks": [_block(16, bit_exact=True, snr=-12.0),
                    _block(16, bit_exact=False, snr=-40.0)]},
    ])
    text = _run(tmp_path)
    row = next(line for line in text.splitlines() if line.startswith("4 "))
    assert "-12.0" in row, row
    assert "-40.0" not in row, row


def test_a_receiver_that_captured_nothing_is_counted_as_attrition_not_as_a_failed_rung(tmp_path):
    """Half of any KiwiSDR roster fails. A receiver that wrote nothing is evidence about
    the roster; charging it to the rung would understate every rung's decode rate."""
    _session(tmp_path, "20260923T114847Z", [
        {"receiver": "portugal", "capture": "a.wav", "capture_s": 261.0,
         "blocks": [_block(16, bit_exact=True, snr=-11.5)]},
        {"receiver": "uk_9665km", "capture": None, "capture_s": 0.0,
         "blocks": [_block(16, bit_exact=False, snr=None, status="no_capture")]},
    ])
    text = _run(tmp_path)
    row = next(line for line in text.splitlines() if line.startswith("4 "))
    assert "1/1" in row, f"the no-capture receiver was charged to the rung: {row}"
    assert "1/2" in text and "captured nothing" in text, text


def test_a_block_outside_the_recording_is_not_a_rung_failure(tmp_path):
    """A recorder that stopped early did not test the rung."""
    _session(tmp_path, "20260923T114847Z", [
        {"receiver": "wessex", "capture": "a.wav", "capture_s": 86.0,
         "blocks": [_block(18, bit_exact=False, snr=None,
                           status="window_outside_recording")]},
    ])
    text = _run(tmp_path)
    assert "1 blocks fell outside a recording" in text, text
    assert not any(line.startswith("6 ") for line in text.splitlines()), text


def test_markdown_and_text_agree_on_the_decode_counts(tmp_path):
    _session(tmp_path, "20260923T114847Z", [
        {"receiver": "daegu", "capture": "a.wav", "capture_s": 300.0,
         "blocks": [_block(19, bit_exact=True, snr=-10.2),
                    _block(19, bit_exact=False, snr=-19.0)]},
    ])
    plain = _run(tmp_path)
    md = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "--markdown"],
        capture_output=True, text=True, cwd=str(REPO),
    ).stdout
    assert "1/2" in plain and "1/2" in md


def test_an_empty_tree_fails_loudly_rather_than_printing_an_empty_table(tmp_path):
    """A table of no evidence that looks like a table of zero decodes is the worst
    outcome -- it reads as 'nothing works' instead of 'nothing was measured'."""
    out = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path)],
        capture_output=True, text=True, cwd=str(REPO),
    )
    assert out.returncode != 0
    assert "decode_sounding_session" in out.stderr


def test_frames_are_counted_beside_blocks_and_legacy_blocks_are_not_guessed(tmp_path):
    """The 2026-09-27 defect: one acquisition per block hid every other frame. A block with
    3 frames of which 2 decoded is ONE decoded block and 2/3 frames -- and a decodes.json
    written before per-frame scoring must leave the frame column blank, not assume 1/1."""
    b = _block(16, bit_exact=True, snr=-12.0)
    b.update(repeats=3, frames_total=3, frames_decoded=[0, 2])
    miss = _block(16, bit_exact=False, snr=-20.0)
    miss.update(repeats=3, frames_total=3, frames_decoded=[])
    _session(tmp_path, "20260927T000000Z", [
        {"receiver": "taiwan", "capture": "a.wav", "capture_s": 300.0, "blocks": [b, miss]},
        {"receiver": "daegu", "capture": "b.wav", "capture_s": 300.0,
         "blocks": [dict(miss)]},
    ])
    _session(tmp_path, "20260923T000000Z", [
        {"receiver": "daegu", "capture": "c.wav", "capture_s": 300.0,
         "blocks": [_block(19, bit_exact=True, snr=-10.2)]},
    ])
    text = _run(tmp_path)
    row16 = next(line for line in text.splitlines() if line.startswith("4 "))
    assert "1/3" in row16 and "2/9" in row16 and "1/2" in row16, row16
    row19 = next(line for line in text.splitlines() if line.startswith("7 "))
    assert "1/1" in row19 and "--" in row19, row19
    assert "before per-frame scoring" in text, text
