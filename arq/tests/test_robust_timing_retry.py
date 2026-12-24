"""The robust rungs' CRC-gated payload re-timing (`RF-bench` 2026-10-01).

Through real SSB radios the split-baud payload arrives 1.5-3.5 ms EARLY relative to its 300/420 Hz
preamble (group delay on the passband's lower edge). Rung 8's 5 ms symbols do not survive that:
0/8 through the IC-7300 -> FTX-1F chain at +17 dB. `RungLink.robust_timing_retry` re-times the
payload (`SplitBaudLink.retime_soft`) only when the preamble-timed decode fails its frame CRC.

Pinned here against the mechanism itself: remove 3 ms of samples at the preamble/payload boundary
(the payload arrives early, exactly as the radios deliver it) and the shipped receiver loses the
frame while the retry recovers it; a correctly-timed frame is returned untouched and no retry is
counted; the always-on search stays OFF by default (it was measured to cost rung 20 frames on a
correctly-timed fading channel).
"""
from __future__ import annotations

import numpy as np
import pytest

from arq.frame import COMPACT_K, Frame, FrameType, HEADER_BITS
from arq.phy import RungLink
from modem.split_baud import SplitBaudConfig


def _frame_bits(k: int, seq: int = 7) -> np.ndarray:
    if k == COMPACT_K:      # DATA on the 96-bit crawl block is the compact frame (frame v7: the full layout does not fit)
        return np.asarray(Frame(FrameType.DATA, seq=seq, session_id=1, payload=bytes(range(5)))
                          .to_compact_bits(k), dtype=int)
    n = (k - HEADER_BITS - 16) // 8
    payload = bytes(range(n % 256)) if n < 256 else bytes(i % 256 for i in range(n))
    return np.asarray(Frame(FrameType.DATA, seq=seq, payload=payload[:n]).to_bits(k), dtype=int)


def _burst(link: RungLink, bits, early_ms: float = 0.0, snr4k_db: float | None = None,
           seed: int = 3) -> np.ndarray:
    """The rung's own 4 kHz burst in a window, the payload moved ``early_ms`` earlier; AWGN at
    ``snr4k_db`` (None: a whisper of noise, effectively clean)."""
    x = np.asarray(link.transmit_burst([bits]), dtype=float)
    ota = link.ota
    fs = float(ota.cfg.fs)
    lead = int(round(ota.cfg.lead_silence_s * fs))
    cut = lead + int(ota.preamble_samples)
    n = int(round(early_ms * fs / 1000.0))
    if n:
        x = np.concatenate([x[:cut], x[cut + n:]])
    pad = np.zeros(int(0.8 * fs))
    rng = np.random.default_rng(seed)
    y = np.concatenate([pad, x, pad])
    if snr4k_db is None:
        return y + 1e-3 * np.std(x) * rng.standard_normal(y.size)
    from channel_sim.awgn import add_snr4k_noise, tx_power
    return add_snr4k_noise(y, tx_power(x), float(snr4k_db), fs, rng=rng)[0]


def _decodes(link: RungLink, y, bits) -> bool:
    rx, _ = link.receive_burst(y, 1)
    return rx[0].bits is not None and np.array_equal(np.asarray(rx[0].bits)[:bits.size], bits)


def test_the_always_on_search_is_off_by_default_and_the_retry_is_on():
    assert SplitBaudConfig().payload_timing_search is False
    assert RungLink(8).robust_timing_retry is True


@pytest.mark.parametrize("seed", range(4))
def test_rung_20_with_an_early_payload_fails_shipped_timing_and_decodes_on_the_retry(seed):
    """3.5 ms early at +3 dB@4k AWGN (the bench measured 1.5-3.5 ms through real radios):
    0/6 shipped against 6/6 retried across seeds when this operating point was chosen."""
    on = RungLink(8)
    off = RungLink(8)
    off.robust_timing_retry = False
    bits = _frame_bits(on.k)
    y = _burst(on, bits, early_ms=3.5, snr4k_db=3.0, seed=seed)
    assert not _decodes(off, y, bits), "the mechanism: 3.5 ms early breaks rung 8's 5 ms symbols"
    assert _decodes(on, y, bits)
    assert getattr(on, "timing_retries_won", 0) == 1


@pytest.mark.parametrize("rung", [4, 7, 8, 9])
def test_a_correctly_timed_frame_is_returned_untouched(rung):
    link = RungLink(rung)
    bits = _frame_bits(link.k)
    assert _decodes(link, _burst(link, bits), bits)
    assert getattr(link, "timing_retries_won", 0) == 0


def test_retime_soft_on_a_correctly_timed_frame_still_decodes():
    """The search may nudge a correct origin (acquisition lands a sample or two off); what must
    hold is that the re-timed payload still decodes, i.e. the search never walks off the peak."""
    link = RungLink(8)
    bits = _frame_bits(link.k)
    y = _burst(link, bits)
    soft = link.ota.receive_soft(y)
    again = link.ota.retime_soft(soft, y)
    if again is not None:
        assert abs(again.data_start - soft.data_start) <= 4        # <= 1 ms at fs 4000
        m, _ = link.ota.decode_soft(again)
        assert np.array_equal(np.asarray(m)[:bits.size], bits)
