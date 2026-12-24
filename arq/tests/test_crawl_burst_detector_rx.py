"""The crawl burst detector in the streaming receiver (O2, owner gate 12, 2026-09-28).

`docs/bench_results/crawl_burst_detector_2026-09-28.md` has the measurements (`passband-sim`); this
file pins the receiver's rules on synthetic audio:

* the candidate list the detector arms is `AdaptiveLink.receive`'s own, term for term;
* a coherent-only window builds no detector and is byte-identical with the switch on or off;
* an in-session crawl window resolves at the burst's end (+ tail guard), not at its ceiling, and
  the burst-end instant handed to the station is the frame's end;
* an idle robust CONNECT resolves at the CONNECT's end, not at the 168+ s idle ceiling;
* a detection that decodes nothing releases at its computed end and never shortens the ceiling;
* a detection whose start lies past the ceiling does not hold the window (the bounded latch), and
  the per-window decode cap holds.

Each pair runs the receiver with `crawl_detector=False` beside `crawl_detector=True` (named
explicitly: the receiver default is `"idle"` since 2026-10-06, on idle windows only).
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np                                                  # noqa: E402
import pytest                                                       # noqa: E402

from arq.frame import Frame, FrameType                              # noqa: E402
from arq.link import AdaptiveLink                                   # noqa: E402
from arq.phy import resample_rational                               # noqa: E402
from arq.streaming_rx import (                                       # noqa: E402
    ANNOUNCED_TAIL_GUARD_S, CRAWL_DETECT_MAX_DECODES, SAME_START_S, StreamingReceiver)
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession  # noqa: E402
from channel_sim.awgn import snr4k_noise_var                        # noqa: E402
from modem.crawl_burst_detector import Detection, candidate_from_link  # noqa: E402
from radio.streaming import MockStreamingCapture, ScriptedEmission  # noqa: E402
from arq.tests._report import report

NODET = dict(crawl_detector=False)
DET = dict(crawl_detector=True)        # explicit: the receiver default is "idle" since 2026-10-06
FS = 48000.0


def _cfg(link: AdaptiveLink) -> TurnConfig:
    return TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                      cold_start_frame_airtime_s=(
                          max(link.rung_worst_frame_airtime_s(r) for r in link.rungs)
                          if link.robust_control_available else None),
                      k_of_rate=lambda r: link.link(r).k,
                      airtime_of_rate=link.rung_worst_frame_airtime_s)


def _session(link: AdaptiveLink, role=TurnRole.INITIATOR) -> TurnSession:
    sess = TurnSession(role, session_id=42, k=link.k, config=_cfg(link))
    sess.start()
    return sess


def _capture(audio, fs, *, snr4k_db, duration_s, at_s, seed=3):
    std = (1e-4 if snr4k_db is None else
           float(np.sqrt(snr4k_noise_var(float(np.mean(audio ** 2)), snr4k_db, fs, band="real"))))
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(at_s, audio)],
                               duration_s=duration_s, noise_std=std, seed=seed)
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    cap.start()
    return cap


def _data_burst(rung: int, payload: bytes):
    tx = AdaptiveLink(rungs=[3, rung], adaptive=True)
    report(tx, {4: -12.0, 7: -9.0, 6: -18.0}[rung], 0.1)
    assert tx.tx_rung == rung
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=0, payload=payload, end_of_turn=True)]
    audio, r = tx.transmit(frames, built_k=tx.tx_k)
    assert r == rung
    return resample_rational(audio, float(tx.link(r).fs), FS), frames


def _decoded(burst, frames) -> bool:
    heard = [f for f in burst.heard if f is not None]
    return len(heard) == len(frames) and all(h.payload == f.payload and h.type == f.type
                                             for h, f in zip(heard, frames))


# --------------------------------------------------------------------------- #
def test_robust_rx_candidate_links_are_receives_own_candidates():
    """The links the detector arms: the short control frame when armed, the robust control
    candidates under `robust_rx_scan`, the plan's robust rungs -- and nothing on a coherent window."""
    plain = AdaptiveLink()
    assert plain.robust_rx_candidate_links(idle=True, expect_control=False) == []
    assert plain.robust_rx_candidate_links(idle=False, expect_control=False) == []
    robust = AdaptiveLink(robust_control=True)
    idle = robust.robust_rx_candidate_links(idle=True, expect_control=False)
    ctl = [robust._robust_ctl_link(r, b) for r, b in robust._robust_control_rx_candidates()]
    # ... then the plan's robust rungs: a robust session's plan carries the rung the peer's lean
    # control flies (`peer_lean_control_rung`, 5), whose DATA link is robust too.
    plan = [robust.link(r) for r in robust.rx_pass_plan(False) if robust.link(r).is_robust]
    assert [id(x) for x in idle] == [id(x) for x in ctl + plan]      # receive's order, exactly
    # H-ctl (W-v5 B4): the shorter CONNECT tiers and the short lean frame join every idle scan.
    assert all(x.is_robust for x in idle) and {x.rate_idx for x in idle} == {5, 6, 7}
    assert robust.robust_rx_candidate_links(idle=False, expect_control=True) == plan, "not routed"
    robust.engage_robust_establishment()
    plan_c = [robust.link(r) for r in robust.rx_pass_plan(True) if robust.link(r).is_robust]
    assert [id(x) for x in robust.robust_rx_candidate_links(idle=False, expect_control=True)] \
        == [id(x) for x in ctl + plan_c]
    data = AdaptiveLink(rungs=[3, 7], adaptive=True)
    data._reported_snr = -9.0
    assert data.rx_rung == 7
    got = data.robust_rx_candidate_links(idle=False, expect_control=False)
    assert [x.rate_idx for x in got] == [7] and got[0] is data.link(7)


def test_an_unconfirmed_responder_arms_the_detector_for_a_repeated_connect():
    """`receive`'s pass for a responder whose CONNECT_ACK is unconfirmed decodes the initiator's robust re-CONNECT, so
    its candidates are the detector's too, after the plan's rungs as `receive` runs them. Without them the detector
    never saw an 84 s rung-6 CONNECT, the window closed 38 s into it and keyed a recovery into it, twice (stack-sim
    2026-11-10, -6 dB@4k, seed 2). A confirmed session's data window is unchanged."""
    link = AdaptiveLink(robust_control=True, adaptive=True)
    link.engage_robust_establishment()
    link._reported_snr = -6.0
    plan = [link.link(r) for r in link.rx_pass_plan(False) if link.link(r).is_robust]
    before = link.robust_rx_candidate_links(idle=False, expect_control=False)
    assert all(getattr(x, "k", None) != 232 for x in before)
    link._connect_unconfirmed = True
    got = link.robust_rx_candidate_links(idle=False, expect_control=False)
    ctl = [link._robust_ctl_link(r, b) for r, b in link._robust_control_rx_candidates()]
    want = []
    for x in [link._robust_ctl_link(7, 96)] * bool(link._peer_keys_short_lean()) + plan + ctl:
        if id(x) not in {id(w) for w in want}:
            want.append(x)
    assert [id(x) for x in got] == [id(x) for x in want]
    assert {(x.rate_idx, x.k) for x in got if x.k == 232} == {(5, 232), (6, 232), (7, 232)}


def test_a_coherent_only_window_builds_no_detector_and_is_byte_identical():
    link = AdaptiveLink()
    sess = _session(link, TurnRole.RESPONDER)
    assert StreamingReceiver(link, sess)._build_crawl_detector() is None
    a = AdaptiveLink(robust_control=False)
    A = TurnSession(TurnRole.INITIATOR, data=b"hi", session_id=42, k=a.k, config=_cfg(a),
                    callsign="JA1CALL")
    act = A.start()
    audio, r = a.transmit(act.frames, built_k=act.built_k)
    assert r == 3
    out = {}
    for name, kw in (("nodet", NODET), ("det", DET)):
        b = AdaptiveLink()
        B = _session(b, TurnRole.RESPONDER)
        rx = StreamingReceiver(b, B, **kw)
        cap = _capture(audio, FS, snr4k_db=12.0, duration_s=audio.size / FS + 4.0, at_s=0.8)
        burst = rx.capture_burst(cap, TurnAction(listen_s=6.0), None)
        out[name] = (_decoded(burst, act.frames), burst.burst_end_reason,
                     round(float(burst.elapsed_at_stop_s), 4), burst.onset.span_anchor,
                     rx.acct.detect_polls, rx.acct.decode_frames, rx._crawl_det)
    assert out["det"] == out["nodet"] and out["det"][0] and out["det"][6] is None, out


def test_an_in_session_crawl_burst_resolves_at_its_end_not_the_ceiling():
    """Rung 7 at -8 dB@4k (floor + 3, where the energy tracker is blind): the A/B arm waits for
    its 47 s ceiling, the detector arm stops within the tail guard + one poll of the frame's end
    and hands the station that end as the burst-end instant."""
    audio, frames = _data_burst(7, b"FRACTOR" * 8)
    at = 0.6
    end = at + audio.size / FS
    out = {}
    for name, kw in (("nodet", NODET), ("det", DET)):
        link = AdaptiveLink(rungs=[3, 7], adaptive=True)
        link._reported_snr = -9.0
        assert link.rx_rung == 7
        rx = StreamingReceiver(link, _session(link), **kw)
        cap = _capture(audio, FS, snr4k_db=-8.0, duration_s=end + 30.0, at_s=at)
        burst = rx.capture_burst(cap, TurnAction(listen_s=47.0), 0.5)
        out[name] = (_decoded(burst, frames), burst.burst_end_reason,
                     float(burst.elapsed_at_stop_s) - end, rx.acct.crawl_detections,
                     rx.acct.crawl_detect_hits, burst.decoded_end_elapsed_s)
    # Without the detector the reply probes (the rule since v8) also read it at its end: the rung's one-frame shape.
    assert out["nodet"][0] and out["nodet"][1] == "end_of_turn" and out["nodet"][2] <= ANNOUNCED_TAIL_GUARD_S + 0.25, out
    assert out["det"][0] and out["det"][1] == "end_of_turn", out
    assert 0.0 <= out["det"][2] <= ANNOUNCED_TAIL_GUARD_S + 0.25, out
    # The detector fires; the frame-driven receiver may resolve the burst on the expected-frame decode (the commanded
    # rung's frame where the session expects it) before the detection's own decode, so its hit is not required.
    assert out["det"][3] >= 1
    assert out["det"][5] == pytest.approx(end, abs=0.15)


def test_an_idle_robust_connect_resolves_at_the_connects_end():
    """The deep CONNECT 5 s into the responder's idle window at -15 dB@4k: the detector arm (the receiver's default on
    idle windows) decodes it and resolves at the CONNECT's end (H-idle, BACKLOG 3a). A strict xfail from 2026-11-09 to
    2026-11-26: on the old receiver the shorter tiers' geometries spent the two-decode budget before rung 6's frame
    ended. On the frame-driven receiver it resolves 0.29 s past the end on seeds 1-12 (R-check, `r_check_2026-11-26.md`);
    without a detector the frame-driven receiver does not hear it at all, by design (a frame no detector saw and no
    session expected is not heard, `prd_frame_driven_receiver_2026-11-22.md` §4), where the old A/B arm decoded it at
    the idle ceiling."""
    a = AdaptiveLink(robust_control=True)
    a.engage_robust_establishment()
    a._connect_attempts = len(a._connect_tiers()) - 1   # H-ctl's last tier, the deep rung-6 CONNECT
    A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=42, k=a.k, config=_cfg(a),
                    callsign="JA1CALL")
    act = A.start()
    audio, r = a.transmit(act.frames, built_k=act.built_k)
    assert r == 6 and [f.type for f in act.frames] == [FrameType.CONNECT]
    c48 = resample_rational(audio, float(a.link(r).fs), FS)
    off = 5.0
    end = off + c48.size / FS
    out = {}
    for name, kw in (("nodet", NODET), ("det", DET)):
        b = AdaptiveLink(robust_control=True)
        B = TurnSession(TurnRole.RESPONDER, session_id=42, k=b.k, config=_cfg(b))
        idle_act = B.start()
        assert B.is_idle and idle_act.listen_s > end + 30.0
        rx = StreamingReceiver(b, B, **kw)
        cap = _capture(c48, FS, snr4k_db=-15.0, duration_s=end + 90.0, at_s=off, seed=5)
        burst = rx.capture_burst(cap, idle_act, None)
        out[name] = (_decoded(burst, act.frames), float(burst.elapsed_at_stop_s) - end,
                     rx.acct.crawl_detect_hits)
    assert not out["nodet"][0], out
    assert out["det"][0] and 0.0 <= out["det"][1] <= ANNOUNCED_TAIL_GUARD_S + 0.25, out
    assert out["det"][2] == 1


def test_a_false_detection_releases_at_its_computed_end_and_never_shortens_the_ceiling():
    """Noise only, the detector forced to 'see' a rung-7 burst at 2 s: the scheduled decode at
    2 + 25.4 s hears nothing, the window then runs to its 40 s ceiling exactly as without the
    detector. A second forced detection whose end lies PAST the ceiling holds the window to that
    end and no further (the bounded latch); one whose start is past the ceiling holds nothing."""
    link = AdaptiveLink(rungs=[3, 7], adaptive=True)
    link._reported_snr = -9.0
    on_air = candidate_from_link(link.link(7)).on_air_s
    noise = np.zeros(int(FS * 80.0))

    def forced(starts):
        def build():
            class Fake:
                def __init__(self):
                    self.n = 0
                    self.detections = []
                    self.starts = list(starts)

                def feed(self, new):
                    self.n += new.size
                    out = []
                    t = self.n / FS
                    while self.starts and t >= self.starts[0] + 1.0:
                        s = self.starts.pop(0)
                        out.append(Detection(ident=len(self.detections), pattern_len=192,
                                             start_s=s, metric=0.9, cfo_hz=0.0,
                                             candidates=[candidate_from_link(link.link(7))]))
                        self.detections.extend(out)
                    return out

                def armed_lengths(self):
                    return (192,)
            return Fake()
        return build

    def run(starts, listen_s):
        rx = StreamingReceiver(link, _session(link))
        rx._build_crawl_detector = forced(starts)
        cap = _capture(noise, FS, snr4k_db=None, duration_s=80.0, at_s=0.0)
        burst = rx.capture_burst(cap, TurnAction(listen_s=listen_s), 0.5)
        return burst, rx.acct

    plain = StreamingReceiver(link, _session(link), **NODET)
    ref = plain.capture_burst(_capture(noise, FS, snr4k_db=None, duration_s=80.0, at_s=0.0),
                              TurnAction(listen_s=40.0), 0.5)
    # The ceiling, and rule 5's one look past its decode (a preamble and the tail guard, at most).
    assert ref.burst_end_reason == "ceiling" and 40.0 - 0.15 <= ref.elapsed_at_stop_s <= 40.0 + 9.0
    # (a) a false start inside the window: one extra decode, the same ceiling stop
    b, acct = run([2.0], 40.0)
    assert b.burst_end_reason == "ceiling" and acct.crawl_detect_decodes == 1
    assert acct.crawl_detect_hits == 0 and b.elapsed_at_stop_s == pytest.approx(ref.elapsed_at_stop_s, abs=0.15)
    # (b) a false start whose computed end lies past the ceiling: held to that end, then released
    b, acct = run([30.0], 40.0)
    want = 30.0 + on_air + ANNOUNCED_TAIL_GUARD_S
    assert b.burst_end_reason == "ceiling" and acct.crawl_detect_decodes == 1
    assert want - 0.05 <= b.elapsed_at_stop_s <= want + 0.25, (b.elapsed_at_stop_s, want)
    # (c) a start past the ceiling is not this window's burst: the ceiling fires as before
    b, acct = run([41.0], 40.0)
    assert acct.crawl_detections == 0 and b.elapsed_at_stop_s == pytest.approx(ref.elapsed_at_stop_s, abs=0.15)


def test_the_per_window_decode_cap_holds():
    link = AdaptiveLink(rungs=[3, 7], adaptive=True)
    link._reported_snr = -9.0
    rx = StreamingReceiver(link, _session(link))
    sched: dict = {}
    c = candidate_from_link(link.link(7))
    for i in range(CRAWL_DETECT_MAX_DECODES + 3):
        # distinct starts, each past the previous burst's span, so none is suppressed as in-burst
        d = Detection(ident=i, pattern_len=192, start_s=1.0 + i * (c.on_air_s + 1.0), metric=0.9,
                      cfo_hz=0.0, candidates=[c])
        rx._crawl_schedule(sched, d, listen_s=1e6, max_span_s=1e6)
    assert sum(len(v) for v in sched.values()) == CRAWL_DETECT_MAX_DECODES
    assert rx.acct.crawl_detect_refused == 3 and rx.acct.crawl_detections == CRAWL_DETECT_MAX_DECODES
    # an in-burst re-crossing of the same length is suppressed, not scheduled
    rx2 = StreamingReceiver(link, _session(link))
    s2: dict = {}
    rx2._crawl_schedule(s2, Detection(0, 192, 1.0, 0.9, 0.0, [c]), 1e6, 1e6)
    rx2._crawl_schedule(s2, Detection(1, 192, 1.0 + c.on_air_s / 2, 0.7, 0.0, [c]), 1e6, 1e6)
    assert len(s2) == 1 and rx2.acct.crawl_detect_suppressed == 1
    # a refined re-issue of the same ident replaces its entries with later ends
    rx2._crawl_schedule(s2, Detection(0, 192, 1.5, 0.95, 0.0, [c]), 1e6, 1e6)
    assert len(s2) == 1 and s2[0][0][0] == pytest.approx(1.5 + c.on_air_s + ANNOUNCED_TAIL_GUARD_S)


def test_a_re_crossing_of_any_length_is_suppressed_and_never_walks_the_decode():
    """Cross-length suppression (continuous receive, 2026-10-06).

    By refined start, 37 of 40 of gate 12's "mis-timed" detections lay inside a real transmission:
    another pattern length's correlator re-detecting a long frame's payload. Each is that frame, so
    it is suppressed, and the decode stays at the FIRST detection's computed end. A tried variant
    that let a re-crossing within one preamble supersede the scheduled start walked the decode
    forward through an 84 s frame, 20-37 s late (`run_idle_straddle.py`); this pins it out. A
    re-crossing inside a burst whose decode already missed is suppressed too.
    """
    link = AdaptiveLink(rungs=[3, 7], adaptive=True)
    link._reported_snr = -9.0
    rx = StreamingReceiver(link, _session(link))
    rx._crawl_seen = []
    c = candidate_from_link(link.link(7))
    sched: dict = {}
    rx._crawl_schedule(sched, Detection(0, 192, 10.0, 0.9, 0.0, [c]), 1e6, 1e6)
    end = sched[0][0][0]
    for i, (plen, dt) in enumerate([(48, 2.0), (384, 4.0), (48, 6.0), (192, 8.0)], start=1):
        rx._crawl_schedule(sched, Detection(i, plen, 10.0 + dt, 0.7, 0.0, [c]), 1e6, 1e6)
    assert list(sched) == [0] and sched[0][0][0] == end
    assert rx.acct.crawl_detect_suppressed == 4 and rx.acct.crawl_detections == 1
    # past the burst's span, a new detection is a new burst
    rx._crawl_schedule(sched, Detection(9, 48, 10.0 + c.on_air_s + 1.0, 0.9, 0.0, [c]), 1e6, 1e6)
    assert len(sched) == 2
    # inside a burst whose decode missed: suppressed, another decode of the same audio cannot help
    rx2 = StreamingReceiver(link, _session(link))
    rx2._crawl_seen = [(10.0, 10.0 + c.on_air_s)]
    s2: dict = {}
    rx2._crawl_schedule(s2, Detection(0, 48, 30.0, 0.9, 0.0, [c]), 1e6, 1e6)
    assert s2 == {} and rx2.acct.crawl_detect_suppressed == 1


def test_the_idle_scope_builds_the_detector_only_on_an_idle_window():
    """``crawl_detector="idle"`` (continuous receive, 2026-10-06): the idle responder waiting for a
    deep CONNECT gets the detector, an in-session robust window does not (A3's scheduled end covers
    it), and an unknown setting is refused rather than read as truthy."""
    b = AdaptiveLink(robust_control=True)
    B = TurnSession(TurnRole.RESPONDER, session_id=42, k=b.k, config=_cfg(b))
    B.start()
    assert B.is_idle
    assert StreamingReceiver(b, B, crawl_detector="idle")._build_crawl_detector() is not None
    assert StreamingReceiver(b, B, crawl_detector=True)._build_crawl_detector() is not None
    link = AdaptiveLink(rungs=[3, 7], adaptive=True)
    link._reported_snr = -9.0
    sess = _session(link)
    assert not sess.is_idle
    assert StreamingReceiver(link, sess, crawl_detector=True)._build_crawl_detector() is not None
    assert StreamingReceiver(link, sess, crawl_detector="idle")._build_crawl_detector() is None
    with pytest.raises(ValueError):
        StreamingReceiver(link, sess, crawl_detector="on")


def _in_session_pair(b):
    from arq.turn import TurnSession, TurnRole
    a_s = TurnSession(TurnRole.INITIATOR, session_id=42, k=b.k, config=_cfg(b), stream=True)
    b_s = TurnSession(TurnRole.RESPONDER, session_id=42, k=b.k, config=_cfg(b), stream=True)
    act = a_s.start()
    act = b_s.on_burst(act.frames, 0.0, 0.1)
    act = a_s.on_burst(act.frames, 0.0, 0.1)
    b_s.on_burst(act.frames, 0.0, 0.1)
    b.expected_session_id = 42
    return b_s


@pytest.mark.parametrize("kind", ["short_keepalive", "rung8_data"])
def test_an_in_session_window_resolves_at_the_end_of_the_frame_the_peer_keyed(kind):
    """Bench 2026-10-23 (both rigs keyed at once): under H-ctl the peer keys lean control on the
    short frame once our report is at or above -11 dB, but the in-session detector armed only the
    192-symbol preamble, so a short KEEPALIVE was decoded at a rung-8 frame's end, about 8 s late,
    and the peer re-keyed into our reply. The detector now arms the short frame too; a DATA frame on
    the commanded rung still resolves at its own end."""
    from arq.frame import Frame, FrameType
    a = AdaptiveLink(robust_control=True)
    if kind == "short_keepalive":
        tx = a._robust_ctl_link(7, 96)
        f = Frame(type=FrameType.KEEPALIVE, session_id=42, end_of_turn=True, burst_len=1, rate_idx=7)
    else:
        tx = a.link(8)
        f = Frame(type=FrameType.DATA, session_id=42, end_of_turn=True, burst_len=1, rate_idx=8,
                  payload=b"x" * 40)
    audio = np.asarray(tx.transmit_burst([f.to_bits(tx.k)]), float)
    b = AdaptiveLink(robust_control=True)
    b.engage_robust_establishment()
    sess = _in_session_pair(b)
    for snr in np.arange(-12.0, 6.0, 0.5):
        b._reported_snr = float(snr)
        if b.rx_rung == 8:
            break
    assert b.rx_rung == 8 and b._reported_snr >= -11.0 and not sess.expects_control
    a48 = resample_rational(audio, float(tx.fs), FS)
    off = 1.0
    end = off + a48.size / FS
    rx = StreamingReceiver(b, sess)
    cap = _capture(a48, FS, snr4k_db=-3.0, duration_s=end + 60.0, at_s=off, seed=5)
    burst = rx.capture_burst(cap, TurnAction(listen_s=40.0), 0.5)
    assert any(h is not None and h.type is f.type for h in burst.heard)
    assert float(burst.elapsed_at_stop_s) - end <= 1.0, float(burst.elapsed_at_stop_s) - end


@pytest.mark.parametrize("seed", [1, 2])
def test_a_detected_burst_is_not_resolved_on_a_frame_keyed_before_it(seed):
    """Bench 2026-10-24 (both rigs keyed 7.6 s): the receiver missed a coherent rung-3 DATA frame live,
    and when the detector saw the peer's next burst (a 13.3 s rung-8 frame) and scheduled a decode at a
    shorter candidate's end, that decode re-read the whole buffer, found the old frame's `end_of_turn`
    and replied 4.4 s into the rung-8 frame. A detected burst resolves only on a frame of that burst."""
    from arq.frame import Frame, FrameType
    a = AdaptiveLink(robust_control=True)
    t3, t8 = a.link(3), a.link(8)
    f3 = Frame(type=FrameType.DATA, session_id=42, end_of_turn=True, burst_len=1, rate_idx=3, seq=1,
               payload=b"y" * 40)
    f8 = Frame(type=FrameType.DATA, session_id=42, end_of_turn=True, burst_len=1, rate_idx=8, seq=1,
               payload=b"x" * 40)
    a3 = resample_rational(np.asarray(t3.transmit_burst([f3.to_bits(t3.k)]), float), float(t3.fs), FS)
    a8 = resample_rational(np.asarray(t8.transmit_burst([f8.to_bits(t8.k)]), float), float(t8.fs), FS)
    a3 *= np.sqrt(np.mean(a8 ** 2) / np.mean(a3 ** 2)) * 10 ** (-3.0 / 20)   # missed live, rescued later
    gap = np.zeros(int(6.0 * FS))
    b = AdaptiveLink(robust_control=True)
    b.engage_robust_establishment()
    sess = _in_session_pair(b)
    for snr in np.arange(-12.0, 6.0, 0.5):
        b._reported_snr = float(snr)
        if b.rx_rung == 8:
            break
    off = 1.0
    r8_start = off + (a3.size + gap.size) / FS
    r8_end = off + (a3.size + gap.size + a8.size) / FS
    cap = _capture(np.concatenate([a3, gap, a8]), FS, snr4k_db=-3.7, duration_s=r8_end + 60.0,
                   at_s=off, seed=seed)
    rx = StreamingReceiver(b, sess)
    burst = rx.capture_burst(cap, TurnAction(listen_s=60.0), 0.5)
    stop = float(burst.elapsed_at_stop_s)
    # Never inside the rung-8 burst. Since the v8 flip a reply probe reads the rung-3 frame at its own end, before the
    # rung-8 burst starts, which is the probes' purpose; past it, the detection's decode tries only robust candidates
    # (2026-11-11), so it cannot find the earlier coherent frame at all.
    assert stop < r8_start or stop >= r8_end, (stop, r8_start, r8_end)
    if stop >= r8_end:
        assert b.robust_only_decodes >= 1


@pytest.mark.slow
@pytest.mark.parametrize("rung,snr", [(5, -20.0), (6, -15.0)])
def test_an_idle_window_resolves_a_tiered_connect_at_its_end(rung, snr):
    """H-idle (owner option A, 2026-10-24; v5_b4 record): with the tiered CONNECT an idle responder armed
    three nested preamble lengths, each with a 96-bit geometry that ended first; that decode missed while
    the CONNECT was still on the air and dropped the detection, and the other lengths spent the budget, so
    these two resolved at the window's ceiling. Now an idle window schedules only the CONNECT geometry, and
    the best-scoring length among same-start detections wins."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import run_idle_connect_resolve as H
    heard, late = H.one(rung, snr, 1)
    assert heard and late <= 1.0, (heard, late)


def test_a_resolved_burst_reports_when_it_went_off_the_air():
    """H-overlap R's lateness at depth (deep re-fly 4, `RF-bench` 2026-10-25): the carrier tracker
    confirmed no drop, the station had no burst end and R never judged a 11.6 s late reply. The
    receiver now reports the decoded burst's off-air instant from its frames: a robust CONNECT's own
    length, and a coherent burst's announced count from the acquired frame start."""
    from arq.frame import Frame, FrameType
    from arq.link import _ROBUST_CONNECT_BITS
    from arq.turn import TurnRole, TurnSession
    a = AdaptiveLink(robust_control=True)
    tx = a._robust_ctl_link(7, _ROBUST_CONNECT_BITS)
    f = Frame(type=FrameType.CONNECT, session_id=42, end_of_turn=True, burst_len=1, rate_idx=7,
              payload=TurnSession(TurnRole.INITIATOR, session_id=42)._connect_payload())
    audio = resample_rational(np.asarray(tx.transmit_burst([f.to_bits(tx.k)]), float), float(tx.fs), FS)
    b = AdaptiveLink(robust_control=True)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=b.k, config=_cfg(b))
    off = 5.0
    end = off + audio.size / FS
    cap = _capture(audio, FS, snr4k_db=-8.0, duration_s=end + 60.0, at_s=off, seed=2)
    burst = StreamingReceiver(b, sess).capture_burst(cap, TurnAction(listen_s=end + 40.0), 0.5)
    assert any(h is not None for h in burst.heard)
    assert burst.decoded_end_elapsed_s == pytest.approx(end, abs=0.5)

    t3 = a.link(3)
    frames = [Frame(type=FrameType.DATA, session_id=42, end_of_turn=(i == 2), burst_len=3, rate_idx=3,
                    seq=i, payload=bytes([i]) * 40) for i in range(3)]
    audio3 = resample_rational(np.asarray(t3.transmit_burst([x.to_bits(t3.k) for x in frames]), float),
                               float(t3.fs), FS)
    c = AdaptiveLink(robust_control=True)
    sess3 = _in_session_pair(c)
    end3 = off + audio3.size / FS
    cap3 = _capture(audio3, FS, snr4k_db=10.0, duration_s=end3 + 20.0, at_s=off, seed=2)
    burst3 = StreamingReceiver(c, sess3).capture_burst(cap3, TurnAction(listen_s=end3 + 10.0), 0.5)
    assert sum(h is not None for h in burst3.heard) == 3
    assert burst3.decoded_end_elapsed_s == pytest.approx(end3, abs=0.5)


def test_a_refinement_of_a_detection_decoded_too_early_gets_its_own_decode():
    """Turn layer: a noise crossing opens a provisional detection 7.7 s before the true preamble; its decode, at the
    provisional start's computed end, runs before the preamble is in and misses. The refinement of the SAME ident (the
    true preamble, a later start) must then be decoded at its own end, not suppressed by its provisional's span. Replay
    of stack-sim 2026-11-09's dumped window (-2 dB@4k, a 57 s rung-8 train): suppressed, the window resolved only on a
    payload re-crossing that bought the budget's last decode; live it ran to its 237 s ceiling, the reply 45-91 s late.
    A re-issue within ``SAME_START_S`` stays suppressed."""
    link = AdaptiveLink(rungs=[3, 8], adaptive=True)
    link._reported_snr = -3.0
    rx = StreamingReceiver(link, _session(link))
    c = candidate_from_link(link.link(8))
    rx._crawl_seen = [(13.76, 13.76 + c.on_air_s)]
    rx._crawl_missed_start = {0: 13.76}
    sched: dict = {}
    rx._crawl_schedule(sched, Detection(0, 192, 21.43, 0.989, 0.0, [c]), 1e6, 1e6)
    assert list(sched) == [0] and sched[0][0][0] == pytest.approx(21.43 + c.on_air_s + ANNOUNCED_TAIL_GUARD_S)
    assert rx.acct.crawl_detect_rescheduled == 1
    # a payload re-crossing inside the rescheduled burst is still that burst
    rx._crawl_schedule(sched, Detection(1, 192, 27.05, 0.633, 0.0, [c]), 1e6, 1e6)
    assert list(sched) == [0] and rx.acct.crawl_detect_suppressed == 1
    # once only, and never for a re-issue at (nearly) the same start: another decode of that audio cannot help
    rx2 = StreamingReceiver(link, _session(link))
    rx2._crawl_seen = [(13.76, 13.76 + c.on_air_s)]
    rx2._crawl_missed_start = {0: 13.76}
    s2: dict = {}
    rx2._crawl_schedule(s2, Detection(0, 192, 13.76 + SAME_START_S / 2, 0.9, 0.0, [c]), 1e6, 1e6)
    assert s2 == {} and rx2.acct.crawl_detect_suppressed == 1


def test_a_lingering_window_does_not_look_past_its_ceiling(monkeypatch):
    """Rule 5 guards a recovery key-down; a linger window keys nothing on silence, so it ends at its ceiling. With the
    look, four linger windows ran 5-10 s longer each at +12 dB@4k (stack-sim 2026-11-10, 30 kB: 137 s against 112 s)."""
    from arq.turn import TurnState
    audio, _frames = _data_burst(7, b"FRACTOR" * 8)
    stops = {}
    for state in (TurnState.LISTENING, TurnState.LINGER):
        link = AdaptiveLink(rungs=[3, 7], adaptive=True)
        link._reported_snr = -9.0
        sess = _session(link)
        sess.state = state
        rx = StreamingReceiver(link, sess, **DET)
        cap = _capture(np.zeros_like(audio), FS, snr4k_db=-8.0, duration_s=120.0, at_s=0.5)
        burst = rx.capture_burst(cap, TurnAction(listen_s=10.0), 0.5)
        stops[state] = (rx.acct.keydown_defers, float(burst.elapsed_at_stop_s))
    assert stops[TurnState.LISTENING][0] == 1 and stops[TurnState.LINGER][0] == 0, stops
    assert stops[TurnState.LINGER][1] < stops[TurnState.LISTENING][1], stops


def test_an_unconfirmed_responders_arena_holds_a_whole_repeated_connect():
    """A robust CONNECT decodes from part of its frame, and the hold to its end is clamped to the capture arena. Sized
    for the session's bursts, a responder's arena ended 12 s before a repeated 84 s rung-6 CONNECT that it decoded from
    its first 72 s, and its CONNECT_ACK keyed into the rest (stack-sim 2026-11-10, -6 dB@4k: a 12.25 s collision). While
    the CONNECT_ACK is unconfirmed the peer's longest burst is the deepest CONNECT tier's."""
    link = AdaptiveLink(robust_control=True, adaptive=True)
    link.engage_robust_establishment()
    link._reported_snr = -6.0
    rx = StreamingReceiver(link, _session(link, role=TurnRole.RESPONDER), **DET)
    confirmed = rx._peer_burst_bound_s()
    link._connect_unconfirmed = True
    assert link.longest_connect_keydown_s() == pytest.approx(84.108, abs=0.01)
    assert rx._peer_burst_bound_s() >= 84.1 > confirmed


def test_a_clearly_stronger_detection_inside_a_weak_scheduled_span_is_its_own_burst():
    """Idle window, the trace of a stack-sim replay (2026-11-11): an L384 crossing at 0.595 scheduled an 84 s rung-6
    CONNECT span; the real rung-7 CONNECT's L48 preamble 15 s later scored 0.770 and was suppressed inside it, so the
    window resolved at the span's end, 78 s late. A detection of another length that outscores the scheduled one by
    `OUTSCORE_MARGIN` is scheduled too; a payload re-crossing (0.62-0.65) is still suppressed."""
    from arq.link import _ROBUST_CONNECT_BITS
    from arq.streaming_rx import OUTSCORE_MARGIN
    link = AdaptiveLink(robust_control=True)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=_cfg(link))
    c7 = candidate_from_link(link._robust_ctl_link(7, _ROBUST_CONNECT_BITS))
    c6 = candidate_from_link(link._robust_ctl_link(6, _ROBUST_CONNECT_BITS))
    for metric, own in ((0.770, True), (0.595 + OUTSCORE_MARGIN / 2, False)):
        rx = StreamingReceiver(link, sess, **DET)
        rx.expected_end_decode = True
        sched: dict = {}
        rx._crawl_schedule(sched, Detection(0, 384, 41.45, 0.595, 0.0, [c6]), 150.0, 400.0)
        rx._crawl_schedule(sched, Detection(1, 48, 56.17, metric, 0.0, [c7]), 150.0, 400.0)
        assert (1 in sched) is own and 0 in sched, (metric, sched.keys())
        if own:
            assert min(e[0] for e in sched[1]) < min(e[0] for e in sched[0])     # the real burst's decode runs first


def test_a_robust_only_decode_runs_no_coherent_pass():
    """Owner 2026-11-11: the decode at a detected robust burst's end tries only robust candidates. The coherent passes
    were 3.7 of a replayed 74 s window's 4.2 s of CPU (stack-sim `m2_s3_r5/B_slow_1.npy`)."""
    noise = np.random.default_rng(1).normal(0.0, 1e-3, int(20.0 * FS))       # nothing decodes: every pass runs
    for robust_only, coherent in ((False, True), (True, False)):
        link = AdaptiveLink(rungs=[3, 7], adaptive=True)
        link._reported_snr = -9.0
        ran = []
        real = link._decode_at

        def spy(rung, *a, **k):
            ran.append(rung)
            return real(rung, *a, **k)
        link._decode_at = spy
        link.receive(noise, 1, fs=FS, robust_only=robust_only)
        assert 7 in ran and (3 in ran) is coherent, ran
        assert link.robust_only_decodes == int(robust_only)


def test_a_coherent_frame_beside_a_false_robust_detection_decodes_at_the_ceiling(monkeypatch):
    """A false robust detection in a window that also holds a coherent burst: the detection's robust-only decode misses,
    and the window's later decode runs the whole plan, so the coherent frame is decoded, never lost."""
    import arq.streaming_rx as srx
    from arq.frame import Frame, FrameType
    a = AdaptiveLink(robust_control=True)
    t3 = a.link(3)
    f3 = Frame(type=FrameType.DATA, session_id=42, end_of_turn=True, burst_len=1, rate_idx=3, seq=1,
               payload=b"y" * 40)
    a3 = resample_rational(np.asarray(t3.transmit_burst([f3.to_bits(t3.k)]), float), float(t3.fs), FS)
    link = AdaptiveLink(rungs=[3, 7], adaptive=True)
    link._reported_snr = -9.0
    sess = _session(link)
    c7 = candidate_from_link(link.link(7))

    class _Det:
        fired = False

        def feed(self, new):
            if self.fired:
                return []
            self.fired = True
            return [Detection(0, 48, 0.2, 0.9, 0.0, [c7])]          # a false robust detection, due before the burst
        def armed_lengths(self):
            return (48,)
    monkeypatch.setattr(srx.StreamingReceiver, "_build_crawl_detector", lambda self: _Det())
    start = 0.2 + c7.on_air_s + 2.0
    cap = _capture(a3, FS, snr4k_db=10.0, duration_s=start + 40.0, at_s=start)
    rx = StreamingReceiver(link, sess, **DET)
    burst = rx.capture_burst(cap, TurnAction(listen_s=start + 8.0), 0.5)
    assert any(h is not None and h.payload == f3.payload for h in burst.heard), burst.burst_end_reason
    assert link.robust_only_decodes >= 1


@pytest.mark.parametrize("kind", ["lean5_keepalive", "rung7_data"])
def test_a_control_frame_keyed_in_place_of_data_resolves_at_its_own_end(kind):
    """B5 (owner GO 2026-11-25, `prd_detection_schedule_2026-11-25.md`; the weak re-fly s301, s304): a peer told to send
    DATA on the commanded rung keyed a lean control frame instead, and H-ceil, keeping only the commanded geometry,
    decoded it at the data frame's end, 7.8-25 s late. Rule 1 keeps the control geometries beside the commanded one;
    rule 2 lets a DATA frame on the commanded rung, whose shorter control-geometry decode misses first, still resolve at
    its own end."""
    from arq.frame import Frame, FrameType
    a = AdaptiveLink(robust_control=True)
    if kind == "lean5_keepalive":
        tx = a._robust_ctl_link(5, 96)
        f = Frame(type=FrameType.KEEPALIVE, session_id=42, end_of_turn=True, burst_len=1, rate_idx=7)
    else:
        tx = a.link(7)
        f = Frame(type=FrameType.DATA, session_id=42, end_of_turn=True, burst_len=1, rate_idx=7,
                  payload=b"x" * 40)
    audio = np.asarray(tx.transmit_burst([f.to_bits(tx.k)]), float)
    b = AdaptiveLink(robust_control=True)
    b.engage_robust_establishment()
    sess = _in_session_pair(b)
    for snr in np.arange(-16.0, 6.0, 0.5):
        b._reported_snr = float(snr)
        if b.rx_rung == 7:
            break
    assert b.rx_rung == 7 and not sess.expects_control
    a48 = resample_rational(audio, float(tx.fs), FS)
    off = 1.0
    end = off + a48.size / FS
    rx = StreamingReceiver(b, sess)
    assert rx.expected_end_decode
    cap = _capture(a48, FS, snr4k_db=-3.0, duration_s=end + 60.0, at_s=off, seed=5)
    burst = rx.capture_burst(cap, TurnAction(listen_s=50.0), 0.5)
    assert any(h is not None and h.type is f.type for h in burst.heard), burst.heard
    assert float(burst.elapsed_at_stop_s) - end <= 1.0, float(burst.elapsed_at_stop_s) - end


def test_nested_correlators_at_one_start_merge_in_session_and_a_stronger_one_is_its_own_burst():
    """B5 rules 3 and 4 (the weak re-fly s300): in session, a detection of another preamble length at the same start
    (the nested correlators on one preamble) joins the scheduled detection's geometries instead of being suppressed,
    and a detection that outscores a scheduled one of another length by `OUTSCORE_MARGIN` is its own burst, as on an
    idle window. A payload re-crossing seconds into the frame is still suppressed."""
    from arq.streaming_rx import NESTED_START_S, OUTSCORE_MARGIN
    b = AdaptiveLink(robust_control=True)
    b.engage_robust_establishment()
    sess = _in_session_pair(b)
    assert not sess.is_idle
    c7 = candidate_from_link(b.link(7))
    c5 = candidate_from_link(b._robust_ctl_link(5, 96))
    # rule 3: L48 at 13.733, then L192 at 13.691 (s300's starts) -> both scheduled, each from its own start
    rx = StreamingReceiver(b, sess)
    sched: dict = {}
    rx._crawl_schedule(sched, Detection(0, 48, 13.733, 0.85, 0.0, [c7]), 1e6, 1e6)
    rx._crawl_schedule(sched, Detection(2, 192, 13.691, 0.84, 0.0, [c5]), 1e6, 1e6)
    assert sorted(sched) == [0, 2] and rx.acct.crawl_detect_suppressed == 0, sched
    assert sched[2][0][2] == 13.691                               # its own start, not the first detection's
    # an early provisional first (stack-sim wgnm2 s1: L48 at 0.009, the true L192 preamble at 0.46): the second decodes
    # from its own start and its refinement replaces its own entries
    rx3 = StreamingReceiver(b, sess)
    s3: dict = {}
    rx3._crawl_schedule(s3, Detection(0, 48, 0.009, 0.7, 0.0, [c7]), 1e6, 1e6)
    rx3._crawl_schedule(s3, Detection(1, 192, 0.30, 0.66, 0.0, [c5]), 1e6, 1e6)
    rx3._crawl_schedule(s3, Detection(1, 192, 0.461, 0.9, 0.0, [c5]), 1e6, 1e6)
    assert s3[1][0][2] == 0.461 and s3[1][0][0] == pytest.approx(0.461 + c5.on_air_s + ANNOUNCED_TAIL_GUARD_S), s3
    # a re-crossing well past the start is still suppressed
    rx._crawl_schedule(sched, Detection(3, 192, 13.733 + 4 * NESTED_START_S, 0.7, 0.0, [c5]), 1e6, 1e6)
    assert rx.acct.crawl_detect_suppressed == 1 and sorted(sched) == [0, 2]
    # rule 4: a near-threshold L384 at 1.4 s, then the true L192 preamble inside its span, outscoring it
    for metric, own in ((0.839, True), (0.598 + OUTSCORE_MARGIN / 2, False)):
        rx2 = StreamingReceiver(b, sess)
        s2: dict = {}
        rx2._crawl_schedule(s2, Detection(1, 384, 1.385, 0.598, 0.0, [c7]), 1e6, 1e6)
        rx2._crawl_schedule(s2, Detection(2, 192, 13.691, metric, 0.0, [c5]), 1e6, 1e6)
        assert (2 in s2) is own and 1 in s2, (metric, s2.keys())


def test_a_long_window_still_hears_a_burst_after_noise_spent_many_decodes():
    """BACKLOG 2l re-checked on the frame-driven receiver (R-check, 2026-11-26): the old receiver spent its two crawl
    decodes a window on noise and went deaf (one traced hold window: 4 rung-7 bursts at +6 dB unheard over 477 s,
    `crawl_budget_and_estimator_2026-11-14.md`). Here seven false detections over noise, spread through a 240 s
    in-session window one rung-7 frame apart (none inside another's span), each decoded and released, and a real
    rung-7 burst at 192 s: the cap counts decodes pending at once, not decodes spent, so the burst is heard."""
    audio, frames = _data_burst(7, b"FRACTOR" * 8)
    at = 192.0
    link = AdaptiveLink(rungs=[3, 7], adaptive=True)
    link._reported_snr = -9.0
    false_starts = [2.0 + 27.0 * i for i in range(7)]      # 2 ... 164 s; a rung-7 frame is 25.6 s
    assert len(false_starts) > CRAWL_DETECT_MAX_DECODES

    def build():
        class Fake:
            def __init__(self):
                self.n, self.detections = 0, []
                self.starts = list(false_starts) + [at]

            def feed(self, new):
                self.n += new.size
                out = []
                while self.starts and self.n / FS >= self.starts[0] + 1.0:
                    s = self.starts.pop(0)
                    out.append(Detection(ident=len(self.detections) + len(out), pattern_len=192, start_s=s,
                                         metric=0.9, cfo_hz=0.0, candidates=[candidate_from_link(link.link(7))]))
                self.detections.extend(out)
                return out

            def armed_lengths(self):
                return (192,)
        return Fake()
    rx = StreamingReceiver(link, _session(link), **DET)
    rx._build_crawl_detector = build
    cap = _capture(audio, FS, snr4k_db=6.0, duration_s=300.0, at_s=at)
    burst = rx.capture_burst(cap, TurnAction(listen_s=240.0), 0.5)
    assert _decoded(burst, frames), (burst.burst_end_reason, rx.acct.crawl_detect_decodes, rx.acct.crawl_detect_refused)
    assert rx.acct.crawl_detect_refused == 0 and rx.acct.crawl_detect_decodes >= len(false_starts)


@pytest.mark.parametrize("gap_s", [10.0, 24.0], ids=["inside-a-pending-span", "inside-a-missed-span"])
def test_a_real_burst_starting_inside_a_noise_crossings_span_is_heard(gap_s):
    """R-check of 2l (2026-11-26): a noise crossing of the same preamble length (metric 0.62, the record's false-alarm
    level) claims a rung-7 span; the peer's real burst (0.95) starts inside it, while that span's decode is still
    pending (10 s in) or after it missed (24 s in, detected past the span's end). A clearly stronger detection is its own
    burst (B5 rule 4's margin), whatever its length."""
    audio, frames = _data_burst(7, b"FRACTOR" * 8)
    t_false = 20.0
    at = t_false + gap_s
    link = AdaptiveLink(rungs=[3, 7], adaptive=True)
    link._reported_snr = -9.0
    lag = 1.0 if gap_s < 20.0 else 2.5          # the second case's detection lands after the false span's decode

    def build():
        class Fake:
            def __init__(self):
                self.n, self.detections = 0, []
                self.script = [(t_false, 0.62, 1.0), (at, 0.95, lag)]

            def feed(self, new):
                self.n += new.size
                out = []
                while self.script and self.n / FS >= self.script[0][0] + self.script[0][2]:
                    s, m, _ = self.script.pop(0)
                    out.append(Detection(ident=len(self.detections) + len(out), pattern_len=192, start_s=s,
                                         metric=m, cfo_hz=0.0, candidates=[candidate_from_link(link.link(7))]))
                self.detections.extend(out)
                return out

            def armed_lengths(self):
                return (192,)
        return Fake()
    rx = StreamingReceiver(link, _session(link), **DET)
    rx._build_crawl_detector = build
    cap = _capture(audio, FS, snr4k_db=6.0, duration_s=160.0, at_s=at)
    burst = rx.capture_burst(cap, TurnAction(listen_s=100.0), 0.5)
    assert _decoded(burst, frames), (burst.burst_end_reason, rx.acct.crawl_detect_suppressed,
                                     rx.acct.crawl_detect_decodes)


@pytest.mark.parametrize("rung,n,ladder", [(3, 8, [0, 3, 7]), (0, 31, [3, 0, 7])], ids=["rung3x8", "rung0x31"])
def test_a_coherent_burst_under_a_robust_span_past_the_ceiling_is_decoded(monkeypatch, rung, n, ladder):
    """R-check of 2o (2026-11-26): on the old receiver a robust detection whose span ran past the window's ceiling
    resolved the window on its robust-only decode, and a 31-frame rung-0 burst at +28.75 dB@4k was lost (stack-sim
    2026-11-14). Here a false robust detection at 0.2 s holds a rung-7 span (25.6 s) well past a 10 s ceiling, and a
    coherent burst on the commanded rung (rung 3 x 8, and the original's rung 0 x 31) starts at 3 s, inside it, at
    +28.75 dB@4k: the frame-driven receiver decodes the burst, whatever the robust span does."""
    import arq.streaming_rx as srx
    # The data rung is never the ladder's anchor: this session waits for control, and in a control window the anchor
    # pass decodes at most 2 slots (R-anchor), so a data burst on the anchor would measure that cap, not 2o (2 of 31,
    # found building this test). [3, 0, 7] is the shipped ladder's shape for the original's rung 0 (anchor rung 3).
    link = AdaptiveLink(rungs=ladder, adaptive=True)
    link._reported_snr = 28.0
    if rung == 0:                      # the original's rung, commanded by our newest report (the Doppler gate not modelled)
        link._report_rungs.append(0)
    r = link.rx_rung
    assert r == rung and link.anchor != rung
    tx = link.link(r)
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, burst_len=n, end_of_turn=(i == n - 1), rate_idx=r,
                    payload=bytes([65 + i]) * 40) for i in range(n)]
    audio = resample_rational(np.asarray(tx.transmit_burst([f.to_bits(tx.k) for f in frames]), float),
                              float(tx.fs), FS)
    sess = _session(link)
    c7 = candidate_from_link(link.link(7))

    class _Det:
        fired = False

        def feed(self, new):
            if self.fired:
                return []
            self.fired = True
            return [Detection(0, 192, 0.2, 0.62, 0.0, [c7])]
        def armed_lengths(self):
            return (192,)
    monkeypatch.setattr(srx.StreamingReceiver, "_build_crawl_detector", lambda self: _Det())
    at = 3.0
    assert 0.2 + c7.on_air_s > 10.0 and at + audio.size / FS > 10.0
    cap = _capture(audio, FS, snr4k_db=28.75, duration_s=at + audio.size / FS + 40.0, at_s=at)
    rx = StreamingReceiver(link, sess, **DET)
    burst = rx.capture_burst(cap, TurnAction(listen_s=10.0), 0.5)
    got = {h.seq for h in burst.heard if h is not None and h.type == FrameType.DATA}
    assert len(got) >= n - 1, (r, sorted(got), burst.burst_end_reason)
    assert rx.acct.crawl_detections == 1, "the robust span must be in play, or the test measures nothing"
