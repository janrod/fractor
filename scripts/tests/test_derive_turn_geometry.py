"""The turn layer's table (`prd_turn_layer_2026-11-09.md` §3.8, its Step 0): the instrument against the emitter.

Every figure here is `sim` arithmetic on the ladder's own objects; the tests pin the instrument to the frame layer's
header, to the emitter's airtimes and to the PRD's table, so a header or preamble change cannot leave it behind.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import derive_turn_geometry as g  # noqa: E402
import run_turn_slots_step0 as s0  # noqa: E402
from arq.frame import HEADER_BITS, max_data_payload_bytes  # noqa: E402
from arq.phy import RungLink  # noqa: E402


@pytest.fixture(autouse=True)
def _shipped_preambles(monkeypatch):
    monkeypatch.setattr(s0, "PREAMBLE", {})
    s0._LINKS.clear()


def test_the_header_is_the_frame_layers():
    assert s0.HEADER_AND_CRC_BITS == HEADER_BITS + 16 == 104
    for k in (972, 1458, 3888, 5184):
        assert g.block_bytes(0, k) == max_data_payload_bytes(k)
    assert g.block_bytes(4, 96) == 5          # today's compact frame on the crawl block


def test_a_train_is_one_preamble_and_n_payloads():
    """A robust train keys the preamble once: N blocks cost N payloads plus one preamble and the keying bracket."""
    L = RungLink(8)
    one, ten = g.keydown_s(8, 1), g.keydown_s(8, 10)
    assert one == pytest.approx(L.frame_airtime_s, abs=1e-6)
    assert ten - one == pytest.approx(9 * L.ota.payload_samples / L.fs, abs=1e-6)
    assert g.keydown_s(3, 9) == pytest.approx(RungLink(3).keydown_airtime_s(9), abs=1e-9)


@pytest.mark.parametrize("rung, slot, n, keydown, eta", [
    (3, 15.0, 9, 13.6, 0.72), (0, 15.0, 31, 10.3, 0.70), (8, 60.0, 10, 57.4, 0.72), (8, 30.0, 4, 28.0, 0.56),
    (9, 60.0, 5, 57.4, 0.70), (7, 60.0, 3, 60.0, 0.69), (4, 30.0, 1, 29.7, 0.58), (5, 60.0, 1, 59.5, 0.60),
])
def test_the_table_is_the_prds(rung, slot, n, keydown, eta):
    """§3.8's cells within 0.1 s and 0.01 of eta (the PRD priced fractional octets; blocks carry whole ones)."""
    c = g.slot_cell(rung, slot)
    assert c["n"] == n
    assert c["keydown_s"] == pytest.approx(keydown, abs=0.1)
    assert c["eta"] == pytest.approx(eta, abs=0.011)


def test_no_rung_is_slower_than_today():
    """The review's F13: bytes per turn-second at the design's slot at or above today's on every rung."""
    from arq.phy import session_rungs
    for r in session_rungs():
        L = RungLink(r)
        chosen = g.CHOSEN_S.get(r, g.COHERENT_SLOT_S if not L.is_robust else None)
        design = g.slot_cell(r, chosen) if chosen else g.today_cell(r)
        assert design["bytes_per_turn_s"] >= g.today_cell(r)["bytes_per_turn_s"] - 1e-9, r
