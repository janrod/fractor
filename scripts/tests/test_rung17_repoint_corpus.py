"""Rung 5's 2026-10-11 re-point (ladder consistency programme step 5) must not rewrite history.

Every rung-5 block flown up to the re-point keyed the original BFSK payload (50 baud, R3, 120 Hz
spacing, L192). The decoder re-points such a block at that geometry ("17-b50-L<n>"), a block keyed
since records the 16-FSK payload it sent, and the old geometry stays flyable as "17-b50".
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_a_legacy_rung17_block_decodes_as_the_payload_it_actually_keyed():
    from active_sounding_plan import keyed_spec
    assert keyed_spec({"rung": 5, "preamble_len": 192}) == "17-b50-L192"     # no payload record
    old = {"rung": 5, "preamble_len": 192, "payload": {"m": 2, "repeat": 3, "baud": 50.0}}
    assert keyed_spec(old) == "17-b50-L192"                                   # 10-02 .. 10-11
    new = {"rung": 5, "preamble_len": 192, "payload": {"m": 16, "repeat": 1, "baud": 8.333333}}
    assert keyed_spec(new) == 5                                              # since the re-point
    assert keyed_spec({"rung": 4, "preamble_len": 48}) == "4-L48-k96"                 # others untouched


def test_the_old_geometry_is_flyable_at_its_measured_airtime():
    from active_sounding_plan import link_for
    assert link_for("17-b50").frame_airtime_s == pytest.approx(27.084, abs=0.01)
    assert link_for(5).frame_airtime_s == pytest.approx(17.724, abs=0.01)


def test_the_old_and_new_rung17_differ_and_each_decodes_itself():
    from active_sounding_plan import link_for
    old, new = link_for("17-b50"), link_for(5)
    bits = np.random.default_rng(7).integers(0, 2, 96)
    a, b = np.asarray(old.transmit_burst([bits])), np.asarray(new.transmit_burst([bits]))
    assert a.size != b.size
    for link, x in ((old, a), (new, b)):
        pad = np.zeros(4000)
        rx, _ = link.receive_burst(np.concatenate([pad, x, pad]), 1)
        assert np.array_equal(np.asarray(rx[0].bits)[:96], bits)


def test_rung_17_keys_exactly_the_arm_its_falsifier_measured():
    """The re-pointed rung is the measured arm `t10-m16-R1`, sample for sample."""
    import run_p9_constant_airtime as p9
    from arq.phy import RungLink
    bits = np.random.default_rng(3).integers(0, 2, 96)
    arm = p9.build(p9.ARMS_BY_KEY["t10-m16-R1"])
    assert np.array_equal(RungLink(5).ota.transmit(bits), arm.transmit(bits))


def test_a_new_block_records_its_payload():
    from active_sounding_plan import link_for, payload_of
    assert payload_of(link_for(5)) == {"m": 16, "repeat": 1,
                                        "baud": pytest.approx(8.333333, abs=1e-5)}
    assert payload_of(link_for("17-b50"))["repeat"] == 3
