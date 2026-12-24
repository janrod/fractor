"""BACKLOG 2u D4 (owner GO 2026-11-29): a robust frame located and missed is answered at its end, not at the ceiling.

On the bench (s334, `docs/bench_results/r14_onair_losses_2026-11-29.md` section 3) a rung-14 frame lost to a capture
slip held the responder's window to its 89 s ceiling, its reply ran past the sender's reply window, and the two
stations keyed into each other for four rounds. ARDOP's IRS answers a frame it failed to decode at that frame's end;
so does this receiver now, when the frame's payload is on the air (`SplitBaudLink.payload_presence`) and its
detection started where the peer's burst starts. Noise and a false detection keep the ceiling
(`test_crawl_burst_detector_rx.py`).
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np                                                  # noqa: E402

from arq.frame import Frame, FrameType                              # noqa: E402
from arq.link import AdaptiveLink                                   # noqa: E402
from arq.phy import RungLink, resample_rational                     # noqa: E402
from arq.streaming_rx import MISSED_FRAME_PRESENCE_Z, StreamingReceiver  # noqa: E402
from arq.turn import TurnAction                                     # noqa: E402
from arq.tests.test_crawl_burst_detector_rx import FS, _capture, _in_session_pair  # noqa: E402


def _frame(rung: int, cut_payload: bool):
    a = AdaptiveLink(robust_control=True)
    tx = a.link(rung)
    f = Frame(type=FrameType.DATA, session_id=42, end_of_turn=True, burst_len=1, rate_idx=rung, payload=b"x" * 40)
    audio = np.asarray(tx.transmit_burst([f.to_bits(tx.k)]), float)
    if cut_payload:
        # The bench's slip in its simplest form: the preamble intact, the payload undecodable (its last 80% gone).
        ota = tx.ota
        lead = int(round(ota.cfg.lead_silence_s * tx.fs))
        cut = lead + int(ota.preamble_samples) + int(ota.payload_samples) // 5
        audio[cut:lead + int(ota.preamble_samples) + int(ota.payload_samples)] = 0.0
    return tx, audio


def _window(audio, tx, listen_s: float, rung: int, snr4k_db: float = -3.0, report_db: float | None = None):
    b = AdaptiveLink(robust_control=True)
    b.engage_robust_establishment()
    sess = _in_session_pair(b)
    for snr in ([report_db] if report_db is not None else np.arange(-16.0, 6.0, 0.25)):
        b._reported_snr = float(snr)
        if b.rx_rung == rung:
            break
    assert b.rx_rung == rung and not sess.expects_control
    a48 = resample_rational(audio, float(tx.fs), FS)
    off = 1.0
    end = off + a48.size / FS
    rx = StreamingReceiver(b, sess)
    cap = _capture(a48, FS, snr4k_db=snr4k_db, duration_s=end + 80.0, at_s=off, seed=5)
    return rx.capture_burst(cap, TurnAction(listen_s=listen_s), 0.5), end, rx


def test_a_located_frame_that_misses_is_answered_at_its_end_not_at_the_ceiling():
    """The bench's case: the commanded rung-14 frame (one block a turn), its payload cut, at -10 dB@4k."""
    tx, audio = _frame(14, cut_payload=True)
    burst, end, rx = _window(audio, tx, listen_s=80.0, rung=14, snr4k_db=-10.0)
    assert not any(h is not None for h in burst.heard)                 # the frame did not decode
    assert burst.burst_end_reason == "missed_frame", burst.burst_end_reason
    assert float(burst.elapsed_at_stop_s) - end <= 2.0, float(burst.elapsed_at_stop_s) - end
    assert rx.acct.missed_frame_resolutions == 1
    z = [p[3] for p in rx._window_trace.get("presence", [])]
    assert z and max(z) >= MISSED_FRAME_PRESENCE_Z, z


def test_payload_presence_reads_a_frame_far_above_noise_and_noise_near_zero():
    """The discriminator on its own: a rung-14 frame at -12 dB@4k against noise alone (`sim`; on the bench's dumps
    rung-14 frames read 65-207 and noise -1.2 to 1.1)."""
    from channel_sim.awgn import snr4k_noise_var
    rl = RungLink(14)
    f = Frame(type=FrameType.DATA, session_id=42, end_of_turn=True, burst_len=1, rate_idx=14, payload=b"y" * 100)
    clean = np.asarray(rl.transmit_burst([f.to_bits(rl.k)]), float)
    p_sig = float(np.mean(clean[np.abs(clean) > 0] ** 2))
    sd = np.sqrt(snr4k_noise_var(p_sig, -12.0, float(rl.fs), band="real"))
    rng = np.random.default_rng(7)
    sig = clean + sd * rng.standard_normal(clean.size)
    noise = sd * rng.standard_normal(clean.size)
    z_sig = rl.ota.payload_presence(sig)
    z_noise = rl.ota.payload_presence(noise)
    assert z_sig >= 4 * MISSED_FRAME_PRESENCE_Z, z_sig
    assert abs(z_noise) < MISSED_FRAME_PRESENCE_Z / 2, z_noise


def test_a_train_rung_keeps_its_ceiling_when_its_frame_misses():
    """Rung 8 trains up to 10 blocks a turn: a missed first block is no evidence the turn is over, so the window keeps
    today's ceiling (the early answer is for single-block rungs)."""
    tx, audio = _frame(8, cut_payload=True)
    burst, end, rx = _window(audio, tx, listen_s=60.0, rung=8)
    assert not any(h is not None for h in burst.heard)
    assert burst.burst_end_reason == "ceiling", burst.burst_end_reason
    assert rx.acct.missed_frame_resolutions == 0


def test_a_whole_frame_still_decodes_and_resolves_as_before():
    tx, audio = _frame(14, cut_payload=False)
    burst, end, rx = _window(audio, tx, listen_s=80.0, rung=14, snr4k_db=-10.0)
    assert any(h is not None and h.type is FrameType.DATA for h in burst.heard)
    assert burst.burst_end_reason != "missed_frame"
    assert rx.acct.missed_frame_resolutions == 0


def test_a_frame_on_the_senders_fallback_rung_decodes_in_the_window_that_commanded_another():
    """D3 (s333 on the bench): the receiver commanded rung 7 and its plan was rungs 7, 3, 5, while the silent sender had
    walked its fade fallback to rung 14. With the fallback decoded from the same preamble at rung 14's own end, the
    frame is heard in that window, not two silent windows later."""
    tx, audio = _frame(14, cut_payload=False)
    burst, end, rx = _window(audio, tx, listen_s=120.0, rung=7, snr4k_db=-10.0, report_db=-10.5)
    assert 14 not in rx.link.rx_pass_plan(False)                       # the plan did not hold the fallback rung
    assert any(h is not None and h.type is FrameType.DATA for h in burst.heard), burst.burst_end_reason
    assert rx.acct.fallback_decodes >= 1
    assert float(burst.elapsed_at_stop_s) - end <= 2.0, float(burst.elapsed_at_stop_s) - end
