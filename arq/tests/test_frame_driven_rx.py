"""The frame-driven receiver's own lessons (prd_frame_driven_receiver_2026-11-22.md; audit §10).

Numerical, on real PHY audio through the station's simulated channel: a tone fires the Schmidl-Cox trigger and the PN
confirmation rejects it, so it buys no decode; a CONNECT after it is heard at its own key-down end; a frame lying
wholly in a window's lookback (the seeded history) is heard.
"""

from __future__ import annotations

import numpy as np
import pytest

import arq.streaming_rx as srx
from arq.turn import TurnAction
from arq.wallclock_sim import RadioChannel, build_stations, make_streaming_receiver
from radio.streaming import MockStreamingCapture, ScriptedEmission


def _keyed_tone(fs: float, freq: float, segments, amp: float) -> np.ndarray:
    """A tone keyed on and off: ``segments`` is ``[(on_s, off_s), ...]`` from the start, ``amp`` the peak."""
    total = max(off for _on, off in segments)
    t = np.arange(int(round(total * fs))) / fs
    out = np.zeros_like(t)
    for on, off in segments:
        i0, i1 = int(round(on * fs)), int(round(off * fs))
        out[i0:i1] = amp * np.sin(2 * np.pi * freq * t[i0:i1])
    return out


def _spy(monkeypatch):
    calls: list[tuple[float, float]] = []
    orig = srx.StreamingReceiver._span_decode

    def spy(self, buf, lo_s, hi_s, **kw):
        calls.append((float(lo_s), float(hi_s)))
        return orig(self, buf, lo_s, hi_s, **kw)

    monkeypatch.setattr(srx.StreamingReceiver, "_span_decode", spy)
    return calls


def test_tones_fire_the_trigger_but_buy_no_decode_and_the_connect_after_them_is_heard(monkeypatch):
    """The bench case of 2026-11-22: the peer's stepped calibration ramp and CW ID fired Schmidl-Cox 20 or more times a
    window (a tone repeats as its preamble does). The PN confirmation rejects a tone, so none of them is decoded; the
    real CONNECT after them is decoded at its key-down end and resolved there, never before it."""
    a, b = build_stations(b"CQ DE FRACTOR TONES", max_burst=16)
    fs = a.fs
    connect, _rung = a.link.transmit(a.sess.start().frames)
    amp = float(np.sqrt(2.0 * np.mean(connect[connect != 0] ** 2)))
    ramp = _keyed_tone(fs, 1500.0, [(0.5 + 0.6 * k, 1.0 + 0.6 * k) for k in range(6)], amp)
    cw = _keyed_tone(fs, 700.0, [(0.0, 0.3), (0.4, 0.5), (0.6, 0.9), (1.0, 1.1), (1.3, 1.6), (1.7, 1.8)], amp)
    t_cw, t_conn = 4.6, 8.0
    ch = RadioChannel(fs, snr4k_db=14.0, cfo_hz=8.0, seed=3)
    ch.emit("ramp", 0.0, ramp)
    ch.emit("id", t_cw, cw)
    ch.emit("initiator", t_conn, connect)
    calls = _spy(monkeypatch)
    clock = {"t": 0.0}
    cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"],
                                      advance=lambda dt: clock.__setitem__("t", clock["t"] + dt))
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=20.0))
    key_end = t_conn + connect.size / fs
    assert rx.acct.coherent_triggers >= 1, "the tones must fire the trigger, or this test proves nothing"
    assert not [c for c in calls if c[1] < t_conn], f"a tone bought a decode: {calls}"
    assert out.n_heard == 1 and [f.type.name for f in out.next_action.frames] == ["CONNECT_ACK"]
    assert out.burst_end_reason == "end_of_turn"
    assert key_end - 0.05 <= out.elapsed_at_stop_s <= key_end + 0.6, (out.elapsed_at_stop_s, key_end)


def test_the_confirmation_finds_the_preamble_when_the_acquisition_lands_early(monkeypatch):
    """stack-sim F_wgn0_s1 (2026-11-22, -1.25 dB@4k): near rung 3's floor the bare acquisition locked a start 26.2 ms
    early, where the PN correlation reads what noise reads (0.273 against 0.24-0.26), while at the decoded start it
    read 0.734; the opening CONNECT went unconfirmed and the session fell back to robust. Here the acquisition is made
    to land 26 ms early on a clean CONNECT: the confirmation must still find the preamble, at the true start."""
    a, b = build_stations(b"CQ DE FRACTOR EARLY", max_burst=16)
    fs = a.fs
    connect, _rung = a.link.transmit(a.sess.start().frames)
    rng = np.random.default_rng(7)
    t_conn = 1.0
    buf = 1e-3 * rng.standard_normal(int((t_conn + connect.size / fs + 1.0) * fs))
    buf[int(t_conn * fs):int(t_conn * fs) + connect.size] += connect
    rx = srx.StreamingReceiver(b.link, b.sess)
    rho0, start0 = rx._pn_confirm(buf, t_conn + 0.3)
    assert rho0 > 0.9 and abs(start0 - (t_conn + 0.3)) < 0.02, (rho0, start0)   # the known-good input

    ota = rx._ota()
    early = int(round(0.0262 * ota.pm.audio_fs))
    orig = type(ota).acquire

    def acquire_early(self, audio, *args, **kw):
        mf, info = orig(self, audio, *args, **kw)
        info.frame_start = int(info.frame_start) - early
        return mf, info

    monkeypatch.setattr(type(ota), "acquire", acquire_early)
    mf, info = ota.acquire(buf[int((t_conn + 0.1) * fs):int((t_conn + 1.5) * fs)])
    pn = ota.turbo._pn(ota.turbo.cfg.preamble_len, 0).astype(complex)
    x = mf[int(info.frame_start) + ota.pm.sps * np.arange(pn.size)]
    at_early = abs(np.vdot(pn, x)) / np.sqrt(np.vdot(x, x).real * np.vdot(pn, pn).real)
    assert at_early < srx.PN_CONFIRM_RHO, f"the early start must read as noise, or this test proves nothing: {at_early}"
    rho, start = rx._pn_confirm(buf, t_conn + 0.3)
    assert rho >= srx.PN_CONFIRM_RHO and abs(start - start0) < 0.001, (rho, start, start0)


def test_a_frame_wholly_in_the_lookback_is_heard():
    """s250's question (`RF-bench` 2026-11-22): a frame that lies entirely in the history a window opens with reaches
    the detectors on the first read and is decoded; nothing needs a live carrier drop."""
    a, b = build_stations(b"CQ DE FRACTOR HISTORY", max_burst=16)
    fs = a.fs
    connect, _rung = a.link.transmit(a.sess.start().frames)
    rng = np.random.default_rng(4)
    t_conn, lookback = 2.0, 6.0
    total = lookback + 4.0
    noise = 1e-3 * rng.standard_normal(int(total * fs))
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(0.0, noise), ScriptedEmission(t_conn, connect)],
                               duration_s=total)
    assert t_conn + connect.size / fs < lookback, "the CONNECT must lie wholly in the lookback"
    cap.start(lookback_s=lookback)
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    rx = srx.StreamingReceiver(b.link, b.sess)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=2.0))
    assert out.n_heard == 1 and [f.type.name for f in out.next_action.frames] == ["CONNECT_ACK"]
    assert out.elapsed_at_stop_s <= lookback + 1.0, out.elapsed_at_stop_s


def _late_reply(late_s: float, *, miss_first: bool = False, monkeypatch=None, reply_at: float = 0.5):
    """A responder's in-session window expecting the peer's reply at 0.5 s; the peer keys ``late_s`` later than that.
    With ``miss_first`` the detector is made to miss the burst's first frame (its PN confirmation returns nothing
    near that start), as a fade over its preamble would."""
    a, b = build_stations(b"x" * 300, max_burst=16, rungs=[3])
    fs = a.fs
    from arq.frame import Frame, FrameType
    n = 2 if miss_first else 1
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 60, burst_len=n,
                    end_of_turn=(i == n - 1)) for i in range(n)]
    audio, _rung = a.link.transmit(frames, built_k=a.link.link(3).k)
    t_key = reply_at + late_s
    ch = RadioChannel(fs, snr4k_db=14.0, cfo_hz=8.0, seed=5)
    ch.emit("initiator", t_key, audio)
    if miss_first:
        orig = srx.StreamingReceiver._pn_confirm

        def blind_to_first(self, buf, t0_s):
            rho, st = orig(self, buf, t0_s)
            if st is not None and abs(st - (t_key + 0.3)) < 0.15:
                return 0.0, None
            return rho, st
        monkeypatch.setattr(srx.StreamingReceiver, "_pn_confirm", blind_to_first)
    clock = {"t": 0.0}
    cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"],
                                      advance=lambda dt: clock.__setitem__("t", clock["t"] + dt))
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=8.0), reply_at_s=reply_at)
    return out, rx, t_key + audio.size / fs


def test_a_late_reply_detected_skips_its_expected_decode_and_is_heard():
    """Wall-clock sim, 2026-11-22 (falsifier 5's trace): the peer's frame began 0.4 s after the expected reply time, the
    expected-first decode at the expected end cut its tail and failed at full price (80 equalizer passes), and only
    then did the detection's own decode hear it. The detection now stands for it: no failed decode, the frame heard,
    the window resolved at the frame's end."""
    out, rx, key_end = _late_reply(0.4)
    assert out.n_heard == 1, out.n_heard
    assert rx.acct.expected_skips >= 1, "the late frame's expected decode must be skipped, or this proves nothing"
    assert rx.acct.failed_span_decodes == 0, rx.acct.failed_span_decodes
    assert out.elapsed_at_stop_s <= key_end + 0.6, (out.elapsed_at_stop_s, key_end)


def test_an_early_coherent_reply_is_decoded_at_its_own_end_not_the_declared_bound():
    """Stack-sim at the bench's declared 2.54 s (2026-11-23, step 7's trace): a coherent reply that began 0.2-0.45 s
    in was covered by the expected first-frame decode timed from the bound, so its detection got no decode of its own
    and the reply was heard 2.2-2.4 s after it ended. An expected decode covers a detection only if it runs no later
    than the detection's own would (COVER_LATE_S)."""
    out, rx, key_end = _late_reply(0.4 - 2.55, reply_at=2.55)
    assert out.n_heard == 1, out.n_heard
    assert rx.acct.coverage_late >= 1, "the late expected decode must have held the detection, or this proves nothing"
    assert out.elapsed_at_stop_s <= key_end + 0.6, (out.elapsed_at_stop_s, key_end)


def test_an_on_time_burst_whose_first_frame_the_detector_missed_keeps_its_expected_decode(monkeypatch):
    """The guard: the detector confirms frame 2 of an on-time burst but misses frame 1 (a fade over its preamble).
    Frame 2 starts a frame length in, past the first half of the expected slot, so frame 1's expected decode still
    runs and the whole burst is heard."""
    out, rx, _end = _late_reply(0.0, miss_first=True, monkeypatch=monkeypatch)
    assert rx.acct.expected_skips == 0, rx.acct.expected_skips
    assert out.n_heard == 2, out.n_heard


@pytest.mark.parametrize("history, key_at, late_by", [
    ([0.55, 0.6], 0.6, (0.0, 0.5)),        # two measured starts near 0.6 s: heard at the ACK's end, not 2 s after it
    (None, 0.6, (1.5, 3.0)),               # no history: timed from the declared 2.55 s bound, as step 8 is
    ([0.55, 0.6], 1.9, (0.0, 3.0)),        # a detected ACK later than the measured start: the bound's decode hears it
])
def test_the_measured_reply_start_times_the_detected_ack_decode(monkeypatch, history, key_at, late_by):
    """Stack-sim at the bench's declared 2.54 s (2026-11-23, step 8 wgn10 s2, 0.880x main): a detected ACK has no
    preamble, so its decode was timed from the bound and it was heard at 3.41 s where main heard it at 0.93 s. The
    receiver adds a detected-ACK decode at the measured starts of earlier replies; the bound's decode stays."""
    from arq.link import AdaptiveLink
    from arq.turn import TurnConfig, TurnRole, TurnSession
    from arq.wallclock_sim import WallClockStreamingCapture
    monkeypatch.setattr(srx._CarrierTracker, "update", lambda self, rms, elapsed: None)
    monkeypatch.setattr(srx.StreamingReceiver, "_narrowband_line", lambda self, buf: False)
    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=8, rungs=[3], settings_overrides={"anchor_slot_cap": None})
    audio, _ = a.link.dack_phy.transmit(a.link, 5, 256, 3)
    ch = RadioChannel(a.fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    ch.emit("initiator", key_at, audio)
    clock = {"t": 0.0}
    cap = WallClockStreamingCapture(ch, "responder", t0=0.0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    link = AdaptiveLink()
    link.detected_ack_armed_fn = lambda: True
    if history is not None:
        link._fd_reply_starts = list(history)
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = srx.StreamingReceiver(link, sess, scheduled_end=True)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=25.0), reply_at_s=2.55)
    assert out.n_heard == 1 and link.detected_ack_rxs == 1, (out.n_heard, out.burst_end_reason)
    late = out.elapsed_at_stop_s - (key_at + audio.size / a.fs)
    assert late_by[0] <= late <= late_by[1], late
    starts = getattr(link, "_fd_reply_starts", None) or []
    assert len(starts) == (len(history) + 1 if history is not None else 1), starts
    assert key_at - 0.05 <= starts[-1] <= key_at + 0.5, starts[-1]     # the ACK's own start, measured


def test_a_reply_that_starts_before_the_declared_turnaround_is_heard(monkeypatch):
    """Bench, 2026-11-22 night (28.580 MHz, s269/s271, `RF-bench`): the pair declared a 2.55 s turnaround (A5, the
    slower end's p90 reply latency) and the replies began 0.5-1.2 s into the window. Every expected and shape span
    opened at turnaround - 1.0 s = 1.55 s, so a detected ACK keyed at 0.6 s (no preamble: no detector stands in for
    its span) was cut and never heard; the initiator heard 2 of 21 replies and delivered 0 B where main delivered.
    The turnaround is a bound on the reply's start, so the spans open at the window's opening."""
    from arq.link import AdaptiveLink
    from arq.turn import TurnConfig, TurnRole, TurnSession
    from arq.wallclock_sim import WallClockStreamingCapture
    monkeypatch.setattr(srx._CarrierTracker, "update", lambda self, rms, elapsed: None)
    monkeypatch.setattr(srx.StreamingReceiver, "_narrowband_line", lambda self, buf: False)
    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=8, rungs=[3], settings_overrides={"anchor_slot_cap": None})
    audio, _ = a.link.dack_phy.transmit(a.link, 5, 256, 3)
    ch = RadioChannel(a.fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    ch.emit("initiator", 0.6, audio)
    clock = {"t": 0.0}
    cap = WallClockStreamingCapture(ch, "responder", t0=0.0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    link = AdaptiveLink()
    link.detected_ack_armed_fn = lambda: True
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = srx.StreamingReceiver(link, sess, scheduled_end=True)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=25.0), reply_at_s=2.55)
    assert out.n_heard == 1 and link.detected_ack_rxs == 1, (out.n_heard, out.burst_end_reason)


def test_a_candidate_decode_tries_only_the_rungs_whose_frame_fits_its_span():
    """Stack-sim 2026-11-23 (step 9, mpg10 s2, `fd_diff`): a rung-13 reply resolved 1.8 s after its end, behind the
    candidate decodes at shorter frame lengths, each of which tried every rung of the plan, rung 13 included, on a span
    that cut rung 13's frame. A candidate now decodes only the coherent rungs whose one frame fits its span: the shortest
    candidate the shortest rung alone, the longest every coherent rung (the shorter ones keep a second look)."""
    a, b = build_stations(b"x" * 300, max_burst=16, rungs=[3, 13])
    b.link._report_rungs.append(13)                       # the peer was commanded onto rung 13
    ch = RadioChannel(a.fs, snr4k_db=14.0, cfo_hz=8.0, seed=5)
    clock = {"t": 0.0}
    _cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"],
                                       advance=lambda dt: clock.__setitem__("t", clock["t"] + dt))
    plan = b.link.rx_pass_plan()
    assert set(plan) >= {3, 13}, plan
    k1s = rx._coherent_k1s()
    fit = rx._coherent_fitting_rungs(k1s)
    assert len(k1s) == 2 and k1s[0] < k1s[1], k1s
    assert fit[k1s[0]] == frozenset({3}), fit                # rung 13's frame does not fit the shorter span
    assert fit[k1s[1]] == frozenset({3, 13}), fit
    noise = np.random.default_rng(1).standard_normal(int(4.0 * a.fs)) * 0.01
    b.link.receive(noise, 1, fs=a.fs, only_rungs=fit[k1s[0]])
    assert b.link.last_decode_passes == 1, b.link.last_decode_passes
    b.link.receive(noise, 1, fs=a.fs)
    assert b.link.last_decode_passes == len(plan), "without the restriction every pass runs (byte-identical)"


def test_an_expected_decode_drops_the_rungs_a_detected_frame_cuts():
    """Stack-sim 2026-11-23 (step 10, mpg10 s2, `fd_diff`): a rung-13 reply detected 3.0 s into the window was heard 2.5 s
    after its end, behind expected-first and reply-shape decodes whose spans held its preamble but not its end, each a
    full turbo failure at rung 13. Once a coherent start is detected in an expected span, a coherent rung stays only if
    its frame from that start could have ended, or a whole frame of it fits before the start (an undetected earlier frame,
    the fallback the expected decode exists for)."""
    a, b = build_stations(b"x" * 300, max_burst=16, rungs=[3, 13])
    b.link._report_rungs.append(13)
    ch = RadioChannel(a.fs, snr4k_db=14.0, cfo_hz=8.0, seed=5)
    clock = {"t": 0.0}
    _cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"],
                                       advance=lambda dt: clock.__setitem__("t", clock["t"] + dt))
    own = rx._coherent_own_k1()
    k3, k13 = own[3], own[13]
    assert k3 < k13
    s0 = k3 + 0.5                                         # room for a whole rung-3 frame before it, not a rung-13 one
    assert rx._rungs_given_detected_starts(0.0, s0 + 1.0, []) is None, "no detection: every pass, as before"
    kept = rx._rungs_given_detected_starts(0.0, s0 + 1.0, [s0])
    assert kept is not None and 13 not in kept and 3 in kept, kept
    assert rx._rungs_given_detected_starts(0.0, s0 + k13 + 0.1, [s0]) is None, "the detected frame could have ended"
    early = rx._rungs_given_detected_starts(0.0, 1.0 + k3 - 0.5, [1.0])
    assert early is not None and 13 not in early and 3 not in early, early   # neither fits before 1.0 s nor ended


def test_a_followed_burst_does_not_pay_a_pn_confirmation_on_every_hop(monkeypatch):
    """Stack-sim 2026-11-23 (falsifier 5, wgn0): a coherent burst carries one preamble, so once its first frame was
    decoded every later detector hop inside it crossed the threshold and ran a PN confirmation (an acquisition over
    ~1.4 s) that could only fail: 465-619 triggers a session for 12-14 detections. A trigger inside a burst whose decode
    is already scheduled over its span is that burst's own energy and is not confirmed. (The receiver here is idle, so
    the R-anchor 2-slot cap of idle and control windows is lifted, as the detected-ACK test does, to decode the burst.)"""
    from arq.link import AdaptiveLink
    a, b = build_stations(b"x" * 600, max_burst=16, rungs=[3], settings_overrides={"anchor_slot_cap": None})
    from arq.frame import Frame, FrameType
    n = 8
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 60, burst_len=n,
                    end_of_turn=(i == n - 1)) for i in range(n)]
    audio, _rung = a.link.transmit(frames, built_k=a.link.link(3).k)
    ch = RadioChannel(a.fs, snr4k_db=14.0, cfo_hz=8.0, seed=5)
    ch.emit("initiator", 0.5, audio)
    calls = []
    orig = srx.StreamingReceiver._pn_confirm

    def counted(self, buf, t0_s):
        calls.append(t0_s)
        return orig(self, buf, t0_s)
    monkeypatch.setattr(srx.StreamingReceiver, "_pn_confirm", counted)
    clock = {"t": 0.0}
    cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"],
                                      advance=lambda dt: clock.__setitem__("t", clock["t"] + dt))
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=8.0), reply_at_s=0.5)
    assert out.n_heard == n, out.n_heard
    burst_s = audio.size / a.fs
    hops_in_burst = burst_s / (rx._subwindow_samples() / srx.DETECT_HOP_FRACTION / a.fs)
    first_end = 0.5 + float(a.link.link(3).keydown_airtime_s(1))
    assert calls and max(calls) <= first_end + 0.3, (
        f"a PN confirmation ran inside the followed burst: {[round(c, 2) for c in calls]}, the first frame ended at "
        f"{first_end:.2f} s of a {burst_s:.1f} s burst (~{hops_in_burst:.0f} hops)")


def _behind_real_time(monkeypatch, detected_kinds):
    """A responder's window with its reply shapes scheduled, the peer keying 3 s late, and every speculative decode (a
    span from the window's opening) costing 3 s of the clock, as a failed decode on a slow or loaded machine does."""
    monkeypatch.setattr(srx, "DETECTED_KINDS", detected_kinds)
    a, b = build_stations(b"x" * 300, max_burst=16, rungs=[3])
    from arq.frame import Frame, FrameType
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=0, payload=b"\x01" * 60, burst_len=1, end_of_turn=True)]
    audio, _rung = a.link.transmit(frames, built_k=a.link.link(3).k)
    t_key = 3.5
    ch = RadioChannel(a.fs, snr4k_db=14.0, cfo_hz=8.0, seed=5)
    ch.emit("initiator", t_key, audio)
    clock = {"t": 0.0}
    orig = srx.StreamingReceiver._span_decode
    order: list[float] = []

    def slow(self, buf, lo_s, hi_s, **kw):
        out = orig(self, buf, lo_s, hi_s, **kw)
        order.append(float(lo_s))
        if lo_s == 0.0:
            clock["t"] += 3.0
        return out
    monkeypatch.setattr(srx.StreamingReceiver, "_span_decode", slow)
    cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"], scheduled_end=True,
                                      advance=lambda dt: clock.__setitem__("t", clock["t"] + dt))
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=30.0), reply_at_s=0.5)
    return out, order, t_key + audio.size / a.fs


def test_behind_real_time_a_confirmed_frame_is_decoded_before_stale_speculative_spans(monkeypatch):
    """Stack-sim 2026-11-23 (mpg10 s3 A_win_6, reproduced by `scripts/fd_replay.py --realtime`): behind real time every
    stale reply-shape decode was due at once, and in due order six of them (5-9 s each) ran ahead of a KEEPALIVE the
    detector had confirmed, which was never decoded. A confirmed frame's decode runs first among the due entries. The
    receiver schedules no frame-shape speculative decodes since B3 (option A, the arms deleted at the merge), so the
    stale-shape case that discriminated the ordering no longer exists; the ordering (`DETECTED_KINDS` first) is kept as
    the guard for the detected-ACK shapes, and this checks the deployable's case: the confirmed frame on time."""
    out, order, key_end = _behind_real_time(monkeypatch, srx.DETECTED_KINDS)
    assert out.n_heard == 1, out.n_heard
    late = out.elapsed_at_stop_s - key_end
    assert late <= 1.0, (f"heard {late:.2f} s after the frame ended", order)


@pytest.mark.parametrize("stall_s, listen_s", [(10.0, 30.0), (30.0, 8.0)])
def test_a_stalled_read_is_decoded_as_a_backlog(monkeypatch, stall_s, listen_s):
    """Audit 1.2 (2026-11-23): the loop reads nothing while it decodes, so after a long decode one read hands back the
    whole backlog. A backlog the arena holds is detected and decoded like any audio. One that crosses the ceiling and
    the arena at once (a 30 s stall against an 8 s ceiling: on a Pi 4 an 8.6 s mpg10 decode is ~35 s) raised
    "exceeded max_span_s before the ceiling", judged by the loop's look at the clock before the read; it now keeps what
    fits, decodes it and resolves (owner GO 2026-10-21). The idle 2-slot anchor cap is lifted to decode the burst, as the
    followed-burst test does. Under `dack` (the default since 2026-11-24) the detector's first confirmation here is frame
    3 and only the expected first-frame decode can find the burst's start (a coherent burst is followed only from its
    first frame): the detected frame dropped that decode, and the window heard 1 of 4 (defect, fixed the same day)."""
    from arq.frame import Frame, FrameType
    from arq.link import AdaptiveLink
    a, b = build_stations(b"x" * 600, max_burst=16, rungs=[3], settings_overrides={"anchor_slot_cap": None})
    n = 4
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 60, burst_len=n,
                    end_of_turn=(i == n - 1)) for i in range(n)]
    audio, _rung = a.link.transmit(frames, built_k=a.link.link(3).k)
    ch = RadioChannel(a.fs, snr4k_db=14.0, cfo_hz=8.0, seed=5)
    ch.emit("initiator", 0.5, audio)
    clock = {"t": 0.0, "stalled": False}

    def advance(dt):
        if not clock["stalled"] and clock["t"] >= 0.6:
            clock["stalled"], clock["t"] = True, clock["t"] + stall_s
        else:
            clock["t"] += dt
    cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"], advance=advance)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=listen_s), reply_at_s=0.5)
    assert clock["stalled"], "the read never stalled, so this proves nothing"
    assert out.n_heard == n, (out.n_heard, out.burst_end_reason)



def _heard_burst_with_shapes(monkeypatch, speculative_kinds):
    """A responder's window with its reply shapes scheduled and an 8-frame burst keyed at the expected reply time; every
    span decode recorded as (lo, first_slot_only, frames heard)."""
    from arq.frame import Frame, FrameType
    from arq.link import AdaptiveLink
    monkeypatch.setattr(srx, "SPECULATIVE_KINDS", speculative_kinds)
    a, b = build_stations(b"x" * 600, max_burst=16, rungs=[3], settings_overrides={"anchor_slot_cap": None})
    n = 8
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 60, burst_len=n,
                    end_of_turn=(i == n - 1)) for i in range(n)]
    audio, _rung = a.link.transmit(frames, built_k=a.link.link(3).k)
    ch = RadioChannel(a.fs, snr4k_db=14.0, cfo_hz=8.0, seed=5)
    ch.emit("initiator", 0.5, audio)
    calls: list[tuple[float, bool, int]] = []
    orig = srx.StreamingReceiver._span_decode

    def spy(self, buf, lo_s, hi_s, **kw):
        out = orig(self, buf, lo_s, hi_s, **kw)
        calls.append((float(lo_s), bool(kw.get("first_slot_only")), sum(f is not None for f in out[0])))
        return out
    monkeypatch.setattr(srx.StreamingReceiver, "_span_decode", spy)
    clock = {"t": 0.0}
    cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"], scheduled_end=True,
                                      advance=lambda dt: clock.__setitem__("t", clock["t"] + dt))
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=20.0), reply_at_s=0.5)
    first_hit = next(i for i, c in enumerate(calls) if c[2] > 0)
    respec = [c for c in calls[first_hit + 1:] if c[0] == 0.0 and c[1]]
    return out, n, respec, calls


def test_once_the_reply_is_heard_no_reply_shape_decode_re_reads_it(monkeypatch):
    """Stack-sim 2026-11-23: every speculative span opens at the window's opening (2026-11-22), so the cleanup that drops
    expectations inside a heard burst (`b_lo <= lo`) stopped matching them, and each later reply-shape decode re-read
    the burst's first frame at full price (394 such decodes in 144 of 826 windows with a hit). A burst heard from the
    reply's start leaves no room for an earlier frame, so its expectations are dropped. Since B3 (option A, the arms
    deleted at the merge) the receiver schedules no frame-shape decodes to re-read with; the cleanup stays as the guard
    for the detected-ACK shapes, and this checks the deployable: no speculative decode re-reads the heard burst."""
    out, n, respec, calls = _heard_burst_with_shapes(monkeypatch, srx.SPECULATIVE_KINDS)
    assert out.n_heard == n, (out.n_heard, calls)
    assert not respec, f"speculative decodes re-read the heard burst: {respec}"



def _first_window(rung: int, seed: int, *, carried_ref=None, at_s: float = 0.15):
    """A responder's first idle window with the caller's CONNECT keyed ``at_s`` in (acceptance F A2's opening: 0.15 s;
    past the window's 3.4 s ceiling, a window of the channel's noise alone)."""
    a, b = build_stations(b"CQ DE FRACTOR TEST 20B", max_burst=1, rungs=[rung])
    if carried_ref is not None:
        b.link._fd_noise_ref = list(carried_ref)
    ch = RadioChannel(a.fs, snr4k_db=26.0, cfo_hz=8.0, seed=seed)
    audio, _r = a.link.transmit(a.sess.start().frames, built_k=a.link.link(rung).k)
    ch.emit("initiator", at_s, audio)
    clock = {"t": 0.0}

    def adv(dt):
        clock["t"] += dt
    cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"], advance=adv)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=3.4), reply_at_s=None)
    return out, rx, clock["t"]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_connect_already_on_the_air_in_the_first_window_is_heard(seed):
    """2026-11-25 (acceptance F A2, wall-clock sim): with no noise history, the trigger's reference was the frame's own
    sub-windows (a padded rung-0 CONNECT repeats: 0.67-0.83 against its peak of 0.999), so the first CONNECT was never
    detected and every seed paid a timeout. The hops judged on that reference are judged again on the first quiet
    sub-window, and the frame is heard within 0.6 s of its end (1.00 s), one look per peak."""
    out, rx, t = _first_window(0, seed)
    assert out.n_heard == 1 and rx.acct.rejudged_triggers == 1, (out.n_heard, rx.acct.rejudged_triggers)
    assert t < 1.6, t


@pytest.mark.parametrize("rung", [0, 3])
def test_noise_alone_takes_no_second_look(rung):
    """The second look's bar (REJUDGE_K, ten times the trigger's) is set above noise against the quietest median: in a
    first window of the channel's noise alone it fires on no seed (calibrated on 12, held here on 4 per rung)."""
    for seed in (1, 2, 3, 4):
        out, rx, _t = _first_window(rung, seed, at_s=20.0)
        assert out.n_heard == 0 and rx.acct.rejudged_triggers == 0, (seed, rx.acct.rejudged_triggers)


def test_a_running_stations_history_still_hears_the_connect():
    """With the history a running station carries (the previous window's reference) the trigger fires on its first look,
    but the padded CONNECT's repetition also misleads the PN confirmation's timing (rho 0.35, the audit's §12 note), so
    that look fails; a later hop's second look confirms it. Heard either way."""
    _o, rx_prev, _t = _first_window(0, 2)
    ref = list(rx_prev.link._fd_noise_ref)
    assert len(ref) >= srx.NOISE_REF_MIN and np.median(ref) > 0.0
    out, _rx, t = _first_window(0, 1, carried_ref=ref)
    assert out.n_heard == 1 and t < 1.6, (out.n_heard, t)


@pytest.mark.parametrize("history, start", [
    (None, 0.5),                          # no measured replies yet: timed from the declared turnaround, unchanged
    ([1.0, 1.1], 1.09 + 0.1),             # measured later than the declaration: their 0.9 quantile plus the guard
    ([0.2, 0.3], 0.5),                    # measured earlier: the declaration still bounds it
])
def test_the_expected_first_decode_waits_for_the_measured_reply_start(monkeypatch, history, start):
    """Stack-sim mpm6 s1 (2026-11-27, `v9_r3_step1_2026-11-26.md` 23:05): every rung-11 reply of the session began
    after the declared 0.5 s turnaround, so the expected-first decode ran before the reply's first frame was in; one
    reply whose preamble read rho 0.432 under a fade (bar 0.45) was lost whole, 6 clean frames at +6.5 dB. The decode
    is timed from the later of the declaration and the replies this session has measured."""
    from arq.link import AdaptiveLink
    from arq.turn import TurnConfig, TurnRole, TurnSession
    from arq.wallclock_sim import WallClockStreamingCapture
    monkeypatch.setattr(srx._CarrierTracker, "update", lambda self, rms, elapsed: None)
    monkeypatch.setattr(srx.StreamingReceiver, "_narrowband_line", lambda self, buf: False)
    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=8, rungs=[3], settings_overrides={"anchor_slot_cap": None})
    ch = RadioChannel(a.fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    clock = {"t": 0.0}
    cap = WallClockStreamingCapture(ch, "responder", t0=0.0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    link = AdaptiveLink()
    if history is not None:
        link._fd_reply_starts = list(history)
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    calls: list[tuple[float, float, bool]] = []
    orig = srx.StreamingReceiver._span_decode

    def spy(self, buf, lo_s, hi_s, **kw):
        calls.append((float(lo_s), float(hi_s), bool(kw.get("first_slot_only"))))
        return orig(self, buf, lo_s, hi_s, **kw)

    monkeypatch.setattr(srx.StreamingReceiver, "_span_decode", spy)
    rx = srx.StreamingReceiver(link, sess, scheduled_end=True)
    rx.receive_window(cap, TurnAction(frames=[], listen_s=8.0), reply_at_s=0.5)
    rl = link.link(link.rx_rung)
    want = start + rl.keydown_airtime_s(1) - float(rl.TAIL_SILENCE_S) + srx.DETECT_DECODE_GUARD_S
    firsts = [c for c in calls if c[2] and c[0] == 0.0]
    assert any(abs(hi - want) < 0.02 for _lo, hi, _f in firsts), (want, calls)


def test_an_anchor_frame_the_detector_missed_is_read_at_the_anchors_end(monkeypatch):
    """4c (owner 2026-12-05; `decode_worker_step_b_2026-11-26.md` 22:47): a responder commanding rung 13 hears the
    initiator's DISCONNECT, one frame on the anchor; the coherent detector missed its preamble (stack-sim `poor`
    +8.75 dB), and the expected decode, timed for rung 13's longer first frame, read it 1.5 s after it ended. An
    anchor-only pass at the anchor's one-frame end reads it within 0.1 s of its end, and the commanded rung's expected
    decode does not re-read it."""
    from arq.frame import Frame, FrameType
    from arq.wallclock_sim import WallClockStreamingCapture
    monkeypatch.setattr(srx._CarrierTracker, "update", lambda self, rms, elapsed: None)
    monkeypatch.setattr(srx.StreamingReceiver, "_narrowband_line", lambda self, buf: False)
    a, b = build_stations(b"x" * 300, doppler=None, max_burst=1, rungs=[3, 13],
                          settings_overrides={"anchor_slot_cap": None})
    audio, _ = a.link.transmit([Frame(type=FrameType.DISCONNECT, session_id=a.sess.session_id)],
                               built_k=a.link.link(3).k)
    ch = RadioChannel(a.fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    ch.emit("initiator", 0.5, audio)
    clock = {"t": 0.0}
    cap = WallClockStreamingCapture(ch, "responder", t0=0.0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    b.link._report_rungs.append(13)
    assert b.link.rx_rung == 13 and b.link.anchor == 3
    calls: list[tuple[float, object]] = []
    orig = srx.StreamingReceiver._span_decode

    def spy(self, buf, lo_s, hi_s, **kw):
        calls.append((float(hi_s), kw.get("only_rungs")))
        return orig(self, buf, lo_s, hi_s, **kw)

    monkeypatch.setattr(srx.StreamingReceiver, "_span_decode", spy)
    rx = srx.StreamingReceiver(b.link, b.sess, scheduled_end=True)
    rx._has_coherent_detector = False                 # the preamble the detector missed
    rx.receive_window(cap, TurnAction(frames=[], listen_s=12.0), reply_at_s=0.5)
    frame_end = 0.5 + audio.size / a.fs
    heard = rx._window_trace.get("heard") or []
    assert heard and heard[0][0] == "efirst" and heard[0][2] <= frame_end + 0.1, (heard, frame_end)
    assert any(only == [3] for _hi, only in calls), calls
    rl13 = b.link.link(13)
    e13 = 0.5 + rl13.keydown_airtime_s(1) - float(rl13.TAIL_SILENCE_S) + srx.DETECT_DECODE_GUARD_S
    assert not any(abs(hi - e13) < 0.02 for hi, _only in calls), (e13, calls)     # no re-read at rung 13's end


def test_a_hosts_dial_ends_an_idle_window_at_once():
    """BACKLOG 4d D1c (`RF-bench` 2026-12-06: a listening TNC held its host's CONNECT 287 s behind one idle window): with
    ``idle_abort`` true from 1.0 s, a responder's idle window of noise alone resolves empty within a poll or two of it,
    where the same window without the hook runs to its 30 s ceiling."""
    a, b = build_stations(b"CQ DE FRACTOR TEST 20B", max_burst=1, rungs=[3])
    for hook in (True, False):
        ch = RadioChannel(a.fs, snr4k_db=26.0, cfo_hz=8.0, seed=5)
        clock = {"t": 0.0}

        def adv(dt):
            clock["t"] += dt
        cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"], advance=adv)
        if hook:
            rx.idle_abort = lambda: clock["t"] >= 1.0
        out = rx.receive_window(cap, TurnAction(frames=[], listen_s=30.0), reply_at_s=None)
        assert out.n_heard == 0
        if hook:
            assert 1.0 <= clock["t"] < 1.6, clock["t"]
        else:
            assert clock["t"] >= 30.0, clock["t"]


def _commanded(link, rung: int) -> None:
    """Make ``link`` fly ``rung`` (as the peer's newest command would)."""
    link._peer_cmd = (rung,) + tuple(link._peer_cmd[1:] if link._peer_cmd else (0, None))


def _data_audio(a, rung: int, n: int) -> np.ndarray:
    """``n`` DATA frames keyed on ``rung`` by station ``a``, one key-down."""
    from arq.frame import Frame, FrameType
    _commanded(a.link, rung)
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 60, burst_len=n,
                    end_of_turn=(i == n - 1)) for i in range(n)]
    audio, keyed = a.link.transmit(frames, built_k=a.link.link(rung).k)
    assert keyed == rung
    return audio


def _detected_window(tx_rung: int, command: int, snr4k_db: float = 14.0):
    """A responder that commanded ``command`` hears one ``tx_rung`` DATA frame keyed at 1.0 s, with no reply expected,
    so only the detector's first-frame decodes run (one per candidate length, rungs 3 and 10 in the plan)."""
    a, b = build_stations(b"x" * 300, max_burst=16, rungs=[3, 10])
    audio = _data_audio(a, tx_rung, 1)
    b.link._report_rungs.append(command)
    t_key = 1.0
    ch = RadioChannel(a.fs, snr4k_db=snr4k_db, cfo_hz=8.0, seed=5)
    ch.emit("initiator", t_key, audio)
    clock = {"t": 0.0}
    cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"],
                                      advance=lambda dt: clock.__setitem__("t", clock["t"] + dt))
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=10.0))
    return out, rx, t_key + audio.size / a.fs


@pytest.mark.parametrize("snr4k_db", [14.0, 0.0])
def test_a_longer_commanded_frame_skips_the_shorter_candidates_decode(snr4k_db):
    """2ad (`cm5_stacksim_2026-12-07.md`, stack-sim wgn0/mpm15): the first DATA came on rung 10 (3.36 s), the detector
    confirmed its preamble, and the receiver decoded at rung 3's candidate end while the frame still keyed. That decode
    cannot pass and ran its full turbo budget: on the CM5 the window resolved 4 s late and at 0 dB the reply deferred
    past the late-reply limit. The band still keys past rung 3's end, so the decode is skipped and rung 10's hears it."""
    out, rx, key_end = _detected_window(10, 10, snr4k_db)
    assert out.n_heard == 1, out.n_heard
    assert rx.acct.outrun_skips >= 1, "the shorter candidate's decode must be skipped, or this proves nothing"
    assert rx.acct.failed_span_decodes == 0, rx.acct.failed_span_decodes
    assert out.elapsed_at_stop_s <= key_end + 0.6, (out.elapsed_at_stop_s, key_end)


def test_an_anchor_frame_under_a_longer_command_is_decoded_at_its_own_end():
    """The guard: a control frame comes on the anchor (rung 3) while the commanded rung is 10. It stops at its end, so
    the band test finds no frame past it and its decode at rung 3's end runs as before (4c's latency kept)."""
    out, rx, key_end = _detected_window(3, 10)
    assert out.n_heard == 1, out.n_heard
    assert rx.acct.outrun_skips == 0, rx.acct.outrun_skips
    assert out.elapsed_at_stop_s <= key_end + 0.6, (out.elapsed_at_stop_s, key_end)


def test_the_band_test_never_calls_a_single_frame_long():
    """The band test's two errors, numerically over noise seeds: a single rung-3 frame read as still keying past its
    end would delay its decode to rung 10's end (latency, never the frame), so it must not happen; a rung-10 frame
    read at rung 3's end must be called keying down to -3 dB@4k, and below the SNR gate the test abstains (None)."""
    a, b = build_stations(b"x" * 300, max_burst=16, rungs=[3, 10])
    fs = a.fs
    rx = srx.StreamingReceiver(b.link, b.sess)
    a3, a10 = _data_audio(a, 3, 1), _data_audio(a, 10, 1)
    ps = float(np.mean(a10[a10 != 0] ** 2))
    t_key = 1.0
    t0 = t_key + b.link.link(3).LEAD_SILENCE_S
    k = rx._coherent_own_k1()[3]
    for snr in (0.0, -3.0, -6.0):
        sig2 = ps / 10 ** (snr / 10) * (fs / 2) / 4000.0
        verdicts = {"r3": [], "r10": []}
        for seed in range(60):
            rng = np.random.default_rng(seed)
            n = int((t0 + k + srx.DETECT_DECODE_GUARD_S) * fs)       # the audio in hand when the decode falls due
            for name, au in (("r3", a3), ("r10", a10)):
                buf = np.sqrt(sig2) * rng.standard_normal(n)
                i = int(t_key * fs)
                buf[i:i + min(au.size, n - i)] += au[:n - i]
                verdicts[name].append(rx._band_outruns(buf, t0, t0 + k))
        assert True not in verdicts["r3"], (snr, verdicts["r3"].count(True))
        if snr >= -3.0:
            assert verdicts["r10"].count(True) >= 57, (snr, verdicts["r10"].count(True))
        else:
            assert verdicts["r10"].count(None) >= 30, (snr, verdicts["r10"].count(None))


def test_the_band_test_reads_a_faded_frame_against_its_own_tail():
    """Amendment 1 (stack-sim mpm15 on the CM5, 2026-12-07): against the whole frame's power, a fade at rung 3's end read
    a rung-13 frame as ended, the doomed decode ran and the reply deferred. Against the frame's last 0.3 s a slow fade
    lowers the reference with the look. Over these 60 `moderate` draws at +15 dB@4k a rung-10 frame reads keying 54 times
    against the whole-frame reference's 47; the bar sits between (51), and a single rung-3 frame never reads keying."""
    from channel_sim.profiles import get_profile
    from channel_sim.watterson import WattersonChannel
    a, b = build_stations(b"x" * 300, max_burst=16, rungs=[3, 10])
    fs = a.fs
    rx = srx.StreamingReceiver(b.link, b.sess)
    a3, a10 = _data_audio(a, 3, 1), _data_audio(a, 10, 1)
    sig2 = float(np.mean(a10[a10 != 0] ** 2)) / 10 ** 1.5 * (fs / 2) / 4000.0
    t_key = 1.0
    t0 = t_key + b.link.link(3).LEAD_SILENCE_S
    k = rx._coherent_own_k1()[3]
    n = int((t0 + k + srx.DETECT_DECODE_GUARD_S) * fs)
    got = {"r3": [], "r10": []}
    for seed in range(60):
        for name, au in (("r3", a3), ("r10", a10)):
            buf = np.sqrt(sig2) * np.random.default_rng(seed).standard_normal(n)
            f = np.asarray(WattersonChannel(get_profile("moderate"), fs=fs, seed=1000 + seed).apply(au).real, float)
            i = int(t_key * fs)
            buf[i:i + min(f.size, n - i)] += f[:n - i]
            got[name].append(rx._band_outruns(buf, t0, t0 + k))
    assert True not in got["r3"], got["r3"].count(True)
    assert got["r10"].count(True) >= 51, got["r10"].count(True)
