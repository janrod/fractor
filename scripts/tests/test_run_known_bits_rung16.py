"""The P7 rung-4 harness: its arithmetic against closed forms, its arms against the claims
they say they make, and one trial through the whole chain at a clean SNR.

The dB it reports is `docs/bench_results/known_bits_rung16_2026-09-27.md`; what is pinned
here is that the instrument cannot lie in the ways this repo's harnesses have lied before —
a control arm that is not the shipped receiver, a crossing read off the wrong side of the
curve, a "known-good" trial that never decoded.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from arq.frame import Frame, FrameType
from scripts import run_known_bits_rung16 as h


def test_crossing_is_log_linear_and_nan_when_unbracketed():
    fer = {-9.0: 0.01, -11.0: 0.1, -13.0: 1.0}
    assert h.crossing_db(fer) == pytest.approx(-11.0)
    # Log-linear between 0.01 at -9 and 1.0 at -11: 0.1 sits exactly at the midpoint.
    assert h.crossing_db({-9.0: 0.01, -11.0: 1.0}) == pytest.approx(-10.0)
    assert math.isnan(h.crossing_db({-9.0: 0.2, -11.0: 0.5}))
    assert math.isnan(h.crossing_db({-9.0: 0.0, -11.0: 0.05}))


def test_mcnemar_exact_matches_the_binomial_tail():
    assert h.mcnemar_exact(0, 0) == 1.0
    assert h.mcnemar_exact(0, 5) == pytest.approx(2 * 0.5 ** 5)
    assert h.mcnemar_exact(3, 3) == 1.0
    assert h.mcnemar_exact(1, 9) == pytest.approx(2 * (1 + 10) / 1024)


def test_poisson_bound_is_the_tail_quantile():
    assert h.poisson_upper_bound(0.0) == 0
    # Poisson(0.3): P(X >= 3) = 0.0036 > 1e-3, P(X >= 4) = 0.00027 -> bound 3.
    assert h.poisson_upper_bound(0.3) == 3


def test_arms_claim_exactly_what_they_say():
    rng = np.random.default_rng(0)
    f = h.make_frame(96, 4, rng)
    sent = f.to_bits(96)
    assert h.claim_for("off", 96, f) is None
    assert h.claim_for("structural", 96, f).count == 23
    assert h.claim_for("session", 96, f).count == 31
    assert h.claim_for("session_norung", 96, f).count == 27   # 19 structural (v9: burst_len 6 bits) + 8 session id
    assert h.claim_for("genie_header", 96, f).count == 80
    for arm in h.ARMS[1:]:
        assert h.claim_for(arm, 96, f).agrees_with(sent), arm
    assert f.session_id == h.SID and f.rate_idx == 4 and f.burst_len == 1
    assert len(f.payload) == Frame.max_payload_bytes(96) == 0 and f.type is FrameType.ACK   # lean control (v7)


def test_classify_separates_exact_false_and_miss():
    rng = np.random.default_rng(1)
    f = h.make_frame(96, 4, rng)
    sent = f.to_bits(96)
    assert h.classify(sent, sent) == "exact"
    other = h.make_frame(96, 4, rng).to_bits(96)
    assert h.classify(other, sent) == "false_hit"          # CRC-valid, our id, not the sent frame
    foreign = h.make_frame(96, 4, rng, session_id=0x11).to_bits(96)
    assert h.classify(foreign, sent) == "false_foreign"
    assert h.classify(1 - sent, sent) == "miss"


def test_one_chain_trial_at_a_clean_snr_is_exact_under_every_arm():
    """The known-good input every harness must decode before any of its numbers count."""
    rung, snr, i, out = h.gain_trial((4, 0.0, 3))
    assert (rung, snr, i) == (4, 0.0, 3)
    assert out == {a: "exact" for a in h.ARMS}


def test_the_control_arm_is_the_shipped_receiver_bit_for_bit():
    """`decode_soft(soft, known=None)` must equal `receive_burst` on the same capture."""
    link = h._link(4)
    rng = np.random.default_rng(5)
    f = h.make_frame(link.k, 4, rng)
    sent = f.to_bits(link.k)
    audio = np.concatenate([np.zeros(4000), link.transmit_burst([sent]), np.zeros(2000)])
    shipped, _ = link.receive_burst(audio, 1)
    soft = link.ota.receive_soft(audio)
    control, _ = link.ota.decode_soft(soft, known=h.claim_for("off", link.k, f))
    assert np.array_equal(np.asarray(control, dtype=int), shipped[0].bits)


def test_decoy_classes_build_and_a_foreign_frame_carries_a_foreign_id():
    rng = np.random.default_rng(9)
    for kind in ("noise", "r4_own", "r4_foreign", "r5_data", "r6_data", "r7_data"):
        audio, is_noise = h._decoy_audio(kind, rng)
        assert audio.ndim == 1 and audio.size > 4000
        assert is_noise == (kind == "noise")
    f = h.make_frame(96, 4, rng, session_id=0x11, ftype=FrameType.ACK)
    assert f.session_id == 0x11 and f.type is FrameType.ACK
