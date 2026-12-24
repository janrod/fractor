"""Block trains on the robust rungs (`docs/reference/prd_turn_layer_2026-11-09.md` §3.3, Step 0a).

N code blocks behind one preamble: block 1 decoded as a lone frame, block j chained one payload period after block
j − 1 and tracked within the two clocks' drift bound. Known-good inputs first: a clean train must decode bit-exact on
a common clock and under the clock offsets two sound cards produce, and N = 1 must be today's frame, unchanged.
"""
from __future__ import annotations

import numpy as np
import pytest
from scipy.signal import resample

from arq.frame import Frame, FrameType
from arq.phy import RungLink
from arq.tests._report import report


def _train(rung: int, n: int, seed: int = 1):
    rng = np.random.default_rng(seed)
    L = RungLink(rung)
    frames = [Frame(FrameType.DATA, seq=108 * j, session_id=1,
                    payload=bytes(rng.integers(0, 256, 108, dtype=np.uint8))) for j in range(n)]
    bits = [f.to_bits(L.k) for f in frames]
    return L, bits, L.transmit_burst(bits), rng


def _received(audio, ppm: float, rng):
    x = audio if ppm == 0 else resample(audio, int(round(audio.size * (1 + ppm * 1e-6))))
    return np.concatenate([np.zeros(4000), x + 1e-3 * rng.standard_normal(x.size), np.zeros(2000)])


def _exact(L, rx, bits) -> int:
    return sum(r.bits is not None and np.array_equal(np.asarray(r.bits)[:L.k], b) for r, b in zip(rx, bits))


def test_a_robust_rung_carries_a_train_of_at_most_31_blocks():
    L = RungLink(8)
    assert L.max_burst_frames == RungLink.ROBUST_TRAIN_CAP == 31
    with pytest.raises(ValueError, match="at most 31"):
        L.transmit_burst([np.zeros(L.k, dtype=int)] * 32)


def test_a_train_keys_one_preamble_and_n_payloads():
    L, bits, audio, _ = _train(8, 10)
    o = L.ota
    expect = o.cfg.lead_silence_s + o.cfg.tail_silence_s + (o.preamble_samples + 10 * o.payload_samples) / L.fs
    assert audio.size / L.fs == pytest.approx(expect, abs=1.0 / L.fs)


@pytest.mark.parametrize("rung, n", [(8, 10), (9, 5), (7, 3)])
@pytest.mark.parametrize("ppm", [0.0, 100.0, -100.0, 200.0, -200.0])
def test_a_clean_train_decodes_bit_exact_under_clock_offset(rung, n, ppm):
    """Two sound cards at ±50 ppm each give up to ±100 ppm; the tracker is sized for 150 and holds at 200."""
    L, bits, audio, rng = _train(rung, n)
    rx, _info = L.receive_burst(_received(audio, ppm, rng), n)
    assert _exact(L, rx, bits) == n


def test_tracking_is_what_holds_the_train_at_100_ppm(monkeypatch):
    """Without the per-block tracker (anchoring only on failures, the first build) rung 8's tenth block is 20 samples
    late of a 20-sample symbol at +100 ppm and the timing metric aliases a symbol away: 4 of 10 decoded."""
    from modem.split_baud import SplitBaudLink
    L, bits, audio, rng = _train(8, 10)
    x = _received(audio, 100.0, rng)
    assert _exact(L, L.receive_burst(x, 10)[0], bits) == 10
    monkeypatch.setattr(SplitBaudLink, "track_offset", lambda self, corrected, start, window: 0)
    assert _exact(L, L.receive_burst(x, 10)[0], bits) < 10


def test_one_block_is_todays_frame():
    """N = 1 takes the lone-frame path: the same audio as the split-baud link's own frame, and it decodes."""
    rng = np.random.default_rng(3)
    f = Frame(FrameType.DATA, seq=7, session_id=1, payload=bytes(rng.integers(0, 256, 108, dtype=np.uint8)))
    L = RungLink(8)
    bits = f.to_bits(L.k)
    audio = L.transmit_burst([bits])
    assert np.array_equal(audio, L.ota.transmit(bits))
    x = np.concatenate([np.zeros(4000), audio + 0.05 * rng.standard_normal(audio.size), np.zeros(2000)])
    assert np.array_equal(L.receive_burst(x, 1)[0][0].bits, bits)


@pytest.mark.parametrize("detector", [False, True])
def test_the_streaming_receiver_hears_every_block_of_a_train(monkeypatch, detector):
    """A five-block rung-8 train (Burst Len announced, end-of-turn on the last) captured live: the detector's decode at
    the first block's end holds the window to the train's announced end and decodes the span again there, so every
    block arrives, not only the first (the held window returned its first decode unchanged before)."""
    from arq.link import AdaptiveLink
    from arq.phy import resample_rational
    from arq.streaming_rx import StreamingReceiver
    from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
    from channel_sim.awgn import snr4k_noise_var
    from radio.streaming import MockStreamingCapture, ScriptedEmission
    fs = 48000.0
    rng = np.random.default_rng(5)
    tx = AdaptiveLink(rungs=[3, 8], adaptive=True)
    report(tx, -3.0, 0.1)
    assert tx.tx_rung == 8
    frames = [Frame(FrameType.DATA, session_id=42, seq=108 * j, burst_len=5, end_of_turn=(j == 4),
                    payload=bytes(rng.integers(0, 256, 108, dtype=np.uint8))) for j in range(5)]
    audio, r = tx.transmit(frames, built_k=tx.tx_k)
    assert r == 8
    audio = resample_rational(audio, float(tx.link(r).fs), fs)
    at, end = 0.6, 0.6 + audio.size / fs
    link = AdaptiveLink(rungs=[3, 8], adaptive=True)
    link._reported_snr = -3.0
    assert link.rx_rung == 8
    cfg = TurnConfig(frame_airtime_s=link.link(3).frame_airtime_s, k_of_rate=lambda q: link.link(q).k,
                     airtime_of_rate=link.rung_worst_frame_airtime_s)
    sess = TurnSession(TurnRole.INITIATOR, session_id=42, k=link.k, config=cfg)
    sess.start()
    rx = StreamingReceiver(link, sess, crawl_detector=detector)
    std = float(np.sqrt(snr4k_noise_var(float(np.mean(audio ** 2)), 1.0, fs, band="real")))
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(at, audio)], duration_s=end + 40.0,
                               noise_std=std, seed=3)
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    cap.start()
    burst = rx.capture_burst(cap, TurnAction(listen_s=end + 30.0), 0.5)
    heard = [f for f in burst.heard if f is not None]
    assert [f.payload for f in heard] == [f.payload for f in frames], (len(heard), burst.burst_end_reason)
    assert float(burst.elapsed_at_stop_s) >= end - 0.5


def _first_train_after_connect(n: int = 10):
    """A full ``n``-block rung-8 train into a window whose ceiling is still the CONNECT's (7.28 s, as stack-sim logged
    it at -2 dB@4k): the window has not learned the peer's turn, so only the capture arena decides what is heard."""
    from arq.link import AdaptiveLink
    from arq.phy import resample_rational
    from arq.streaming_rx import StreamingReceiver
    from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession, TurnState
    from channel_sim.awgn import snr4k_noise_var
    from radio.streaming import MockStreamingCapture, ScriptedEmission
    fs = 48000.0
    rng = np.random.default_rng(6)
    tx = AdaptiveLink(rungs=[3, 8], adaptive=True)
    report(tx, -3.0, 0.1)
    frames = [Frame(FrameType.DATA, session_id=42, seq=108 * j, burst_len=n, end_of_turn=(j == n - 1),
                    payload=bytes(rng.integers(0, 256, 108, dtype=np.uint8))) for j in range(n)]
    audio, r = tx.transmit(frames, built_k=tx.tx_k)
    audio = resample_rational(audio, float(tx.link(r).fs), fs)
    at, end = 0.6, 0.6 + audio.size / fs
    link = AdaptiveLink(rungs=[3, 8], adaptive=True)
    link._reported_snr = -3.0
    cfg = TurnConfig(frame_airtime_s=link.link(3).frame_airtime_s, k_of_rate=lambda q: link.link(q).k,
                     airtime_of_rate=link.rung_worst_frame_airtime_s)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    sess.state = TurnState.LISTENING            # in session: the CONNECT has been answered
    rx = StreamingReceiver(link, sess, crawl_detector=True, commanded_ceiling=False)
    std = float(np.sqrt(snr4k_noise_var(float(np.mean(audio ** 2)), 1.0, fs, band="real")))
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(at, audio)], duration_s=end + 40.0,
                               noise_std=std, seed=3)
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    cap.start()
    burst = rx.capture_burst(cap, TurnAction(listen_s=7.28), 0.5)
    return [f for f in burst.heard if f is not None], frames, end


def test_the_first_train_after_a_connect_is_heard_to_its_end(monkeypatch):
    """Under the layer the capture arena covers the longest turn the peer may key (`turn_layer.plan_turn_s`), so
    the first train after a CONNECT, before any window has learned its length, arrives whole. Stack-sim 2026-11-09 at
    -2 dB@4k: the arena was sized for a 15 s burst, the 57 s train was cut at 36 s with 5 of 9 blocks, and the
    initiator waited out its reply timeout and resent (~90 s)."""
    heard, frames, end = _first_train_after_connect()
    assert end > 50.0
    assert [f.payload for f in heard] == [f.payload for f in frames], len(heard)


def test_only_a_window_that_decodes_a_train_rung_widens_its_arena(monkeypatch):
    """The bound is the decode plan's, not the ladder's: an idle window (a CONNECT wait) and an in-session window
    decoding only single-block rungs keep today's ``max_burst_s``. Ladder-wide, a noise detection held an idle CONNECT
    window 60.6 s past its 3.2 s ceiling (stack-sim 2026-11-09, -6 dB@4k), and in-session windows 50-60 s past theirs."""
    from arq.link import AdaptiveLink
    from arq.streaming_rx import StreamingReceiver
    from arq.turn import TurnConfig, TurnRole, TurnSession, TurnState
    link = AdaptiveLink(rungs=[3, 8, 9], adaptive=True)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=TurnConfig())
    rx = StreamingReceiver(link, sess)
    base = float(sess.cfg.max_burst_s)
    link._reported_snr = -3.0                    # commands rung 8, which flies trains
    assert sess.is_idle and rx._peer_burst_bound_s() == base
    sess.state = TurnState.LISTENING
    assert rx._peer_burst_bound_s() > 50.0
    deep = AdaptiveLink(rungs=[3, 8, 9], adaptive=True)
    deep._reported_snr = -6.0                    # commands rung 9 (one block a turn): the plan is (9, 3)
    rx2 = StreamingReceiver(deep, sess)
    assert 8 not in deep.rx_pass_plan(False) and rx2._peer_burst_bound_s() == base


def test_a_linger_window_does_not_wait_out_the_peers_turn(monkeypatch):
    """Linger windows only catch a repeated DISCONNECT: the peer's full turn must not price them (stack-sim 2026-11-09:
    four 28-60 s linger windows kept a responder on the air 205 s past teardown against v7's ~60 s)."""
    from arq.turn import TurnConfig, TurnRole, TurnSession, TurnState
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=96, config=TurnConfig())
    sess.turn_layer_peer_turn_s = 57.4
    sess.state = TurnState.LISTENING
    active = sess._listen_for(1)
    sess.state = TurnState.LINGER
    linger = sess._listen_for(1)
    assert active > 57.4 > linger


@pytest.mark.parametrize("df", [0.0, 0.3, -0.9, 1.4])
def test_a_train_blocks_residual_cfo_is_measured_from_its_decisions(df):
    """BACKLOG 2g: a later train block's residual CFO, from the decision-directed channel fit's phase advance one window
    apart, is the offset applied (closed form: a two-path channel across rung 7's tone comb, the decided tones'
    matched-filter outputs rotated by ``df``, noise at 10 dB per symbol); unambiguous to ±1.7 Hz. Below
    ``DD_CFO_MIN_HZ`` the block is left exactly as it was."""
    from modem.split_baud import DD_CFO_MIN_HZ
    ota = RungLink(7).ota
    fsk = ota.fsk
    rng = np.random.default_rng(3)
    ns, m = 600, fsk.tone_hz.size
    tones = rng.integers(0, m, ns)
    h = (1.0 * np.exp(-2j * np.pi * fsk.tone_hz * 0.0)
         + 0.6 * np.exp(1j * 0.7) * np.exp(-2j * np.pi * fsk.tone_hz * 1.0e-3))      # two paths, 1 ms apart
    rot = np.exp(2j * np.pi * df * np.arange(ns) / fsk.effective_baud)
    noise = (rng.standard_normal((ns, m)) + 1j * rng.standard_normal((ns, m))) * np.sqrt(0.05)
    r = noise.copy()
    r[np.arange(ns), tones] += h[tones] * rot
    assert ota.residual_cfo_hz(r, tones) == pytest.approx(df, abs=0.03)
    out = ota._remove_residual_cfo(r, tones)
    if abs(df) < DD_CFO_MIN_HZ:
        assert out is r
    else:
        assert abs(ota.residual_cfo_hz(out, tones)) < 0.03
