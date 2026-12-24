"""A burst whose LAST frame is lost ends at its announced end, not at the listen ceiling (2026-10-02).

`RF-bench`, FTX-1F -> IC-7300 at ~0 dB@4k: 13 of 34 bursts were decoded 6-8/8 and the window still
ran 4-21 s past the burst, because `end_of_turn` rides the last frame only -- when that frame was
lost, the carrier drop's speculative decode found no handoff, the drop was taken for a mid-burst
fade, and the window waited out its ceiling (`docs/reference/prd_late_reply_2026-10-02.md`).

Reproduced here: the final frame of an 8-frame rung-3 burst is replaced at the source by noise of the same power.
The frame-driven receiver decodes the burst at its announced end (`prd_frame_driven_receiver_2026-11-22.md`), so the
window ends there; the other cases pin that nothing changes when the handoff is present (F1) and that a lost MIDDLE
frame never stops a burst early (F3).
"""
import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.streaming_rx import StreamingReceiver
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
from arq.wallclock_sim import RadioChannel, WallClockStreamingCapture, build_stations


@pytest.fixture(autouse=True)
def _uncapped_anchor(monkeypatch):
    """These fixtures feed multi-frame rung-3 DATA bursts to a receiver whose session is still IDLE, a shortcut no
    deployed station sees (DATA arrives in CONNECTED windows). R-anchor's slot cap (default 2 since 2026-10-21) applies
    to idle and control windows, so the shortcut needs the uncapped anchor pass these tests were written against."""
    monkeypatch.setattr(AdaptiveLink, "anchor_slot_cap", None)

N = 8
CEILING_S = 25.0


def _run(jam: str | None, scheduled: bool = False, blind: bool = False,
         monkeypatch=None, in_session: bool = True, carrier_line: bool = True, emit: bool = True):
    if blind:
        # The tracker as a co-channel carrier leaves it on the bench: it never latches, so no
        # burst end is ever seen (`prd_late_reply_2026-10-02.md` part c).
        import arq.streaming_rx as srx
        monkeypatch.setattr(srx._CarrierTracker, "update", lambda self, rms, elapsed: None)
        # ...and the carrier that blinds it, as the line detector would see it (the detector
        # itself is tested on synthetic audio below).
        monkeypatch.setattr(srx.StreamingReceiver, "_narrowband_line",
                            lambda self, buf: carrier_line)
    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=N, rungs=[3])
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 100,
                    burst_len=N, end_of_turn=(i == N - 1)) for i in range(N)]
    audio, _ = a.link.transmit(frames, built_k=a.link.link(3).k)
    fs = a.fs
    burst_s = audio.size / fs
    if jam is not None:
        # Destroy ONE frame at the source: replace its samples with noise of the same power, so
        # the energy the carrier tracker sees is unchanged and only that frame cannot decode.
        # (A second, louder emission on `RadioChannel` would also move the model's noise floor.)
        rl = a.link.link(3)
        frame_s = rl.keydown_airtime_s(N) - rl.keydown_airtime_s(N - 1)
        active = np.flatnonzero(np.abs(audio) > 1e-9)
        end = active[-1] / fs
        lo = end - frame_s if jam == "last" else 0.45 * burst_s
        i0, i1 = int(lo * fs), int(min(lo + frame_s, end) * fs)
        rms = float(np.sqrt(np.mean(audio[active] ** 2)))
        audio = audio.copy()
        audio[i0:i1] = rms * np.random.default_rng(7).standard_normal(i1 - i0)
    ch = RadioChannel(fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    t0 = 0.5
    if emit:
        ch.emit("initiator", t0, audio)
    clock = {"t": t0}
    cap = WallClockStreamingCapture(ch, "responder", t0=t0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    link = AdaptiveLink()
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = StreamingReceiver(link, sess, scheduled_end=scheduled)
    # In-session: the peer's burst is expected at the window's start (reply_at_s = 0); an idle
    # window passes None, and the scheduled probe never runs there (refinement 2026-10-03).
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=CEILING_S),
                            reply_at_s=0.0 if in_session else None)
    return out, rx, burst_s


def test_a_lost_last_frame_ends_at_the_announced_end():
    out, rx, burst_s = _run(jam="last")
    assert out.n_heard == N - 1, out.n_heard
    assert out.burst_end_reason == "announced_end"
    assert out.elapsed_at_stop_s == pytest.approx(burst_s, abs=1.5)
    assert rx.acct.announced_end_resolutions == 1


def test_a_clean_burst_is_unchanged():
    out, rx, burst_s = _run(jam=None)
    assert out.n_heard == N and out.burst_end_reason == "end_of_turn"
    assert rx.acct.announced_end_resolutions == 0
    assert out.elapsed_at_stop_s == pytest.approx(burst_s, abs=1.5)


def test_a_lost_middle_frame_never_stops_the_burst_early():
    out, rx, burst_s = _run(jam="middle")
    assert out.burst_end_reason == "end_of_turn"
    assert out.n_heard >= N - 2, out.n_heard
    assert out.elapsed_at_stop_s >= burst_s - 0.5, (out.elapsed_at_stop_s, burst_s)
    assert rx.acct.announced_end_resolutions == 0


# ---- part (c2): decode-scheduled burst end, independent of the energy tracker ---------------- #


def test_a_blind_tracker_ends_at_the_announced_end_when_scheduled(monkeypatch):
    out, rx, burst_s = _run(jam=None, scheduled=True, blind=True,
                            monkeypatch=monkeypatch)
    assert out.n_heard == N and out.burst_end_reason == "end_of_turn"
    assert out.elapsed_at_stop_s == pytest.approx(burst_s, abs=1.5)
    assert rx.acct.scheduled_probes >= 1


def test_a_blind_tracker_and_a_lost_last_frame_end_at_the_announced_end(monkeypatch):
    out, rx, burst_s = _run(jam="last", scheduled=True, blind=True,
                            monkeypatch=monkeypatch)
    assert out.n_heard == N - 1, out.n_heard
    assert out.burst_end_reason == "announced_end"
    assert out.elapsed_at_stop_s == pytest.approx(burst_s, abs=1.5)


def test_scheduled_end_on_a_clean_burst_stops_at_its_end_with_at_most_one_probe():
    """The tracker latches and drops at the burst end; since the v8 flip (reply probes the rule) the burst is also read
    once at its first frame's end, for its announced length, and nothing more."""
    out, rx, burst_s = _run(jam=None, scheduled=True)
    assert out.n_heard == N and out.burst_end_reason == "end_of_turn"
    assert out.elapsed_at_stop_s == pytest.approx(burst_s, abs=1.5)
    assert rx.acct.scheduled_probes <= 1


def test_an_idle_window_never_probes(monkeypatch):
    """Idle (no expected reply time): no probes even with the tracker blind -- the 2026-10-02
    default-on failures were idle windows probing across silence."""
    out, rx, burst_s = _run(jam=None, scheduled=True, blind=True,
                            monkeypatch=monkeypatch, in_session=False)
    assert rx.acct.scheduled_probes == 0


def test_scheduled_end_never_stops_a_burst_with_a_lost_middle_frame_early():
    out, rx, burst_s = _run(jam="middle", scheduled=True)
    assert out.burst_end_reason == "end_of_turn"
    assert out.elapsed_at_stop_s >= burst_s - 0.5, (out.elapsed_at_stop_s, burst_s)


def test_silence_with_a_blind_tracker_and_no_carrier_probes_only_at_the_reply_shapes(monkeypatch):
    """No interferer and no burst: probing silence on a back-off decoded every short reply window of a clean session
    (v2/v3, 2026-10-03), so silence is probed only at the reply shapes' known ends (rule 3, the rule since v8), once
    each, one slot a rung."""
    out, rx, burst_s = _run(jam=None, scheduled=True, blind=True,
                            monkeypatch=monkeypatch, carrier_line=False, emit=False)
    shapes = rx.link.reply_shapes_s(expect_control=rx.sess.expects_control, robust=True)
    # The frame-driven receiver decodes the expected first frame and each reply shape's end, the detected-ACK search
    # end among them (`_reply_shape_ends`): one more than the shapes and the search end.
    assert rx.acct.scheduled_probes <= len(shapes) + 2, (rx.acct.scheduled_probes, shapes)


def test_a_burst_too_weak_to_latch_ends_at_its_end_once_its_onset_fires(monkeypatch):
    """The fix: the preamble's CFAR onset marks a weak burst (not silence), so it is probed and ends on time."""
    out, rx, burst_s = _run(jam=None, scheduled=True, blind=True,
                            monkeypatch=monkeypatch, carrier_line=False)
    assert rx.acct.scheduled_probes >= 1
    assert out.n_heard == N and out.burst_end_reason == "end_of_turn"
    assert out.elapsed_at_stop_s == pytest.approx(burst_s, abs=1.5)


def test_the_line_detector_separates_a_carrier_from_noise():
    import numpy as np
    from arq.streaming_rx import StreamingReceiver
    rx = StreamingReceiver.__new__(StreamingReceiver)
    rx.fs = 48000.0
    t = np.arange(48000) / 48000.0
    for seed in range(20):
        noise = np.random.default_rng(seed).standard_normal(48000)
        assert not rx._narrowband_line(noise), seed
        # a 1500 Hz carrier 10 dB BELOW the total noise power is still a line far above the floor
        cw = np.sqrt(2 * 0.1) * np.sin(2 * np.pi * 1500.0 * t)
        assert rx._narrowband_line(noise + cw), seed


def test_the_reply_gap_line_test_works_on_a_quarter_second():
    """v5: the line test runs on the window's reply gap, as short as GAP_MIN_S. A carrier at the
    level the bench saw at the IC-7300 (32-38 dB over the median in 0.3 s) is far over LINE_DB; a
    carrier 10 dB below the total noise power is still caught, and noise alone never is."""
    import numpy as np
    from arq.streaming_rx import GAP_MIN_S, StreamingReceiver
    rx = StreamingReceiver.__new__(StreamingReceiver)
    rx.fs = 48000.0
    n = int(GAP_MIN_S * rx.fs)
    t = np.arange(n) / rx.fs
    for seed in range(20):
        noise = np.random.default_rng(100 + seed).standard_normal(n)
        assert not rx._narrowband_line(noise), seed
        cw = np.sqrt(2 * 0.1) * np.sin(2 * np.pi * 1500.0 * t)
        assert rx._narrowband_line(noise + cw), seed
    # shorter than GAP_MIN_S: no verdict, never a line
    assert not rx._narrowband_line(np.ones(n - 1))


def test_a_detected_ack_is_never_a_frame_of_a_robust_burst():
    """A robust decode's heard list may hold a detected ACK, which carries no frame fields: the receiver once read
    `rate_idx` off every heard item and a station crashed on it (stack-sim 2026-11-08). The frame-driven receiver
    counts a robust train's announced blocks from the heard items; a detected ACK counts as one block, never raises."""
    from types import SimpleNamespace
    from arq.turn import DetectedAckRx
    robust = SimpleNamespace(ROBUST_TRAIN_CAP=4)
    assert StreamingReceiver._announced_blocks(([DetectedAckRx(3)], float("nan"), 3), robust) == 1
