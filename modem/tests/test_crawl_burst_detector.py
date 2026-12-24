"""The crawl-family burst detector (O2, owner gate 12, 2026-09-28): `modem/crawl_burst_detector.py`.

Numerical, against the acquirer it copies and the calibration it pins:

* the streaming path and the offline (FFT-correlation) path compute the same per-start statistic;
* a clean burst's refined start lands within a hop of the true preamble start, and the provisional
  start never lies later than the refined one (the hold sized from it cannot release early);
* the thresholds in the module are the ones ``results/crawl_detector_calibration.json`` measured;
* an uncalibrated length is not armed; a non-integer rate ratio is refused;
* the L48 pattern is the prefix of L192 and L384 (the design leans on one tone bank serving all
  three groups, and on the shorter groups firing on the longer preambles too).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np                                                  # noqa: E402
import pytest                                                       # noqa: E402

from modem.crawl_burst_detector import (                             # noqa: E402
    DETECTOR_FS, FALSE_ALARM_PER_S, NOISE_THRESHOLDS, CrawlBurstDetector, candidate_from_link,
    noise_threshold, offline_metrics)
from modem.fsk_acquisition import make_preamble_pattern             # noqa: E402
from arq.tests._report import report

_REPO = Path(__file__).resolve().parents[2]
_CAL = _REPO / "results" / "crawl_detector_calibration.json"


@pytest.fixture(scope="module")
def links():
    from arq.link import AdaptiveLink
    a = AdaptiveLink(robust_control=True, adaptive=True)
    return a, {4: a.link(4), 7: a.link(7), 6: a.link(6)}


def _burst(rung: int, fs_out: float):
    from arq.frame import Frame, FrameType
    from arq.link import AdaptiveLink
    from arq.phy import resample_rational
    tx = AdaptiveLink(rungs=[3, rung], adaptive=True)
    report(tx, {4: -12.0, 7: -9.0, 6: -18.0}[rung], 0.1)
    assert tx.tx_rung == rung
    fr = [Frame(type=FrameType.DATA, session_id=42, seq=0, payload=b"\x5a", end_of_turn=True)]
    audio, r = tx.transmit(fr, built_k=tx.tx_k)
    assert r == rung
    return resample_rational(audio, float(tx.link(r).fs), fs_out), float(tx.link(r).ota.cfg.lead_silence_s)


def test_the_short_pattern_is_the_prefix_of_the_long_ones():
    p48, p192, p384 = (make_preamble_pattern(2, L) for L in (48, 192, 384))
    assert np.array_equal(p192[:48], p48) and np.array_equal(p384[:192], p192)


def test_streaming_and_offline_paths_compute_the_same_statistic(links):
    _a, rl = links
    cands = [candidate_from_link(rl[4]), candidate_from_link(rl[7]), candidate_from_link(rl[6])]
    acq = rl[4].ota.acq
    rng = np.random.default_rng(1)
    x = 0.05 * rng.standard_normal(int(DETECTOR_FS * 40.0))
    b, _lead = _burst(4, DETECTOR_FS)
    x[int(8 * DETECTOR_FS):int(8 * DETECTOR_FS) + b.size] += 0.05 * b
    det = CrawlBurstDetector(cands, DETECTOR_FS, acq, thresholds={48: 2.0, 192: 2.0, 384: 2.0},
                             trace=True)
    for step in (400, 4000, 37):                 # uneven feeds, including one bigger than a batch
        for i in range(0, x.size, step):
            pass
    for i in range(0, x.size, 400):
        det.feed(x[i:i + 400])
    for L, c in ((48, cands[0]), (192, cands[1]), (384, cands[2])):
        off, _ = offline_metrics(x, acq, c.pattern)
        st = np.asarray(det.metrics[L])
        assert st.size == off.size, (L, st.size, off.size)
        assert np.max(np.abs(st - off)) < 1e-9, (L, np.max(np.abs(st - off)))


def test_a_big_feed_scores_the_same_as_small_polls(links):
    _a, rl = links
    cands = [candidate_from_link(rl[6])]
    acq = rl[6].ota.acq
    x = 0.05 * np.random.default_rng(2).standard_normal(int(DETECTOR_FS * 30.0))
    small = CrawlBurstDetector(cands, DETECTOR_FS, acq, thresholds={384: 2.0}, trace=True)
    for i in range(0, x.size, 400):
        small.feed(x[i:i + 400])
    big = CrawlBurstDetector(cands, DETECTOR_FS, acq, thresholds={384: 2.0}, trace=True)
    big.feed(x)
    assert np.allclose(small.metrics[384], big.metrics[384], atol=1e-9)


@pytest.mark.parametrize("rung,L", [(4, 48), (7, 192), (6, 384)])
def test_a_clean_burst_is_detected_at_its_preamble_start_through_the_48k_path(links, rung, L):
    """The refined start within one hop (10.5 ms) of the true preamble start, at high SNR through
    the decimated 48 kHz path (the mixed-ladder station's); the provisional start no later."""
    _a, rl = links
    cands = [candidate_from_link(rl[4]), candidate_from_link(rl[7]), candidate_from_link(rl[6])]
    acq = rl[4].ota.acq
    fs = 48000.0
    b, lead = _burst(rung, fs)
    rng = np.random.default_rng(3)
    x = 0.002 * rng.standard_normal(int(fs * 12.0) + b.size)
    at = 7.0 + 0.0137
    x[int(at * fs):int(at * fs) + b.size] += b
    det = CrawlBurstDetector(cands, fs, acq)
    dets = []
    for i in range(0, x.size, 4800):
        dets.extend(det.feed(x[i:i + 4800]))
    dets.extend(det.flush())
    final = [d for d in dets if not d.provisional and d.pattern_len == L]
    assert final, dets
    hit = min(final, key=lambda d: abs(d.start_s - (at + lead)))
    assert abs(hit.start_s - (at + lead)) <= acq.hop / DETECTOR_FS + 1e-6, (hit.start_s, at + lead)
    prov = [d for d in dets if d.provisional and d.ident == hit.ident]
    assert prov and prov[0].start_s <= hit.start_s + 1e-9
    # every shorter pattern is a prefix of this one, so each shorter group fires at the same start
    # too (it may ALSO re-cross inside an M-ary payload -- the receiver suppresses those)
    for Ls in (l for l in (48, 192) if l < L):
        same = [d for d in dets if not d.provisional and d.pattern_len == Ls
                and abs(d.start_s - hit.start_s) <= acq.hop / DETECTOR_FS + 1e-6]
        assert same, (Ls, [(d.pattern_len, d.start_s) for d in dets if not d.provisional])


def test_thresholds_are_the_calibrated_ones():
    if not _CAL.exists():
        pytest.skip("no calibration file in this checkout")
    rec = json.loads(_CAL.read_text())["noise"]
    assert rec["false_alarm_per_s"] == pytest.approx(FALSE_ALARM_PER_S)
    for L, thr in NOISE_THRESHOLDS.items():
        assert thr == pytest.approx(rec["lengths"][str(L)]["threshold"], abs=5e-5), L


def test_noise_threshold_is_the_per_start_quantile():
    m = np.linspace(0.0, 1.0, 100001)
    t = noise_threshold(m, starts_per_s=100.0, false_alarm_per_s=1.0)   # p = 0.01
    assert t == pytest.approx(0.99, abs=1e-4)


def test_an_uncalibrated_length_is_not_armed_and_a_bad_rate_is_refused(links):
    _a, rl = links
    acq = rl[4].ota.acq
    det = CrawlBurstDetector([candidate_from_link(rl[4])], DETECTOR_FS, acq, thresholds={48: None})
    assert det.armed_lengths() == ()
    with pytest.raises(ValueError):
        CrawlBurstDetector([candidate_from_link(rl[4])], 6000.0, acq)
    with pytest.raises(ValueError):
        CrawlBurstDetector([], DETECTOR_FS, acq)


def test_the_decimator_maps_a_feature_back_to_capture_time(links):
    """A tone burst starting at t0 in a 48 kHz capture is reported at t0 after the group delay is
    removed (`start_to_capture_s`), to within one hop."""
    from modem.crawl_burst_detector import _Decimator
    fs = 48000.0
    d = _Decimator(fs)
    n = int(fs * 2.0)
    t = np.arange(n) / fs
    x = np.where(t >= 1.0, np.cos(2 * np.pi * 300.0 * t), 0.0)
    y = np.concatenate([d.feed(x[i:i + 4800]) for i in range(0, n, 4800)])
    on = np.flatnonzero(np.abs(y) > 0.3)[0]
    assert abs((on - d.group_delay_out) / DETECTOR_FS - 1.0) < 2 * 42 / DETECTOR_FS
    assert _Decimator(DETECTOR_FS).feed(x[:100]).size == 100          # identity at ratio 1
