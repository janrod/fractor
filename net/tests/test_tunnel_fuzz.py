"""Property-based fuzzing of the IP tunnel's frame unwrapping (WS-T T9).

``PacketCodec.decode`` turns decoded air bits into bytes written to a TUN interface -- the
most dangerous sink in the repo if it ever went live (parked today; register row
``ip_tunnel``). The property: arbitrary bits yield a packet or ``None``, never an exception,
and never anything but the payload of a CRC-valid v4 DATA frame.
"""

from __future__ import annotations

import os

import numpy as np
import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from arq.frame import Frame, FrameType  # noqa: E402
from net.tunnel import PacketCodec  # noqa: E402

settings.register_profile(
    "fractor-ci", max_examples=150, derandomize=True, deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
settings.register_profile(
    "fractor-deep", max_examples=int(os.environ.get("FRACTOR_FUZZ_EXAMPLES", "20000")),
    derandomize=False, deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
settings.load_profile("fractor-deep" if os.environ.get("FRACTOR_FUZZ") == "deep"
                      else "fractor-ci")

CODEC = PacketCodec(972)


@given(st.lists(st.integers(0, 1), max_size=1200))
def test_decode_arbitrary_bits(bits):
    arr = np.asarray(bits, dtype=int)
    pkt = CODEC.decode(arr)
    if pkt is not None:
        f = Frame.from_bits(arr)
        assert isinstance(f, Frame) and f.type is FrameType.DATA and f.payload == pkt


@given(st.binary(max_size=CODEC.mtu))
def test_packet_round_trip(pkt):
    assert CODEC.decode(CODEC.encode(pkt)) == pkt


@given(st.binary(min_size=CODEC.mtu + 1, max_size=CODEC.mtu + 64))
def test_oversize_packet_is_refused(pkt):
    assert CODEC.encode(pkt) is None
