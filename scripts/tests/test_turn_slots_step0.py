"""`scripts/run_turn_slots_step0.py`: a slot arm fills its slot, and every arm decodes a known-good frame."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[1])]

import run_turn_slots_step0 as P  # noqa: E402


@pytest.mark.parametrize("rung", [4, 8, 14])
def test_a_slot_arm_keys_within_a_symbol_of_its_slot(rung):
    for name, k in P.arms(rung).items():
        if k is None or k == P.HEADER_AND_CRC_BITS + 8 * P.MAX_LENGTH_OCTETS:
            continue
        slot = float(name[1:])
        lk = P.link(rung, k)
        assert slot - 2.0 <= lk.frame_airtime_s <= slot


def test_the_length_field_caps_rung_8s_60_s_slot():
    assert P.arms(8)["S60"] == P.HEADER_AND_CRC_BITS + 8 * P.MAX_LENGTH_OCTETS


def test_every_arm_decodes_a_known_good_frame():
    row = P.trial((4, 10.0, 0))
    assert all(row[n] == 1 for n in P.arms(4))
