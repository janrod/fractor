"""BACKLOG 2u D2 (owner GO 2026-11-29): a robust frame with a capture slip mid-payload is re-timed segment by segment.

The bench's 1024-sample capture drops (48 kHz, 21.3 ms) lost whole rung-14 frames at -12 dB@4k; the payload timing is
set once from the preamble, so every symbol after a slip sits a third of a symbol off
(`docs/bench_results/r14_onair_losses_2026-11-29.md`). Pinned here on synthetic audio (`sim`): the slipped frame fails
without the segment re-time and decodes with it; a clean frame never reaches it.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np                                                  # noqa: E402
import pytest                                                       # noqa: E402

from arq.frame import Frame, FrameType                              # noqa: E402
from arq.phy import RungLink                                        # noqa: E402
from channel_sim.awgn import snr4k_noise_var                        # noqa: E402

SLIP_S = 1024 / 48000.0


def _slipped(rl: RungLink, at_frac: float, snr4k_db: float, seed: int):
    f = Frame(type=FrameType.DATA, session_id=42, end_of_turn=True, burst_len=1, rate_idx=rl.rate_idx,
              payload=bytes(range(100)))
    clean = np.asarray(rl.transmit_burst([f.to_bits(rl.k)]), float)
    ota = rl.ota
    lead = int(round(ota.cfg.lead_silence_s * rl.fs))
    cut = lead + int(ota.preamble_samples) + int(at_frac * ota.payload_samples)
    n = int(round(SLIP_S * rl.fs))
    slipped = np.concatenate([clean[:cut], clean[cut + n:]])            # samples missing from the capture
    p = float(np.mean(clean[np.abs(clean) > 0] ** 2))
    sd = np.sqrt(snr4k_noise_var(p, snr4k_db, float(rl.fs), band="real"))
    rng = np.random.default_rng(seed)
    return slipped + sd * rng.standard_normal(slipped.size), f


def _decodes(rl: RungLink, audio, f: Frame) -> bool:
    bits, _info = rl._receive_robust_retiming(audio)
    try:
        g = Frame.from_bits(np.asarray(bits, dtype=int))
    except Exception:  # noqa: BLE001 -- a failed CRC raises; that is a miss
        return False
    return g is not None and g.payload == f.payload


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_slipped_rung14_frame_decodes_only_with_the_segment_retime(seed):
    """Near the floor the slip decides the frame (`sim`, 16 seeds, slip 30% into the payload): without the segment
    re-time 15/16 decode at -14.0 dB@4k, 10/16 at -14.5, 1/16 at -15.0 and 0/16 at -15.5; with it 16/16 at each."""
    rl = RungLink(14)
    audio, f = _slipped(rl, 0.3, -15.5, seed)
    rl.robust_segment_retime = False
    assert not _decodes(rl, audio, f)
    rl.robust_segment_retime = True
    assert _decodes(rl, audio, f)
    assert getattr(rl, "segment_retimes_won", 0) == 1


def test_a_clean_frame_never_reaches_the_segment_retime():
    rl = RungLink(14)
    audio, f = _slipped(rl, 0.5, -10.0, 4)
    f2 = Frame(type=FrameType.DATA, session_id=42, end_of_turn=True, burst_len=1, rate_idx=14, payload=bytes(range(100)))
    clean = np.asarray(rl.transmit_burst([f2.to_bits(rl.k)]), float)
    sd = np.sqrt(snr4k_noise_var(float(np.mean(clean[np.abs(clean) > 0] ** 2)), -10.0, float(rl.fs), band="real"))
    audio = clean + sd * np.random.default_rng(9).standard_normal(clean.size)
    assert _decodes(rl, audio, f2)
    assert getattr(rl, "segment_retimes_won", 0) == 0
