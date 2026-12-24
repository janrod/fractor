"""`"<rung>-L<n>"` flies a shipped robust rung with a shorter preamble (P11's on-air A/B)."""
from __future__ import annotations

import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from active_sounding_plan import link_for  # noqa: E402


def test_rung4_ships_L48_and_L192_stays_flyable_as_the_named_control_arm():
    """Owner gate 9 (2026-09-28): rung 4 keys L48 by default; "4-L192" is the control arm for the
    next sky A/B and for re-decoding the pre-flip corpus. Same payload, code and k -- only the
    preamble differs, and each round-trips bit-exact."""
    a, b, c = link_for(4), link_for("4-L48"), link_for("4-L192")
    assert a.k == b.k == c.k == 448                      # rung 4's DATA block since v8
    assert a.ota.cfg.preamble_len == b.ota.cfg.preamble_len == 48
    assert c.ota.cfg.preamble_len == 192
    # P11's own figures, on the 96-bit frame they were measured on: 14.60 -> 8.56 s.
    assert link_for("4-L48-k96").frame_airtime_s == pytest.approx(8.56, abs=0.02)
    assert link_for("4-L192-k96").frame_airtime_s == pytest.approx(14.60, abs=0.02)
    m = np.random.default_rng(3).integers(0, 2, a.k)
    assert np.array_equal(a.transmit_burst([m]), b.transmit_burst([m]))
    for link in (a, c):
        audio = link.transmit_burst([m])
        rx, _ = link.receive_burst(np.concatenate([np.zeros(4000), audio, np.zeros(4000)]), 1)
        assert rx[0].bits is not None and np.array_equal(np.asarray(rx[0].bits), m)


def test_rung6_ships_L384_and_L192_stays_flyable_as_the_named_control_arm():
    """Owner gate 2026-09-28 (after gate 9): rung 6 keys L384 -- its own L192 acquired 0.951 at
    its -20.0 dB floor, under the rule's 0.98. "6-L192" is the control arm and the re-decode
    path for every rung-6 block in the corpus. The 232-bit deep CONNECT on the same rung moves
    with it (the control link is built from the same config).

    Since the 2026-10-02 P9 re-point the payload is m=8 R2 at 7.09 baud, so every airtime here is
    the new geometry's (45.756 / 37.692 / 84.108 s; they were 53.868 / 45.804 / 102.828), and the
    legacy corpus blocks decode as the OLD payload, "18-m2-L<n>" (`test_rung18_repoint_corpus`)."""
    from arq.link import AdaptiveLink
    a, c = link_for(6), link_for("6-L192")
    assert a.k == c.k == 96
    assert a.ota.cfg.preamble_len == 384 and c.ota.cfg.preamble_len == 192
    assert a.frame_airtime_s == pytest.approx(45.756, abs=0.01)
    assert c.frame_airtime_s == pytest.approx(37.692, abs=0.01)
    lk = AdaptiveLink(robust_control=True)
    assert lk._robust_ctl_link(6, 232).ota.cfg.preamble_len == 384
    assert lk._robust_ctl_link(6, 232).frame_airtime_s == pytest.approx(84.108, abs=0.01)
    m = np.random.default_rng(6).integers(0, 2, 96)
    for link in (a, c):
        audio = link.transmit_burst([m])
        rx, _ = link.receive_burst(np.concatenate([np.zeros(4000), audio, np.zeros(4000)]), 1)
        assert rx[0].bits is not None and np.array_equal(np.asarray(rx[0].bits), m)
    from active_sounding_plan import keyed_spec
    assert keyed_spec({"rung": 6}) == "18-m2-L192"              # legacy: old payload, L192
    assert keyed_spec({"rung": 6, "preamble_len": 384}) == "18-m2-L384"   # 09-28..10-02
    assert keyed_spec({"rung": 6, "preamble_len": 384,
                       "payload": {"m": 8, "repeat": 2, "baud": 7.092199}}) == 6


@pytest.mark.parametrize("rung", [7, 8, 9])
def test_the_staged_mid_ladder_pairs_are_flyable(rung):
    """7/8/9 fly L48 (and L96) against their shipped L192 before any default moves."""
    ship = link_for(rung)
    assert ship.ota.cfg.preamble_len == 192
    for pre in (48, 96):
        v = link_for(f"{rung}-L{pre}")
        assert v.k == ship.k and v.ota.cfg.preamble_len == pre
        assert v.frame_airtime_s < ship.frame_airtime_s


def test_a_manifest_block_is_decoded_as_what_it_keyed():
    """Every robust block before owner gate 9 keyed L192 and records no preamble; the decoder must
    re-point it at L192, or the whole rung-4 corpus scores as failures after the flip."""
    from active_sounding_plan import keyed_spec
    assert keyed_spec({"rung": 4}) == "4-L192-k96"                  # legacy manifest
    assert keyed_spec({"rung": 4, "preamble_len": 48}) == "4-L48-k96"   # keyed after gate 9, before v8
    assert keyed_spec({"rung": 4, "preamble_len": 192}) == "4-L192-k96"
    assert keyed_spec({"rung": 4, "preamble_len": 48, "k": 448}) == 4    # v8 records its block
    # Rung 5 re-pointed onto the comb 2026-10-11: a block with no payload record flew the old
    # BFSK payload (`test_rung17_repoint_corpus`).
    assert keyed_spec({"rung": 5}) == "17-b50-L192" and keyed_spec({"rung": 7}) == 7
    assert keyed_spec({"rung": 3}) == 3                               # coherent: untouched
    assert keyed_spec({"rung": "4-L48"}) == "4-L48"
    legacy = link_for(keyed_spec({"rung": 4}))
    m = np.random.default_rng(4).integers(0, 2, 96)
    audio = link_for("4-L192-k96").transmit_burst([m])
    rx, _ = legacy.receive_burst(np.concatenate([np.zeros(4000), audio, np.zeros(4000)]), 1)
    assert np.array_equal(np.asarray(rx[0].bits), m)


def test_a_preamble_variant_of_a_coherent_rung_is_refused():
    with pytest.raises(ValueError):
        link_for("3-L48")


def test_the_short_control_frame_key_is_the_stations_own_control_link():
    """A7 (a)'s short control frame flies as "7-L48-k96": identical to what the station keys."""
    from arq.link import AdaptiveLink
    a, b = link_for("7-L48-k96"), AdaptiveLink()._robust_ctl_link(7, 96)
    m = np.random.default_rng(5).integers(0, 2, 96)
    assert a.k == 96 and a.frame_airtime_s == pytest.approx(4.16, abs=0.02)
    assert np.array_equal(a.transmit_burst([m]), b.transmit_burst([m]))
