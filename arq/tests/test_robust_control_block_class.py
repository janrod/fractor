"""A robust control candidate accepts only the frame class a conforming sender keys on its block.

`AdaptiveLink._transmit_control_robust` routes CONNECT/CONNECT_ACK to the 232-bit block and every
other control type to a 96-bit one, unconditionally. So a CONNECT that decodes on a 96-bit lean
candidate, or a lean frame on the 232-bit one, can only be a CRC-16 collision -- and before this
check it was accepted, latching robust establishment and answering with a ~95 s rung-6
CONNECT_ACK. `docs/bench_results/false_accept_2026-09-27.md`.

The collision itself cannot be produced on demand (2^-16), so the test keys the mismatched frame
for real: that is the same bits reaching the same parser, which is all the check sees.
"""
from __future__ import annotations

import numpy as np

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink, _robust_ctl_class_matches


def _keyed(rx: AdaptiveLink, rung: int, block: int, frame: Frame, seed: int) -> np.ndarray:
    link = rx._robust_ctl_link(rung, block)
    audio = link.transmit_burst([frame.to_bits(link.k)])
    rng = np.random.default_rng(seed)
    return audio + 0.001 * rng.standard_normal(audio.size)


def test_class_rule_matches_the_transmit_routing():
    rx = AdaptiveLink(robust_control=True)
    for ftype in FrameType:
        _rung, block = rx._robust_control_target(ftype)
        assert _robust_ctl_class_matches(ftype, block), ftype
        other = 96 if block == 232 else 232
        assert not _robust_ctl_class_matches(ftype, other), ftype


def test_connect_on_a_lean_block_is_a_miss_and_does_not_latch():
    rx = AdaptiveLink(robust_control=True)
    f = Frame(type=FrameType.CONNECT, session_id=0x33, rate_idx=6, end_of_turn=True)
    heard, _snr, _used = rx.receive(_keyed(rx, 6, 96, f, 1), 1, idle=True)
    assert all(h is None for h in heard), heard
    assert rx.robust_engaged is False


def test_lean_frame_on_the_connect_block_is_a_miss():
    rx = AdaptiveLink(robust_control=True)
    f = Frame(type=FrameType.ACK, session_id=0x33, rate_idx=6, end_of_turn=True)
    heard, _snr, _used = rx.receive(_keyed(rx, 6, 232, f, 2), 1, idle=True)
    assert all(h is None for h in heard), heard


def test_conforming_control_still_decodes():
    """Positive controls: the two routings the transmitter actually uses still decode."""
    rx = AdaptiveLink(robust_control=True)
    ack = Frame(type=FrameType.ACK, session_id=0x33, rate_idx=5, end_of_turn=True)
    heard, _s, used = rx.receive(_keyed(rx, 5, 96, ack, 3), 1, idle=True)
    assert used == 5 and heard[0] is not None and heard[0].type is FrameType.ACK
    assert rx.robust_engaged is False

    rx = AdaptiveLink(robust_control=True)
    con = Frame(type=FrameType.CONNECT, session_id=0x33, rate_idx=6, end_of_turn=True,
                payload=b"\x10\x10\x10")
    heard, _s, used = rx.receive(_keyed(rx, 6, 232, con, 4), 1, idle=True)
    assert used == 6 and heard[0] is not None and heard[0].type is FrameType.CONNECT
    assert rx.robust_engaged is True
