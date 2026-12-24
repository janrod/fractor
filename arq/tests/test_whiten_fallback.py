"""CRC-gated conditional whitening (v2 opt-in 2026-10-04; whitened-first order 2026-10-05).

`docs/reference/prd_conditional_whitening_2026-10-03.md`. When the reply gap held a co-channel
line (this window or the last), decode through the whitening front end FIRST and retry with the
shipped front end only if that yields no CRC-valid frame, keeping the attempt with more CRC-valid
frames. Unarmed windows decode exactly as shipped. (The first build decoded shipped first; on the
bench that put the second decode on the reply's critical path and lost sessions on latency.)

Pinned here against the claims the design rests on, through the REAL streaming receiver and the
wall-clock channel (rung 3, 8-frame burst, +12 dB@4k, 8 Hz CFO, CW at 1500 Hz):

* with a carrier that defeats the shipped receiver, the fallback decodes what whitening decodes;
* with no carrier the reply gap never arms it and the result is the shipped decode;
* it never runs a second decode on a pass that already decoded every slot;
* a line in one window keeps the fallback armed through the next (a carrier persists).
"""
import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.phy import RungLink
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
REPLY_AT_S = 1.0     # the burst keys 1 s into the window, so the reply gap (0.75 s) is pre-burst
CEILING_S = 12.0


def _burst():
    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=N, rungs=[3])
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 100,
                    burst_len=N, end_of_turn=(i == N - 1)) for i in range(N)]
    audio, _ = a.link.transmit(frames, built_k=a.link.link(3).k)
    return audio, a.fs


def _receiver(whiten_fallback: bool):
    link = AdaptiveLink(whiten_fallback=whiten_fallback)
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    return link, StreamingReceiver(link, sess)


def _window(rx, sir_db: float | None, seed: int = 1):
    """One in-session window: the burst at REPLY_AT_S, plus a CW carrier at ``sir_db`` (None =
    no carrier) present from the window's start, so it sits in the reply gap."""
    audio, fs = _burst()
    ch = RadioChannel(fs, snr4k_db=12.0, cfo_hz=8.0, seed=seed)
    t0 = 0.5
    ch.emit("initiator", t0 + REPLY_AT_S, audio)
    if sir_db is not None:
        p = float(np.mean(audio[np.abs(audio) > 1e-9] ** 2))
        amp = np.sqrt(2 * p * 10 ** (-sir_db / 10))
        n = int((audio.size / fs + CEILING_S + 5.0) * fs)
        ch.emit("qrm", t0, amp * np.cos(2 * np.pi * 1500.0 * np.arange(n) / fs + 0.3))
    clock = {"t": t0}
    cap = WallClockStreamingCapture(ch, "responder", t0=t0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    return rx.receive_window(cap, TurnAction(frames=[], listen_s=CEILING_S),
                             reply_at_s=REPLY_AT_S)


def test_a_carrier_that_defeats_the_shipped_receiver_is_decoded_by_the_fallback():
    # SIR 0 dB: without the fallback the burst is not heard whole (the window-scoped receiver heard 0/8; the
    # frame-driven receiver, decoding the frame's own span, hears 3/8, 2026-11-22). The fallback hears all of it.
    link_c, rx_c = _receiver(False)
    out_c = _window(rx_c, 0.0)
    link_x, rx_x = _receiver(True)
    out_x = _window(rx_x, 0.0)
    assert out_c.n_heard < N, out_c.n_heard
    assert rx_x.last_gap_line is True, "a 0 dB carrier in the reply gap must arm the fallback"
    assert out_x.n_heard == N, out_x.n_heard
    assert out_x.burst_end_reason == "end_of_turn"
    assert link_x.whiten_fallback_won >= 1
    assert link_c.whiten_fallback_runs == 0     # off: the flag is inert


def test_with_no_carrier_the_gap_never_arms_and_the_decode_is_the_shipped_one():
    link_c, rx_c = _receiver(False)
    out_c = _window(rx_c, None)
    link_x, rx_x = _receiver(True)
    out_x = _window(rx_x, None)
    assert rx_x.last_gap_line is False
    assert link_x.whiten_fallback_runs == 0
    assert out_x.n_heard == out_c.n_heard == N
    assert out_x.burst_end_reason == out_c.burst_end_reason
    assert out_x.elapsed_at_stop_s == pytest.approx(out_c.elapsed_at_stop_s)


def test_a_line_keeps_the_fallback_armed_through_the_next_window():
    """A carrier persists across turns: the window after a line is armed from its start, and a
    window after a clean one is not."""
    link, rx = _receiver(True)
    _window(rx, 0.0)
    assert rx._gap_armed_prev is True
    seen = []
    orig = RungLink._receive_coherent

    def spy(self, *a, **kw):
        seen.append(self.whiten_armed)
        return orig(self, *a, **kw)

    RungLink._receive_coherent = spy
    try:
        _window(rx, None, seed=2)                    # clean, but armed from the last window
    finally:
        RungLink._receive_coherent = orig
    assert seen and all(seen), seen
    assert rx.last_gap_line is False and rx._gap_armed_prev is False


def test_arming_reaches_every_coherent_rung_and_is_inert_without_the_flag():
    on = AdaptiveLink(whiten_fallback=True)
    built = on.link(11)
    on.arm_whiten_fallback(True)
    assert built.whiten_armed and on.link(0).whiten_armed     # existing and newly built rungs
    on.arm_whiten_fallback(False)
    assert not built.whiten_armed
    off = AdaptiveLink()
    off.arm_whiten_fallback(True)
    assert not off.link(11).whiten_armed


def test_no_second_decode_when_the_first_pass_decodes_every_slot():
    """Armed on a clean burst that decodes: one (whitened) decode, the same CRC-valid frame an
    unarmed link decodes."""
    rl = RungLink(3)
    # A CRC-valid frame's bits, so the count reads it as decoded.
    f = Frame(type=FrameType.DATA, session_id=7, seq=0, payload=b"\x55" * 100)
    bits = f.to_bits(rl.k)
    audio = np.concatenate([np.zeros(4800), rl.transmit_burst([bits]), np.zeros(4800)])
    audio = audio + 1e-4 * np.random.default_rng(4).standard_normal(audio.size)
    ref, _ = RungLink(3).receive_burst(audio, 1)
    x = RungLink(3, whiten_fallback=True)
    x.whiten_armed = True
    got, _ = x.receive_burst(audio, 1)
    assert x.whiten_fallback_runs == 0
    assert np.array_equal(got[0].bits, ref[0].bits)
    assert isinstance(Frame.from_bits(np.asarray(got[0].bits)), Frame)


def test_the_fallback_is_a_no_op_when_whitening_is_already_on():
    x = RungLink(3, whiten=True, whiten_fallback=True)
    x.whiten_armed = True
    audio = 1e-3 * np.random.default_rng(5).standard_normal(48000)
    x.receive_burst(audio, 1)
    assert x.whiten_fallback_runs == 0


def test_the_none_trigger_skips_a_partial_decode_and_still_rescues_a_total_loss():
    """'none' runs the second decode only when the shipped pass found no CRC-valid frame: the
    0 dB carrier that defeats acquisition is still rescued, and the trigger is validated."""
    link = AdaptiveLink(whiten_fallback=True, whiten_fallback_trigger="none")
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    out = _window(StreamingReceiver(link, sess), 0.0)
    assert out.n_heard == N and link.whiten_fallback_won >= 1
    with pytest.raises(ValueError):
        RungLink(3, whiten_fallback=True, whiten_fallback_trigger="sometimes")


def test_armed_order_is_whitened_first_and_shipped_only_as_a_retry(monkeypatch):
    """The order the bench forced: an armed window decodes whitened FIRST; the shipped front end
    runs only when that yields no CRC-valid frame, and the attempt with more frames is kept."""
    rl = RungLink(3, whiten_fallback=True)
    good = Frame(type=FrameType.DATA, session_id=7, seq=0, payload=b"\x11" * 100).to_bits(rl.k)
    calls: list[str] = []

    def fake(ota, audio, n, gate_k=None, burst_len_of=None):
        which = "white" if ota is rl._white_ota else "shipped"
        calls.append(which)
        from arq.phy import RungRx
        bits = good if which == result[which] else None
        return [RungRx(bits) for _ in range(n)], None

    monkeypatch.setattr(rl, "_decode_coherent", fake)
    rl.whiten_armed = True
    rl._whitening_ota()

    result = {"white": "white", "shipped": None}           # whitened decodes: one decode only
    out, _ = rl.receive_burst(np.zeros(10), 1)
    assert calls == ["white"] and out[0].bits is not None and rl.whiten_fallback_runs == 0

    calls.clear()
    result = {"white": None, "shipped": "shipped"}          # whitened fails: shipped retry kept
    out, _ = rl.receive_burst(np.zeros(10), 1)
    assert calls == ["white", "shipped"] and out[0].bits is not None
    assert rl.whiten_fallback_runs == 1

    calls.clear()
    rl.whiten_armed = False                                  # unarmed: shipped only, never whitened
    result = {"white": "white", "shipped": "shipped"}
    rl.receive_burst(np.zeros(10), 1)
    assert calls == ["shipped"]
