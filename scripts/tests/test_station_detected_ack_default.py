"""The detected ACK ships DEFAULT ON in the deployable (owner gate 2026-09-30).

`prd_ack_ir_2026-09-29.md`: shipped on `sim` (44 wins / 0 losses over 80 pairs, integrity
falsifier F1 silent) and `RF-bench` (faster in 6 of 8 pairings on the controlled weak path,
`weak_path_controlled_2026-09-30.md`). A false ACK suppresses covered chunks and never retires
them, so the default's worst case is airtime, not data. Pinned here against the station's own
parser: on unless disabled, and ``--no-detected-ack`` is the way off (the kill rule's lever).
It still only engages when BOTH ends advertise CAP_DETECTED_ACK; that half is
``arq/tests/test_detected_ack_session.py``.
"""
from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path

import pytest

STATION = Path(__file__).resolve().parents[1] / "stations" / "station_v0_03.py"


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("station_v0_03_dack_default", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parser(st, monkeypatch) -> argparse.ArgumentParser:
    seen = {}

    def capture(self, argv=None, namespace=None):
        seen["ap"] = self
        raise SystemExit(0)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", capture)
    with pytest.raises(SystemExit):
        st.main([])
    monkeypatch.undo()
    return seen["ap"]


def test_detected_ack_is_on_by_default_and_can_be_turned_off(st, monkeypatch):
    ap = _parser(st, monkeypatch)
    assert ap.parse_args([]).detected_ack is True
    assert ap.parse_args(["--detected-ack"]).detected_ack is True
    assert ap.parse_args(["--no-detected-ack"]).detected_ack is False


def test_a_namespace_without_the_attribute_gets_the_shipped_default():
    """`build` reads it with getattr, as hand-built Namespaces omit it: the fallback must match
    the parser default, or a test harness silently flies the pre-gate behaviour."""
    src = STATION.read_text()
    assert 'detected_ack=bool(getattr(args, "detected_ack", True))' in src


def test_the_rig_port_has_no_default_from_the_authors_machine(st, monkeypatch, tmp_path):
    """O-pub scrub 2026-12-08: with no FRACTOR_RIG_PORT the port fell back to the author's own USB serial device
    (`/dev/cu.usbserial-0001`), which no other machine has. Now it has none; a CAT station refuses at bring-up."""
    empty = tmp_path / "station.env"
    empty.write_text("")
    monkeypatch.setenv("FRACTOR_ENV", str(empty))
    monkeypatch.delenv("FRACTOR_RIG_PORT", raising=False)
    ap = _parser(st, monkeypatch)
    assert ap.parse_args([]).rig_port is None
    assert "usbserial-0001" not in STATION.read_text()
