"""H-dack20: the detected-ACK search sized from the measured reply time (`DackPhy.reply_sized_search`).

The estimator is RFC 6298's (SRTT + 4 RTTVAR, a doubling backoff); the tests check it against its
closed form, and that the flag off leaves the shipped 3 s search untouched."""
from __future__ import annotations

import numpy as np
import pytest

from arq.link import DackPhy, _dack_feed
from arq.turn import DetectedAckRx


def _phy(on=True):
    p = DackPhy()
    p.reply_sized_search = on
    return p


def test_default_is_off_and_fixed():
    assert DackPhy.reply_sized_search is True                  # default on since 2026-10-21
    p = DackPhy()
    p.reply_sized_search = False
    p.observe_reply(9.0)
    assert p.window_s == 3.0


def test_first_sample_sets_srtt_plus_four_rttvar():
    p = _phy()
    assert p.window_s == 3.0                      # nothing measured: the shipped width
    p.observe_reply(1.0)
    assert p.window_s == 3.0                      # 1 + 4 * 0.5 = 3.0, the floor holds
    q = _phy()
    q.observe_reply(3.2)                          # the -20 dB H-ceil reply (crawl_expected_end)
    assert q.window_s == pytest.approx(3.2 + 4 * 1.6)


def test_update_is_rfc6298():
    p = _phy()
    for x in (2.0, 4.0):
        p.observe_reply(x)
    rttvar = 0.75 * 1.0 + 0.25 * abs(2.0 - 4.0)
    srtt = 0.875 * 2.0 + 0.125 * 4.0
    assert p.window_s == pytest.approx(min(12.0, srtt + 4 * rttvar))


def test_miss_doubles_to_the_cap_and_a_reply_clears_it():
    p = _phy()
    p.observe_miss()
    assert p.window_s == 6.0
    for _ in range(5):
        p.observe_miss()
    assert p.window_s == DackPhy.REPLY_SIZED_CAP_S
    p.observe_reply(0.5)
    assert p.window_s == 3.0


@pytest.mark.parametrize("bad", [None, float("nan"), -1.0])
def test_unusable_samples_are_ignored(bad):
    p = _phy()
    p.observe_reply(bad)
    assert p._srtt is None


class _Link:
    def __init__(self, armed, reply_at=None):
        self.dack_phy = _phy()
        self.detected_ack_armed_fn = lambda: armed
        self.last_reply_at_s = reply_at


def test_feed_counts_only_armed_windows():
    lk = _Link(armed=False)
    _dack_feed(lk, [None])
    assert lk.dack_phy.window_s == 3.0
    lk = _Link(armed=True)
    _dack_feed(lk, [None])
    assert lk.dack_phy.window_s == 6.0


def test_feed_takes_the_detection_lag_over_a_coded_start():
    lk = _Link(armed=True, reply_at=0.4)
    lk.dack_phy.last_lag_s = 3.2
    _dack_feed(lk, [DetectedAckRx(1)])
    assert lk.dack_phy._srtt == pytest.approx(3.2)
    lk = _Link(armed=True, reply_at=0.4)
    _dack_feed(lk, [object()])
    assert lk.dack_phy._srtt == pytest.approx(0.4)


def test_detect_hears_a_late_ack_only_with_the_wider_window():
    """A clean ACK of the shortest design length (the first one tried) starting 4.5 s in: the fixed
    3 s search misses it, the reply-sized window after one 3.2 s sample (9.6 s) finds the right code
    at its lag."""
    from modem.detected_ack import DESIGN_POINTS
    p = _phy()
    a = p.ack(min(c for _, c in DESIGN_POINTS)).audio(2)
    x = np.concatenate([np.zeros(int(4.5 * p.KEY_FS)), a, np.zeros(int(1.0 * p.KEY_FS))])
    rng = np.random.default_rng(1)
    x = x + 1e-3 * rng.standard_normal(x.size)
    fixed = _phy(on=False)
    assert fixed.detect(None, x, p.KEY_FS) is None
    p.observe_reply(3.2)
    assert p.detect(None, x, p.KEY_FS) == 2
    assert p.last_lag_s == pytest.approx(4.5, abs=0.01)


@pytest.mark.parametrize("chips", [4096, 8192, 24576])
def test_a_strong_long_ack_reads_its_own_code(chips):
    """Defect 2026-10-19: shortest-first returned a shorter length's wrong code on a strong long ACK
    (8192 chips: [3, 5, 5, 7] for codes 0-3 at a 1e-3 noise floor). Every code must read back."""
    p = DackPhy()
    rng = np.random.default_rng(1)
    for code in range(4):
        a = p.ack(chips).audio(code)
        x = np.concatenate([np.zeros(int(1.0 * p.KEY_FS)), a, np.zeros(int(1.0 * p.KEY_FS))])
        x = x + 1e-3 * rng.standard_normal(x.size)
        assert p.detect(None, x, p.KEY_FS) == code


def test_the_link_property_reaches_its_dack_phy():
    from arq.link import AdaptiveLink
    lk = AdaptiveLink()
    assert lk.reply_sized_search is True
    lk.reply_sized_search = False
    assert lk.dack_phy.reply_sized_search is False and DackPhy.reply_sized_search is True


def test_a_repeated_search_over_the_same_audio_runs_once():
    """S-span (2026-10-20): the loop's repeated `receive` calls over one window must not re-run the search."""
    import time
    p = DackPhy()
    x = 0.003 * np.random.default_rng(2).standard_normal(int(30 * p.KEY_FS))
    t = time.process_time()
    assert p.detect(None, x, p.KEY_FS) is None
    first = time.process_time() - t
    t = time.process_time()
    for _ in range(4):
        assert p.detect(None, x, p.KEY_FS) is None
    assert time.process_time() - t < 0.2 * first


def test_the_cache_never_hides_a_new_ack():
    """A span that changes (more audio, or other samples) is searched afresh, so a reply in it is heard."""
    from modem.detected_ack import DESIGN_POINTS
    p = DackPhy()
    rng = np.random.default_rng(3)
    quiet = 1e-3 * rng.standard_normal(int(20 * p.KEY_FS))
    assert p.detect(None, quiet, p.KEY_FS) is None
    a = p.ack(min(c for _, c in DESIGN_POINTS)).audio(1)
    loud = quiet.copy()
    loud[int(1.0 * p.KEY_FS):int(1.0 * p.KEY_FS) + a.size] += a
    assert p.detect(None, loud, p.KEY_FS) == 1

