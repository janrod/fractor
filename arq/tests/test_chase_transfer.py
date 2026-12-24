"""Smoke test for the Chase-transfer measurement (task 2.x-a).

Not a numerical acceptance gate -- the *result* of the measurement (Chase does NOT transfer
to the AdaptiveLink rung-3 anchor below -4 dB@4k) lives in results/chase_transfer.json and
the report, not here. This only guards the harness against bit-rot: that a single point runs,
that the anchor combiner is actually FED and combines on a failed look at a deep SNR (so the
historical dead-code failure -- channel_llr None, combiner never called -- cannot silently
return), and that the two-look receiver returns det/deliver counts in range.

See scripts/run_chase_transfer.py and docs/archive/todo_from_review_2026-08-29.md 2.x-a.
"""

from __future__ import annotations

import numpy as np

from arq.frame import Frame, FrameType
from arq.link import ACQ_GATE_K_RECOMMENDED, AdaptiveLink
from channel_sim.profiles import make_profile
from scripts.run_chase_transfer import measure_point


def test_measure_point_runs_and_reports_in_range():
    r = measure_point(-5.0, seeds=4, channel="awgn4k", acq_gate_k=None)
    assert r["seeds"] == 4
    assert r["feed_k"] == ACQ_GATE_K_RECOMMENDED
    # det/deliver counts are bounded by the seed count.
    for key in ("solo_deliver", "chase2_deliver", "combine_helped",
                "look2_solo_deliver"):
        assert 0 <= r[key] <= 4
    # CFAR stats are ordered and finite.
    assert r["cfar_min"] <= r["cfar_median"] <= r["cfar_max"]
    assert np.isfinite([r["cfar_min"], r["cfar_median"], r["cfar_max"]]).all()


def test_anchor_combiner_is_actually_fed_on_a_failed_deep_look():
    """The historical bug (prd_turn_protocol.md M4): channel_llr was None on the deployed
    link, so ChaseCombiner was never called -- --no-chase was a no-op. Guard that the
    AdaptiveLink anchor now FEEDS a real channel_llr on a failed reception when the feed
    threshold admits it. Force feed_k low so the feed is not gated out by CFAR variance."""
    link = AdaptiveLink(adaptive=False, chase=True, acq_gate_k=1.0)  # feed everything
    rng = np.random.default_rng(1000)
    frame = Frame(FrameType.DATA, seq=0,
                  payload=bytes(rng.integers(0, 256, size=40).tolist()),
                  snr_q=0)
    audio, _rung = link.transmit([frame])
    # A -6 dB draw fails to decode (well below the anchor waterfall) but should still feed.
    rx = make_profile("awgn4k", fs=link.fs, snr4k_db=-6.0, seed=3)(audio)
    heard, _snr, _used = link.receive(rx, 1, idle=False)
    assert heard[0] is None                       # the deep look did NOT decode
    assert len(link._combiners) == 1              # ... but its channel_llr WAS accumulated
    (_r, _slot), comb = next(iter(link._combiners.items()))
    assert comb.held == 1                          # a real accumulator, not the None branch


def test_a_shorter_burst_evicts_the_slots_it_does_not_reoffer():
    """todo 2.5(a): the dominant cross-sum path is a burst that SHRINKS.

    `_drop_foreign_combiners` drops only foreign *rungs*, so an accumulator left at a high
    slot by a long burst survived a short one — and the next long burst stacked a different
    codeword onto it. A reception that offered N slots now evicts everything at slot >= N.
    """
    link = AdaptiveLink(adaptive=False, chase=True, acq_gate_k=1.0)   # feed everything
    rng = np.random.default_rng(4242)

    def failed_burst(n: int, seed: int):
        frames = [Frame(FrameType.DATA, seq=i,
                        payload=bytes(rng.integers(0, 256, size=40).tolist()),
                        snr_q=0) for i in range(n)]
        audio, _rung = link.transmit(frames)
        rx = make_profile("awgn4k", fs=link.fs, snr4k_db=-6.0, seed=seed)(audio)
        heard, _snr, _used = link.receive(rx, n, idle=False)
        assert all(f is None for f in heard), "the deep look must not decode"

    failed_burst(4, 3)
    assert max(k[1] for k in link._combiners) >= 2, "the 4-frame burst must fill high slots"
    before = link.chase_evictions

    failed_burst(2, 5)
    assert link._combiners, "the short burst's own slots must still accumulate"
    assert max(k[1] for k in link._combiners) < 2, \
        "slots the shorter burst did not re-offer survived"
    assert link.chase_evictions > before, "the eviction must be counted"


def test_transmit_does_not_mutate_the_callers_frame():
    """todo 2.5(d): `transmit` wrote `rate_idx` straight into the Frame objects the session
    holds in `_data_cache`/`_ctl_cache`, so the session's record of what it built was
    rewritten by the transmitter. An aliasing fix — stamp copies."""
    link = AdaptiveLink(adaptive=False, chase=False)
    f = Frame(FrameType.DATA, seq=0, payload=b"hello", rate_idx=99, snr_q=0)
    _audio, rung = link.transmit([f])
    assert rung == link.anchor
    assert f.rate_idx == 99, "transmit mutated the caller's frame"


def test_transmit_refuses_a_burst_longer_than_the_rungs_capacity():
    """P2 D-5: the bound that is a PHYSICAL property of the rung — a floor-family
    acquisition locates exactly one frame per key-down — must be loud, not truncated."""
    import pytest

    link = AdaptiveLink(adaptive=False, chase=False)
    cap = link.link(link.anchor).max_burst_frames
    frames = [Frame(FrameType.DATA, seq=i, payload=b"x", snr_q=0)
              for i in range(cap + 1)]
    with pytest.raises(ValueError, match="max_burst_frames"):
        link.transmit(frames)
