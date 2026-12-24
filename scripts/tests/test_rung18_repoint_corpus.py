"""Rung 6's 2026-10-02 re-point must not rewrite history.

Every rung-18 block flown up to the re-point keyed the m=2 R3 25-baud payload (L192 until
2026-09-28, L384 after). The decoder re-points such a block at that geometry ("18-m2-L<n>"), a
block keyed since records the payload it sent, and the old geometry stays flyable as "18-m2" for
the on-air A/B against the new rung.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_a_legacy_rung18_block_decodes_as_the_payload_it_actually_keyed():
    from active_sounding_plan import keyed_spec, v4_spec_to_v5
    assert keyed_spec({"rung": 6}) == "18-m2-L192"                       # before 2026-09-28
    assert keyed_spec({"rung": 6, "preamble_len": 384}) == "18-m2-L384"  # 09-28 .. 10-02
    new = {"rung": 6, "preamble_len": 384, "payload": {"m": 8, "repeat": 2, "baud": 7.092199}}
    assert keyed_spec(new) == 6                                            # since the re-point
    assert keyed_spec({"rung": 4, "preamble_len": 48}) == "4-L48-k96"              # other rungs untouched
    # ...and the explicit STRING variants keyed before the re-point (no payload record): the
    # 2026-10-10 corpus re-score lost all 11 "18-L192" frames until these mapped the same way.
    assert keyed_spec({"rung": v4_spec_to_v5("18-L192"), "preamble_len": 192}) == "18-m2-L192"
    assert keyed_spec({"rung": "18-L192", "payload": {"m": 8}}) == "18-L192"   # recorded payload
    assert keyed_spec({"rung": "4-L48"}) == "4-L48"                          # other variants


@pytest.mark.parametrize("pre,airtime", [(384, 53.868), (192, 45.804)])
def test_the_old_geometry_is_flyable_at_its_measured_airtime(pre, airtime):
    from active_sounding_plan import link_for
    link = link_for(f"18-m2-L{pre}")
    assert link.frame_airtime_s == pytest.approx(airtime, abs=0.01)
    assert link_for("18-m2").frame_airtime_s == pytest.approx(53.868, abs=0.01)


def test_the_old_and_new_rung18_differ_and_each_decodes_itself():
    from active_sounding_plan import link_for
    old, new = link_for("18-m2"), link_for(6)
    bits = np.random.default_rng(5).integers(0, 2, 96)
    a, b = np.asarray(old.transmit_burst([bits])), np.asarray(new.transmit_burst([bits]))
    assert a.size != b.size
    for link, x in ((old, a), (new, b)):
        pad = np.zeros(4000)
        rx, _ = link.receive_burst(np.concatenate([pad, x, pad]), 1)
        assert np.array_equal(np.asarray(rx[0].bits)[:96], bits)


def test_a_new_block_records_its_payload():
    from active_sounding_plan import link_for, payload_of
    assert payload_of(link_for(6)) == {"m": 8, "repeat": 2, "baud": pytest.approx(7.092199, abs=1e-5)}
    assert payload_of(link_for("18-m2"))["repeat"] == 3
    assert payload_of(link_for(3)) is None
