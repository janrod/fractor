"""A detected-ACK search on a window with no audio left finds no code; it must not raise (defect 2026-11-27).

Stack-sim, the −13 dB fade on `moderate`, seed 2 (`docs/bench_results/v9_r3_step2_2026-11-26.md`, the night's runs):
the initiator's station died at ~826 s inside `DackPhy.detect`, `scipy.signal.hilbert` on zero samples ("N must be
positive"), after `pre_receive` trimmed a span that was all the peer's CW ID. With a carrier offset measured the
detector de-rotates before it looks at the length. The peer then answered six times to a dead station (`stack-sim`).
"""
import numpy as np

from arq.link import AdaptiveLink


def _link():
    link = AdaptiveLink()
    link.last_cfo_hz = 7.5                       # a measured offset: the path that de-rotates
    link.detected_ack_armed_fn = lambda: True
    return link


def test_the_search_on_no_audio_finds_no_code():
    link = _link()
    assert link.dack_phy.detect(link, np.zeros(0), 48000.0) is None


def test_a_dack_only_receive_of_an_empty_span_hears_nothing():
    link = _link()
    heard, snr, rung = link.receive(np.zeros(0), 1, fs=48000.0, dack_only=True)
    assert heard == [] and not np.isfinite(snr)


def test_a_receive_whose_span_trims_to_nothing_hears_nothing():
    link = _link()
    link.pre_receive = lambda audio, fs: np.zeros(0)          # the CW-ID trim leaving no audio
    heard, snr, rung = link.receive(np.random.default_rng(1).standard_normal(48000), 1, fs=48000.0, dack_only=True)
    assert heard == []
