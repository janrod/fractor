"""Reply probes at each reply shape's known end (W-slot candidate B, `prd_turn_slots_2026-11-08.md`).

A detected ACK carries no preamble, so at depth nothing times its end and the reply window ran to its ceiling
(`stacksim_depth_timing_2026-11-08.md`). Its length is a constant both ends know (`AdaptiveLink.reply_shapes_s`),
so the window is probed at reply start + that length. A burst the energy tracker latches never probes: the first
build probed every coherent reply window and cost ~10% at +12 dB@4k (`stacksim_reply_probe_sweep_2026-11-09.md`).
"""
import pytest

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.streaming_rx import ANNOUNCED_TAIL_GUARD_S, StreamingReceiver
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
from arq.wallclock_sim import RadioChannel, WallClockStreamingCapture, build_stations

CEILING_S = 25.0


@pytest.fixture(autouse=True)
def _uncapped_anchor(monkeypatch):
    monkeypatch.setattr(AdaptiveLink, "anchor_slot_cap", None)


def _run(what: str, monkeypatch, blind: bool):
    import arq.streaming_rx as srx
    if blind:
        # The tracker at depth: it never latches on a detected ACK.
        monkeypatch.setattr(srx._CarrierTracker, "update", lambda self, rms, elapsed: None)
        monkeypatch.setattr(srx.StreamingReceiver, "_narrowband_line", lambda self, buf: False)
    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=8, rungs=[3])
    if what == "dack":
        audio, _ = a.link.dack_phy.transmit(a.link, 5, 256, 3)
    else:
        frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 100,
                        burst_len=8, end_of_turn=(i == 7)) for i in range(8)]
        audio, _ = a.link.transmit(frames, built_k=a.link.link(3).k)
    ch = RadioChannel(a.fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    t0 = 0.5
    ch.emit("initiator", t0, audio)
    clock = {"t": t0}
    cap = WallClockStreamingCapture(ch, "responder", t0=t0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    link = AdaptiveLink()
    link.detected_ack_armed_fn = lambda: True
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = StreamingReceiver(link, sess, scheduled_end=True)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=CEILING_S), reply_at_s=0.0)
    return out, rx, audio.size / a.fs


def test_a_detected_ack_ends_at_its_known_end(monkeypatch):
    out, rx, ack_s = _run("dack", monkeypatch, blind=True)
    assert out.n_heard == 1 and out.burst_end_reason == "end_of_turn"
    assert rx.link.detected_ack_rxs == 1
    assert rx.acct.scheduled_probes == 1
    assert out.elapsed_at_stop_s == pytest.approx(ack_s + ANNOUNCED_TAIL_GUARD_S, abs=0.3)


def test_a_burst_the_tracker_latches_is_probed_once_and_still_ends_at_its_end(monkeypatch):
    """The first build probed and backed off on every coherent window (~10% at +12 dB@4k); B probes a burst once, at
    its first frame's end, to read its announced length, and the window ends where the shipped receiver's does."""
    out, rx, burst_s = _run("burst", monkeypatch, blind=False)
    assert out.n_heard == 8 and out.burst_end_reason == "end_of_turn"
    assert rx.acct.scheduled_probes >= 1
    assert out.elapsed_at_stop_s <= burst_s + 1.0, (out.elapsed_at_stop_s, burst_s)


def test_the_reply_shapes_are_the_detected_ack_lengths_of_the_rungs_the_window_decodes():
    link = AdaptiveLink()
    assert link.reply_shapes_s() == ()                       # no detected ACK armed: nothing to time
    link.detected_ack_armed_fn = lambda: True
    shapes = link.reply_shapes_s()
    assert shapes and all(0.5 < s < 13.0 for s in shapes), shapes
    assert list(shapes) == sorted(shapes)


def test_a_detected_ack_ends_the_window_while_a_robust_burst_is_scheduled(monkeypatch):
    """stack-sim 2026-11-09, -6 dB@4k: a robust-burst detection held a window open to 35.5 s around a 2.5 s detected
    ACK, because reply probes waited on the schedule; the peer's recovery then keyed into the next frame."""
    import arq.streaming_rx as srx

    class _Det:
        def feed(self, new):
            return [object()] if not getattr(self, "_fired", False) and not setattr(self, "_fired", True) else []
    monkeypatch.setattr(srx.StreamingReceiver, "_build_crawl_detector", lambda self: _Det())
    monkeypatch.setattr(srx.StreamingReceiver, "_crawl_schedule",
                        lambda self, sched, d, listen_s, max_span_s: sched.setdefault("x", [(20.0, object(), 0.0, 0)]))
    out, rx, ack_s = _run("dack", monkeypatch, blind=True)
    assert out.n_heard == 1 and out.burst_end_reason == "end_of_turn"
    assert out.elapsed_at_stop_s < ack_s + 0.6, (out.elapsed_at_stop_s, ack_s)    # 3.2 s before the fix


def _robust_window_anchor_control(monkeypatch, carrier: str):
    """A window commanding robust rung 8 hears the peer's anchor DISCONNECT (M7), keyed 0.36 s in at -2 dB@4k, with the
    tracker blind (``carrier="blind"``) or latched and never dropping (``"stuck"``): stack-sim 2026-11-11, where the
    window ran 190 s to its ceiling and each copy decodes alone from a 4 s span."""
    import arq.streaming_rx as srx
    if carrier == "blind":
        monkeypatch.setattr(srx._CarrierTracker, "update", lambda self, rms, elapsed: None)
    else:
        real = srx._CarrierTracker.update

        def stuck(self, rms, elapsed):
            real(self, rms, elapsed)
            if self.seen:
                self.on, self.dropped, self.awaiting_recovery = True, False, False
        monkeypatch.setattr(srx._CarrierTracker, "update", stuck)
    monkeypatch.setattr(srx.StreamingReceiver, "_narrowband_line", lambda self, buf: False)
    tx = AdaptiveLink(robust_control=True, adaptive=True)
    audio, rung = tx.transmit([Frame(type=FrameType.DISCONNECT, session_id=42, end_of_turn=True)], built_k=0)
    assert rung == tx.anchor
    link = AdaptiveLink(robust_control=True, adaptive=True)
    link._report_rungs.append(8)
    assert link.link(link.rx_rung).is_robust
    fs = link.link(link.anchor).fs
    ch = RadioChannel(fs, snr4k_db=-2.0 if carrier == "blind" else 12.0, cfo_hz=0.0, seed=1)
    t0 = 0.5
    ch.emit("initiator", t0 + 0.36, audio)
    clock = {"t": t0}
    cap = WallClockStreamingCapture(ch, "responder", t0=t0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = StreamingReceiver(link, sess, scheduled_end=True)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=60.0), reply_at_s=0.0)
    return out, 0.36 + audio.size / fs


@pytest.mark.parametrize("carrier", ["blind", "stuck"])
def test_anchor_control_on_a_robust_window_ends_at_its_end(monkeypatch, carrier):
    out, end_s = _robust_window_anchor_control(monkeypatch, carrier)
    assert out.n_heard == 1 and out.burst_end_reason == "end_of_turn"     # the DISCONNECT (one frame keyed)
    assert out.elapsed_at_stop_s < end_s + 1.0, (out.elapsed_at_stop_s, end_s)


def test_a_robust_windows_reply_shapes_include_the_anchors_control_frame():
    link = AdaptiveLink(robust_control=True, adaptive=True)
    link._report_rungs.append(8)
    anchor_s = round(float(link.link(link.anchor).keydown_airtime_s(1)), 3)
    assert anchor_s in link.reply_shapes_s(robust=True)
    assert anchor_s not in link.reply_shapes_s(robust=False)        # rule 3's control window is unchanged


def _coherent_recovery_during_the_ceiling_decode(monkeypatch):
    """A silent in-session window commanding coherent rung 10; its ceiling decode takes 6 s, and the peer's rung-3 recovery
    KEEPALIVE (the anchor's control frame, M7) starts 2 s into it, with the tracker blind: campaign 16's race
    (`stacksim_campaign16_2026-11-11.md`, A re-drove 0.77 s into B's recovery)."""
    import arq.streaming_rx as srx
    monkeypatch.setattr(srx._CarrierTracker, "update", lambda self, rms, elapsed: None)
    monkeypatch.setattr(srx.StreamingReceiver, "_narrowband_line", lambda self, buf: False)
    tx = AdaptiveLink(adaptive=True)
    audio, rung = tx.transmit([Frame(type=FrameType.KEEPALIVE, session_id=42, end_of_turn=True)], built_k=0)
    assert rung == tx.anchor
    link = AdaptiveLink(adaptive=True)
    link._report_rungs.append(10)
    fs = link.link(link.anchor).fs
    ceiling, decode_s = 12.0, 6.0
    ch = RadioChannel(fs, snr4k_db=6.0, cfo_hz=0.0, seed=1)
    t0 = 0.5
    ch.emit("initiator", t0 + ceiling + 2.0, audio)
    clock = {"t": t0}
    cap = WallClockStreamingCapture(ch, "responder", t0=t0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.INITIATOR, session_id=42, k=link.k, config=cfg)
    from arq.turn import TurnState
    sess.state = TurnState.LISTENING                    # in session: rule 5 guards a recovery, which idle never keys
    rx = StreamingReceiver(link, sess, scheduled_end=True)
    real = rx._span_decode

    def slow(buf, *a, **k):
        out = real(buf, *a, **k)
        if buf.size / fs >= ceiling - 0.2 and not getattr(slow, "done", False):
            slow.done = True
            clock["t"] += decode_s                      # the ceiling's decode, slow as on stack-sim
        return out
    rx._span_decode = slow
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=ceiling), reply_at_s=0.0)
    return out, rx, ceiling + decode_s


