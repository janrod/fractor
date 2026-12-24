"""The real-capture known-bits harness claims exactly the deployable's positions.

The harness cannot hand the decoder the deployable's CONSTANT claim (the sounding payload is not
a v4 frame), so it emulates it: the same positions, the transmitted values. That emulation is only
information-equivalent if the positions are exactly the deployable's, so pin them against
``certain_known_bits`` -- the model and the implementation must assert against each other.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_known_bits_real_captures as h  # noqa: E402
from arq.known_frame import certain_known_bits  # noqa: E402


def test_emulated_positions_are_the_deployables():
    for tier, sid, n in (("structural", None, 23), ("session", h.DEPLOYED_SID, 31)):
        ref = np.flatnonzero(np.asarray(certain_known_bits(96, rate_idx=4, session_id=sid).mask))
        pos = h.claim_positions(96, tier, 4)
        assert pos.size == n
        assert np.array_equal(pos, ref)


def test_emulated_claim_carries_the_transmitted_bits():
    rng = np.random.default_rng(3)
    msg = rng.integers(0, 2, 96)
    kb = h.emulated(96, "structural", 4, msg)
    mask = np.asarray(kb.mask, dtype=bool)
    assert mask.sum() == 23
    assert np.array_equal(np.asarray(kb.values)[mask], msg[mask])


def test_true_claim_never_loses_a_clean_decode():
    """A hard claim that is TRUE cannot remove the ML path; on a clean link both arms decode."""
    from active_sounding_plan import link_for
    import run_active_sounding as ras
    link = link_for(4)
    msg = ras.frame_bits(4, link.k, 0)
    soft = link.ota.receive_soft(link.transmit_burst([msg]))
    for kb in (None, h.emulated(link.k, "structural", 4, msg)):
        bits, _ = link.ota.decode_soft(soft, known=kb)
        assert np.array_equal(np.asarray(bits)[: link.k], msg)


def test_base_rung_and_mcnemar():
    assert h.base_rung(4) == 4 and h.base_rung("4-L48") == 4
    assert h.base_rung(7) is None and h.base_rung("7-L48-k96") is None
    assert h.mcnemar_exact(0, 0) == 1.0
    assert abs(h.mcnemar_exact(5, 0) - 0.0625) < 1e-12
