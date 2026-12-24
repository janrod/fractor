"""The link keeps the coherent receiver's sample-clock estimate of the last decoded window (an instrument,
2026-11-14): BACKLOG 2f's rung-8 clock fragility was unattributable on the bench because nothing logged one."""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

from arq.frame import Frame, FrameType  # noqa: E402
from arq.link import AdaptiveLink  # noqa: E402
from radio.tnc import make_hf_channel  # noqa: E402


def _bits(k: int, seq: int) -> np.ndarray:
    return Frame(type=FrameType.DATA, seq=seq, session_id=1, end_of_turn=True,
                 payload=bytes([seq & 0xFF]) * 8).to_bits(k)


def test_a_coherent_decode_leaves_a_finite_clock_estimate_and_starts_unknown():
    link = AdaptiveLink(adaptive=False)
    assert link.last_clock_ppm is None
    r = link.link(link.anchor)
    audio = make_hf_channel(r.fs, cfo_hz=3.0, snr4k_db=25.0, seed=2)(r.transmit_burst([_bits(r.k, i) for i in range(4)]))
    heard, _snr, _used = link.receive(audio, 4)
    assert any(h is not None for h in heard)
    assert link.last_clock_ppm is not None and np.isfinite(link.last_clock_ppm)
    assert abs(link.last_clock_ppm) < 200.0      # a common clock: no real offset, the estimate stays small
