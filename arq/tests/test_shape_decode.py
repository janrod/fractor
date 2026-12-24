"""Reply-shape decodes (owner GO 2026-11-24, `prd_speculative_decode_bound_2026-11-23.md`; the owner's B3 choice, option A):
only the detected-ACK shapes are decoded speculatively, each despread alone. The A/B arms were deleted at the merge.

Stack-sim 2026-11-23: a silent fading window ran a dozen reply-shape decodes, each the whole plan of rungs (~4 s of CPU
on mpg10), and ran 10-60 s past its ceiling (`frame_driven_phaseC_traces_2026-11-24.md`).
"""
from types import SimpleNamespace

import pytest

import arq.streaming_rx as srx
from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.streaming_rx import StreamingReceiver
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
from arq.wallclock_sim import RadioChannel, WallClockStreamingCapture, build_stations


_DECODE_AT = AdaptiveLink._decode_at       # the original, so repeated windows in one test each count their own


@pytest.fixture(autouse=True)
def _uncapped_anchor(monkeypatch):
    monkeypatch.setattr(AdaptiveLink, "anchor_slot_cap", None)


@pytest.mark.parametrize("rungs", [None, [3, 7, 8, 9, 10]])
@pytest.mark.parametrize("armed", [False, True])
def test_reply_shapes_are_the_entries_durations(rungs, armed):
    """One source: the durations `reply_shapes_s` always returned are the owners' list's, so the shipped schedule is
    byte-identical with the switch off."""
    link = AdaptiveLink() if rungs is None else AdaptiveLink(rungs=rungs, adaptive=True)
    if armed:
        link.detected_ack_armed_fn = lambda: True
    for ctl in (False, True):
        for robust in (False, True):
            ents = link.reply_shape_entries(expect_control=ctl, robust=robust)
            assert link.reply_shapes_s(expect_control=ctl, robust=robust) == tuple(sorted({d for d, _k, _r in ents}))
            assert all(k in ("dack", "frame", "ctl") for _d, k, _r in ents)
            assert all(k != "frame" or r is not None for _d, k, r in ents)


def _plan(entries, search=None):
    rx = StreamingReceiver.__new__(StreamingReceiver)
    rx.link = SimpleNamespace(reply_shape_entries=lambda **kw: entries, dack_phy=SimpleNamespace(window_s=search))
    rx.sess = SimpleNamespace(expects_control=False)
    return rx._reply_shape_plan(0.0, True)


def test_the_plan_decodes_only_the_detected_ack_shapes_each_despread_alone():
    g = srx.ANNOUNCED_TAIL_GUARD_S
    ents = [(1.0, "dack", 3), (1.3, "frame", 3), (2.0, "dack", 8), (5.0, "frame", 8), (5.2, "ctl", 5)]
    assert _plan(ents) == [(round(1.0 + g, 3), frozenset(), "only"), (round(2.0 + g, 3), frozenset(), "only")]
    # the longest shape again from the latest start the search accepts, only when it is a detected ACK's
    assert _plan([(1.0, "dack", 3), (4.0, "dack", 8)], search=6.0)[-1] == (round(6.0 + 4.0 + g, 3), frozenset(), "only")
    assert len(_plan(ents, search=6.0)) == 2
    assert _plan([(1.3, "frame", 3)]) == []


def _window(monkeypatch, what):
    monkeypatch.setattr(srx._CarrierTracker, "update", lambda self, rms, elapsed: None)
    monkeypatch.setattr(srx.StreamingReceiver, "_narrowband_line", lambda self, buf: False)
    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=8, rungs=[3])
    t0 = 0.5
    ch = RadioChannel(a.fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    if what == "dack":
        audio, _ = a.link.dack_phy.transmit(a.link, 5, 256, 3)
        ch.emit("initiator", t0, audio)
    elif what == "burst":
        frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 100,
                        burst_len=8, end_of_turn=(i == 7)) for i in range(8)]
        audio, _ = a.link.transmit(frames, built_k=a.link.link(3).k)
        ch.emit("initiator", t0, audio)
    clock = {"t": t0}
    cap = WallClockStreamingCapture(ch, "responder", t0=t0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    link = AdaptiveLink()
    link.detected_ack_armed_fn = lambda: True
    passes = []

    def counted(self, rung, *a_, **k_):
        passes.append(int(rung))
        return _DECODE_AT(self, rung, *a_, **k_)
    monkeypatch.setattr(AdaptiveLink, "_decode_at", counted)
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = StreamingReceiver(link, sess, scheduled_end=True)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=12.0), reply_at_s=0.0)
    return out, rx, passes


def test_a_detected_ack_is_heard(monkeypatch):
    out, rx, _passes = _window(monkeypatch, "dack")
    assert out.n_heard == 1 and rx.link.detected_ack_rxs == 1, (out.n_heard, out.burst_end_reason)


def test_a_burst_is_heard_whole(monkeypatch):
    out, _rx, _passes = _window(monkeypatch, "burst")
    assert out.n_heard == 8 and out.burst_end_reason == "end_of_turn"


def test_the_arms_are_gone(monkeypatch):
    """The owner's B3 choice 2026-11-24, the A/B arms deleted at the merge: the receiver takes no shape-decode switch,
    and the environment variable that selected one is not read."""
    monkeypatch.setenv("FRACTOR_SHAPE_DECODE", "own")
    link = AdaptiveLink()
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    with pytest.raises(TypeError):
        StreamingReceiver(link, sess, shape_decode="own")
    assert not hasattr(StreamingReceiver(link, sess), "shape_decode")
