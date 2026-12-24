"""G1 D2 (owner 2026-12-08, `docs/reference/prd_g1_receiver_doppler_2026-12-08.md`): the command's Doppler operand
falls back to this end's own reading only after two consecutive receive windows each decoded two or more coherent
frames and agree within 0.05 Hz. Measured: `docs/bench_results/g1_d2_2026-12-08.md` (`stack-sim` lockstep)."""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

from arq.frame import DOPPLER_UNKNOWN, quantize_doppler, quantize_snr   # noqa: E402
from arq.link import AdaptiveLink              # noqa: E402


def _window(link: AdaptiveLink, frames_per_call: list[int], hz: float | None) -> None:
    """One receive window: the frame-driven receiver's decode calls (first frame alone, then the span), then the close."""
    for n in frames_per_call:
        link.last_doppler_hz = hz
        n_open = link._own_dop_win[0] if link._own_dop_win is not None else 0
        link._own_dop_win = (n_open + n, hz)
    link.own_doppler_close_window()


def test_two_agreeing_multi_frame_windows_give_the_larger_reading():
    link = AdaptiveLink(adaptive=True)
    assert link._own_doppler_operand() is None
    _window(link, [1, 3], 0.20)
    assert link._own_doppler_operand() is None            # one window is not two
    _window(link, [1, 5], 0.24)
    assert link._own_doppler_operand() == 0.24            # the worse of the two, within 0.05 Hz


def test_a_disagreeing_single_frame_or_silent_window_withholds_it():
    link = AdaptiveLink(adaptive=True)
    _window(link, [1, 3], 0.20)
    _window(link, [1, 3], 0.30)
    assert link._own_doppler_operand() is None            # 0.10 Hz apart
    _window(link, [1], 0.30)
    assert link._own_doppler_operand() is None            # a one-frame window
    _window(link, [1, 3], 0.30)
    _window(link, [], None)
    assert link._own_doppler_operand() is None            # a window with no coherent decode breaks the run
    _window(link, [1, 3], None)
    _window(link, [1, 3], None)
    assert link._own_doppler_operand() is None            # the tracker has no reading yet


def test_feed_doppler_counts_both_decode_calls_as_one_window():
    """The voided first build kept one entry per decode call, so a window's first-frame decode made every second entry a
    one-frame one and D2 never fired (`g1_d2_2026-12-08.md`)."""
    class _Info:
        def __init__(self, n):
            self.channel_snaps = [(None, 0.1)] * n

    link = AdaptiveLink(adaptive=True)
    link._doppler_tracker.update = lambda s, dt: None
    link._doppler_tracker.estimate = lambda: 0.2
    for _ in range(2):
        link._feed_doppler(_Info(1))
        link._feed_doppler(_Info(4))
        link.own_doppler_close_window()
    assert link._own_dop_hist == [(5, 0.2), (5, 0.2)]
    assert link._own_doppler_operand() == 0.2


def test_the_own_reading_stands_in_only_for_a_missing_report():
    """At +25 dB a report of 0.1 Hz unlocks the top coherent rung and no Doppler does not (`main`'s gate). The own
    reading of 0.1 Hz unlocks it the same where the report carries none; a report present always wins."""
    link = AdaptiveLink(adaptive=True)
    snr_q = quantize_snr(25.0)
    link._own_doppler_operand = lambda: None
    rung_none = link.command_for(snr_q, DOPPLER_UNKNOWN)[0]
    rung_reported = link.command_for(snr_q, quantize_doppler(0.1))[0]
    assert rung_none != rung_reported                     # the gate binds here, so the operand matters
    link._own_doppler_operand = lambda: 0.1
    assert link.command_for(snr_q, DOPPLER_UNKNOWN)[0] == rung_reported
    link._own_doppler_operand = lambda: 9.0               # far past every coherent rung's gate
    assert link.command_for(snr_q, quantize_doppler(0.1))[0] == rung_reported
    assert link.command_for(snr_q, DOPPLER_UNKNOWN)[0] == rung_none
