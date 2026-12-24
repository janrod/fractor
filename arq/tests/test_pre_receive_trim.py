"""`AdaptiveLink.last_reply_at_s` is in the caller's coordinates even when `pre_receive` trims a leading peer CW ID: a
robust frame's end is computed from it, and one ID early the station replied into the frame (stack-sim 2026-11-14)."""
from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.phy import session_rungs


@pytest.mark.parametrize("trim_s", [0.0, 2.0])
def test_the_reply_position_is_where_the_caller_heard_it(trim_s):
    tx = AdaptiveLink(rungs=session_rungs(), robust_control=True)
    audio, rung = tx.transmit([Frame(type=FrameType.ACK, session_id=7, seq=0, payload=b"", end_of_turn=True)])
    fs = float(tx.link(rung).fs)
    pad = np.zeros(int(3.0 * fs))
    x = np.concatenate([pad, audio, pad]) + 1e-3 * np.random.default_rng(0).standard_normal(audio.size + 2 * pad.size)
    rx = AdaptiveLink(rungs=session_rungs(), robust_control=True)
    n = int(trim_s * fs)
    rx.pre_receive = (lambda a, fs_: a[n:]) if n else None
    heard, _meas, _used = rx.receive(x.astype(np.float32), 1, fs=fs, expect_control=True)
    assert any(h is not None for h in heard)
    assert rx.last_reply_at_s == pytest.approx(3.0 + 0.438, abs=0.05)           # the preamble, after the 3 s pad
    if n:
        assert rx._last_reply_at_raw == pytest.approx(rx.last_reply_at_s - trim_s)  # the decode's own, trimmed frame
