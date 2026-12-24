"""A detected ACK stands only where the band falls back after its code (defect 2026-11-26,
`docs/bench_results/v9_step1_falsifiers_2026-11-26.md`): the armed despreader returns a code on most coherent DATA
bursts, and a window that resolved on one 1.3 s into a 1.99 s KEEPALIVE keyed DATA into it (`sim`).

Synthetic bands on the receiver's 48 kHz window: white noise, plus a "key-down" of white noise power ``s`` times the
floor's, as wide as the band (a coherent frame and the despreader's code both fill it).
"""
from types import SimpleNamespace

import numpy as np
import pytest

from arq.streaming_rx import StreamingReceiver

FS = 48000.0


def _rx(lag_s, code_s):
    rx = StreamingReceiver.__new__(StreamingReceiver)
    rx.fs = FS
    rx.link = SimpleNamespace(dack_phy=SimpleNamespace(last_lag_s=lag_s, last_code_s=code_s),
                              detected_ack_shapes_s=lambda expect_control: (code_s,))
    rx.sess = SimpleNamespace(expects_control=False)
    return rx


def _band(total_s, keyed, s_lin, seed=1):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(int(total_s * FS))
    for a, b in keyed:
        i, j = int(a * FS), int(b * FS)
        x[i:j] += np.sqrt(s_lin) * rng.standard_normal(j - i)
    return x


@pytest.mark.parametrize("snr_db", [4.0, 0.0, -2.0])
def test_a_code_inside_a_longer_key_down_is_dropped(snr_db):
    s = 10 ** (snr_db / 10)
    buf = _band(3.0, [(0.5, 2.6)], s)                     # a 2.1 s frame; the "code" read at 1.0-1.62 s inside it
    assert _rx(1.0, 0.62)._dack_inside_a_keydown(buf, 0.0, 2.0)


@pytest.mark.parametrize("snr_db", [4.0, 0.0, -2.0])
def test_a_lone_code_stands(snr_db):
    s = 10 ** (snr_db / 10)
    buf = _band(2.2, [(0.6, 1.22)], s)                    # the code alone, then the floor
    assert not _rx(0.6, 0.62)._dack_inside_a_keydown(buf, 0.0, 1.5)


def test_a_deep_code_that_energy_cannot_judge_stands():
    buf = _band(3.0, [(0.5, 2.6)], 10 ** (-12 / 10))      # a frame 12 dB under the band: not clear of the floor
    assert not _rx(1.0, 0.62)._dack_inside_a_keydown(buf, 0.0, 2.0)


def test_a_code_at_the_window_start_is_judged_on_a_short_floor():
    buf = _band(2.0, [(0.5, 1.9)], 1.0)                  # the code read from 0.18 s, the frame from 0.5 s
    assert _rx(0.18, 0.62)._dack_inside_a_keydown(buf, 0.0, 1.0)


def test_too_little_audio_after_the_code_leaves_it_standing():
    buf = _band(1.3, [(0.5, 1.3)], 1.0)
    assert not _rx(0.6, 0.62)._dack_inside_a_keydown(buf, 0.0, 1.25)
    assert _rx(0.6, 0.62)._dack_check_needs_s(0.0) == pytest.approx(0.6 + 0.62 + 0.02 + 0.08)


def _muted_lead(buf, lead_s=0.15):
    """The window opens while this station's capture is still muted after its own key-down: exact zeros first."""
    buf = np.array(buf, dtype=float)
    buf[: int(lead_s * FS)] = 0.0
    return buf


def test_a_deep_lone_code_after_a_muted_lead_in_stands():
    """Defect 2026-12-01 (real-time stack-sim, -12.5 dB@4k, `docs/bench_results/dack_muted_floor_2026-12-01.md`): the
    window opened on 0.11-0.15 s of exact zeros (the capture muted after the station's own key-down), the 10th
    percentile of the 50 ms floor blocks read 0, every code was "clear" of that floor and the noise after it "kept the
    band keyed": 18 true detected ACKs dropped in one session, each a resend and a 53 s ceiling. The muted capture is
    not the band; measured on the live samples, a deep code is not clear of the floor and stands."""
    buf = _muted_lead(_band(7.0, [(1.0, 5.5)], 10 ** (-11 / 10)))
    assert not _rx(1.0, 4.5)._dack_inside_a_keydown(buf, 0.0, 6.2)


def test_a_code_inside_a_longer_key_down_is_still_dropped_after_a_muted_lead_in():
    buf = _muted_lead(_band(3.0, [(0.5, 2.6)], 1.0))
    assert _rx(1.0, 0.62)._dack_inside_a_keydown(buf, 0.0, 2.0)


def _quiet_lead(buf, lead_s=0.06, under_db=36.0):
    """The window opens while the rig's receiver recovers from this station's own key-down: near-silent, not exact
    zeros (RF-bench s380 window 7: 60 ms at -86 dB under a -50 dB band)."""
    buf = np.array(buf, dtype=float)
    buf[: int(lead_s * FS)] *= 10 ** (-under_db / 20)
    return buf


@pytest.mark.parametrize("lag_s", [0.1, 0.2, 0.4])
def test_a_deep_lone_code_after_a_quiet_rig_lead_in_stands(lag_s):
    """BACKLOG 2z (RF-bench s380, 2026-12-03 evening): the IC-7300's window opened on 60 ms of near-silence, the code
    keyed ~0.2 s in, and of the 2-8 floor blocks before it the 10th percentile was the silent one: the floor read ~36 dB
    low, the noise after the code "kept the band keyed", and the true detected ACK was dropped three times (a 52 s
    ceiling and a retransmit). Exact zeros only (2w) did not cover it; this fails on `main` before the fix."""
    buf = _quiet_lead(_band(lag_s + 6.0, [(lag_s, lag_s + 4.5)], 10 ** (-14 / 10)))
    assert not _rx(lag_s, 4.5)._dack_inside_a_keydown(buf, 0.0, lag_s + 5.5)


def test_a_code_inside_a_longer_key_down_is_still_dropped_after_a_quiet_lead_in():
    buf = _quiet_lead(_band(3.0, [(0.5, 2.6)], 1.0))
    assert _rx(1.0, 0.62)._dack_inside_a_keydown(buf, 0.0, 2.0)
