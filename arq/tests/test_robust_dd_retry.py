"""The robust rungs' CRC-gated decision-directed coherent retry (B(ii), owner gate 2026-10-12).

When the preamble-timed decode and the timing retry both fail their frame CRC,
`RungLink.robust_dd_retry` re-decodes coherently. It fits the channel across the tone comb from the
failed decision (`SplitBaudLink.dd_candidates`) and accepts a pass only on a valid CRC.

Pinned here against the mechanism, on the crawl surface's own channel (`ccir_moderate`, 8 Hz dial):
* a frame below the shipped floor is lost by the shipped receiver and recovered by the retry;
* a frame the shipped receiver decodes is returned untouched, with no retry counted;
* the retry is ON by default (owner gate 2026-10-13, after the PRD's falsifiers passed).

Evidence: `genie_phase_robust_2026-10-12.md` (`sim`), `dd_robust_corpus_2026-10-12.md` (`real-HF`).
"""
from __future__ import annotations

from functools import partial

import numpy as np
import pytest

from arq.frame import COMPACT_K, Frame, FrameType, HEADER_BITS
from arq.phy import RungLink
from channel_sim.profiles import compose, dial_offset_hz, make_profile


def _frame_bits(k: int, seq: int = 7) -> np.ndarray:
    if k == COMPACT_K:      # DATA on the 96-bit crawl block is the compact frame (frame v7: the full layout does not fit)
        return np.asarray(Frame(FrameType.DATA, seq=seq, session_id=1, payload=bytes(range(5)))
                          .to_compact_bits(k), dtype=int)
    n = (k - HEADER_BITS - 16) // 8
    return np.asarray(Frame(FrameType.DATA, seq=seq, payload=bytes(i % 256 for i in range(n)))
                      .to_bits(k), dtype=int)


def _faded(link: RungLink, bits, snr4k_db: float, seed: int) -> np.ndarray:
    """The rung's burst through one `ccir_moderate` realisation with an 8 Hz dial offset, 1.0 s of
    noise before and 0.5 s after (the crawl FER surface's channel)."""
    fs = float(link.ota.cfg.fs)
    x = np.asarray(link.transmit_burst([bits]), dtype=float)
    x = np.concatenate([np.zeros(int(fs)), x, np.zeros(int(0.5 * fs))])
    base = make_profile("ccir_moderate", fs, snr4k_db=snr4k_db, seed=seed, single_shot=True)
    return compose(base, partial(dial_offset_hz, fs=fs, offset_hz=8.0))(x)


def _decodes(link: RungLink, y, bits) -> bool:
    rx, _ = link.receive_burst(y, 1)
    return rx[0].bits is not None and np.array_equal(np.asarray(rx[0].bits)[:bits.size], bits)


def test_the_retry_is_on_by_default():
    from arq.link import AdaptiveLink
    assert RungLink(9).robust_dd_retry is True
    assert AdaptiveLink(robust_control=True).robust_dd_retry is True


def test_the_retry_runs_only_where_it_was_measured_to_gain():
    """Rungs 5/6 gained 0.17 / 0.08 dB, which does not pay for 3 more decodes of their long frames. Rung 14
    joined 2026-10-19 (owner GO, P-dd26): +0.79...+1.35 dB on real frames, `dd_retry_r26_2026-10-17.md`."""
    assert RungLink.ROBUST_DD_RUNGS == frozenset({4, 7, 8, 9, 14})


@pytest.mark.parametrize("rung,snr,seed", [(9, -9.5, 0), (9, -9.5, 2), (8, -5.5, 2), (8, -5.5, 5)])
def test_a_frame_below_the_shipped_floor_is_recovered_by_the_retry(rung, snr, seed):
    """Below the shipped floors (rung 9 -7.2, rung 8 -3.3 dB@4k on `moderate`), inside the
    retry's (-9.55 / -5.84). The seeds were picked when the test was written as frames the
    shipped receiver loses and the retry decodes; the CRC accepts the retry's frame. Rung 8's seed 1
    became a shipped decode with the v5 header bits (W-v5 B3): of seeds 0-15 the shipped receiver
    loses 7 and the retry recovers all 7, so seed 2 replaced it. With frame v7's header bits the shipped
    receiver loses 9 of seeds 0-15 and the retry recovers 8 (all but 4), so seed 5 replaced seed 4."""
    off = RungLink(rung)
    off.robust_dd_retry = False
    on = RungLink(rung)
    bits = _frame_bits(on.k)
    y = _faded(on, bits, snr, seed)
    assert not _decodes(off, y, bits), "the shipped receiver must lose this frame"
    assert _decodes(on, y, bits)
    assert getattr(on, "dd_retries_won", 0) == 1


@pytest.mark.parametrize("rung", [4, 7, 8, 9])
def test_a_frame_the_shipped_receiver_decodes_is_returned_untouched(rung):
    link = RungLink(rung)
    link.robust_dd_retry = True
    bits = _frame_bits(link.k)
    y = _faded(link, bits, 10.0, 1)
    assert _decodes(link, y, bits)
    assert getattr(link, "dd_retries_won", 0) == 0


def test_a_recovered_frame_reports_its_own_in_burst_snr():
    """The SNR comes from the tones the RECOVERED frame re-encodes to, not the failed decode's."""
    link = RungLink(9)
    link.robust_dd_retry = True
    bits = _frame_bits(link.k)
    rx, _ = link.receive_burst(_faded(link, bits, -9.5, 0), 1)
    assert getattr(link, "dd_retries_won", 0) == 1
    assert np.isfinite(rx[0].snr4k_inburst_db)
    assert -16.0 < rx[0].snr4k_inburst_db < -3.0


def test_throwing_the_flag_on_a_built_link_reaches_every_cached_link():
    """A harness toggling it after `build_stations` once changed nothing: the data and control links
    were built and cached first (2026-10-13). The setter propagates, as `arm_whiten_fallback` does."""
    from arq.wallclock_sim import build_stations
    a, _b = build_stations(b"x", rungs=[8, 9, 7, 4, 5, 6], robust_control=True, max_burst=1)
    a.link._robust_ctl_link(6, 232)   # a control link built before the toggle (H-ctl prices lazily)
    assert a.link._links and a.link._robust_ctl_links
    a.link.robust_dd_retry = True
    assert all(rl.robust_dd_retry for rl in a.link._links.values())
    assert all(rl.robust_dd_retry for rl in a.link._robust_ctl_links.values())
    assert a.link.link(4).robust_dd_retry is True
