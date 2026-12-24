"""The tracker receive-window model (``arq/rx_window_model.py``) and its wiring in the robust
scheduler. Numbers: ``docs/bench_results/crawl_receive_fidelity_2026-09-28.md``."""
from __future__ import annotations

import math

import pytest

from arq import protosim as ps
from arq import rx_window_model as rwm
from arq.rx_window_model import TrackerWindowModel


def _scenario(name):
    return {s.name: s for s in ps.default_scenarios() + ps.deep_fade_scenarios()}[name]


def _crawl_scenario(name):
    """``name`` with the coherent mid rung (10, BACKLOG P-mid 2026-10-08) taken off its ladder.

    These tests are about how the window model resolves CRAWL windows at 0 dB@4k. Rung 10 holds
    that operating point coherently, so with it on the ladder the session never keys a crawl
    rung and there is nothing for the model to resolve; the premise is pinned, not the ladder.
    """
    from dataclasses import replace

    from arq.phy import session_rungs
    return replace(_scenario(name), rungs=tuple(r for r in session_rungs() if r != 10))


def test_the_tracker_is_blind_at_every_crawl_operating_point_measured():
    """The calibration's floor +/- 1 dB and floor + 3 dB points all resolved at the ceiling
    (0 of 24 each), so the model must give p = 0 there -- at 48 kHz."""
    m = TrackerWindowModel()
    for rung, floor in {4: -11.0, 5: -15.0, 6: -20.0, 7: -11.0, 8: -2.0, 9: -7.0}.items():
        for d in (-1.0, 1.0, 3.0):
            assert m.p_carrier(rung, floor + d, 48000.0) == 0.0, (rung, d)
        assert m.p_carrier(rung, 11.0, 48000.0) == 1.0


def test_a_4k_capture_sees_the_same_burst_10_8_db_stronger():
    m = TrackerWindowModel()
    eq = 5.0 - 10.0 * math.log10(24000.0 / 2000.0)
    assert m.p_carrier(7, eq, 4000.0) == pytest.approx(m.p_carrier(7, 5.0, 48000.0))


def test_carrier_resolution_preceded_the_burst_end_before_d3_and_is_held_after_it():
    """Measured on the receiver before 2026-09-28 (``pre``): a carrier-resolved crawl window
    decoded before the burst had ended (rung 6 at +8 dB@4k, 29.1 s early), a shorter emission
    scaled by its length. The fixed receiver (D3) holds the resolution to the frame's end."""
    pre = TrackerWindowModel(variant="pre")
    full = pre.resolve_at(6, 8.0, 48000.0, 0.0, 45.804)
    assert full == pytest.approx(45.804 - 29.11, abs=0.01)
    half = pre.resolve_at(6, 8.0, 48000.0, 0.0, 45.804 / 2)
    assert half == pytest.approx(45.804 / 2 - 29.11 / 2, abs=0.01)
    assert pre.resolve_at(8, 5.0, 48000.0, 0.0, 13.26) > 13.26       # rung 8: +0.10 s late
    fixed = TrackerWindowModel()
    assert fixed.variant == "fixed" and TrackerWindowModel.from_name("tracker-det").variant == "fixed"
    # The deployable default since G12-r (2026-10-10): the detector on every window (T-rw, 2026-10-16).
    assert TrackerWindowModel.from_name("tracker").variant == "fixed"
    assert TrackerWindowModel.from_name("tracker-nodet").variant == "nodet"
    assert fixed.resolve_at(6, 8.0, 48000.0, 0.0, 45.804) == pytest.approx(
        45.804 + rwm.POST_HOLD_OFFSET_S, abs=0.01)
    assert fixed.resolve_at(8, 5.0, 48000.0, 0.0, 13.26) == pytest.approx(
        13.26 + max(0.10, rwm.POST_HOLD_OFFSET_S), abs=0.01)


def test_idle_localization_loss_follows_the_measured_fit():
    m = TrackerWindowModel()
    assert m.p_localization_lost(1.0, 100.0, idle=True) == pytest.approx(math.exp(-0.152), rel=1e-3)
    assert m.p_localization_lost(20.0, 100.0, idle=True) < 0.05
    assert m.p_localization_lost(1.0, 100.0, idle=False) == 0.0


def test_d1_makes_a_robust_control_window_a_crawl_window_except_on_the_pre_variant():
    """An idle robust-capable responder: coherent plan, tries the robust candidates. Before
    D1 that was a ``crawl-loc`` window (the onset could cut the CONNECT); after it, ``crawl``."""
    from arq.link import AdaptiveLink
    from arq.turn import TurnConfig, TurnRole, TurnSession
    link = AdaptiveLink(robust_control=True)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k,
                       config=TurnConfig(frame_airtime_s=1.99))
    sess.start()
    assert TrackerWindowModel(variant="pre").window_kind(link, sess) == "crawl-loc"
    for v in ("fixed", "nodet", "o1", "o2"):
        assert TrackerWindowModel(variant=v).window_kind(link, sess) == "crawl"
    plain = AdaptiveLink()
    sess_p = TurnSession(TurnRole.RESPONDER, session_id=42, k=plain.k,
                         config=TurnConfig(frame_airtime_s=1.99))
    sess_p.start()
    assert TrackerWindowModel().window_kind(plain, sess_p) is None


def test_a_blind_ceiling_inside_a_decodable_crawl_burst_is_held_to_its_end():
    """D3 on the ceiling path, in the model: a robust-capable idle responder whose ceiling falls
    inside the deep CONNECT within the tail tolerance closes at the burst's end + the post-hold
    offset (the real receiver: CONNECT_ACK 8.5 s after the CONNECT, not 39 s before); the
    ``pre`` variant closes at the ceiling, as the receiver did that morning."""
    from types import SimpleNamespace
    from arq.link import AdaptiveLink
    from arq.turn import TurnConfig, TurnRole, TurnSession
    from arq.wallclock_sim import CpuModel, WallClockSim, build_stations
    a, b = build_stations(b"x", robust_control=True)
    ch = ps.ReplayChannel(ps.Scenario.static("s", -15.0, robust_control=True), 0, a.fs,
                          ps.FerModel())
    t_ceil = 168.46
    # A rung-6 emission by the peer that ends 5 s past the ceiling (tolerance 8.5 s), decodable.
    em = SimpleNamespace(station=a.name, rung=6, t_start=t_ceil - 40.0, t_end=t_ceil + 5.0,
                         audio=SimpleNamespace(snr_db=-15.0, ok=[True]))
    ch.emissions = [em]
    ch._clean = lambda e: True
    for name, want in (("tracker-nodet", em.t_end + rwm.POST_HOLD_OFFSET_S), ("tracker-pre", t_ceil)):
        sim = WallClockSim(a, b, ch, cpu=CpuModel(), robust=True, rx_window_model=name)
        got = sim._tracker_close_time(b, 0.0, t_ceil, "crawl")
        assert got == pytest.approx(want, abs=1e-6), (name, got)
    assert sim._tc_reason == "ceiling"
    sim = WallClockSim(a, b, ch, cpu=CpuModel(), robust=True, rx_window_model="tracker-nodet")
    sim._tracker_close_time(b, 0.0, t_ceil, "crawl")
    assert sim._tc_reason == "held"
    # Past the tolerance the partial decode fails and the ceiling stands, as before.
    em.t_end = t_ceil + 20.0
    assert sim._tracker_close_time(b, 0.0, t_ceil, "crawl") == pytest.approx(t_ceil)


def test_the_latency_options_see_what_the_tracker_cannot():
    """O1 sees an in-session crawl burst inside the onset prior; O2 sees any crawl burst down
    to the detector's reach, idle windows included; neither changes a blind window elsewhere.
    ``nodet`` is the receiver without the built detector (the energy tracker alone)."""
    nodet, o1, o2 = (TrackerWindowModel(variant=v) for v in ("nodet", "o1", "o2"))
    blind = dict(rung=7, snr4k_db=-8.0, fs=48000.0)             # p_carrier = 0 here
    assert nodet.seen_by(0, 0, in_prior=True, idle=False, **blind) is None
    assert o1.seen_by(0, 0, in_prior=True, idle=False, **blind) == "schedule"
    assert o1.seen_by(0, 0, in_prior=False, idle=False, **blind) is None
    assert o1.seen_by(0, 0, in_prior=True, idle=True, **blind) is None, "no prior when idle"
    assert o2.seen_by(0, 0, in_prior=False, idle=True, **blind) == "detector"
    assert o2.seen_by(0, 0, in_prior=False, idle=True, rung=7, snr4k_db=-11.0 - 6.5,
                      fs=48000.0) is None, "below the detector's reach"
    assert o2.seen_by(0, 0, in_prior=True, idle=False, rung=3, snr4k_db=-8.0, fs=48000.0) is None
    # Resolution: the detector at the burst end + margin; the schedule at the later of the
    # scheduled decode and the burst end.
    assert o2.resolve_at(7, -8.0, 48000.0, 10.0, 35.56, how="detector") == pytest.approx(35.91)
    assert o1.resolve_at(7, -8.0, 48000.0, 10.0, 35.56, how="schedule",
                         sched_end=36.0) == pytest.approx(36.35)
    assert o1.resolve_at(7, -8.0, 48000.0, 10.0, 35.56, how="schedule",
                         sched_end=30.0) == pytest.approx(35.91)
    assert TrackerWindowModel.in_onset_prior(0.9, 0.0, 0.5)
    assert not TrackerWindowModel.in_onset_prior(2.0, 0.0, 0.5)


def test_draws_are_deterministic_and_seeded():
    a, b, c = TrackerWindowModel(3), TrackerWindowModel(3), TrackerWindowModel(4)
    assert a.draw(0, 5, 1) == b.draw(0, 5, 1)
    assert a.draw(0, 5, 1) != c.draw(0, 5, 1)


def test_unknown_model_is_refused():
    from arq.wallclock_sim import CpuModel, WallClockSim, build_stations
    a, b = build_stations(b"x")
    ch = ps.ReplayChannel(ps.Scenario.static("s", 0.0), 0, a.fs, ps.FerModel())
    with pytest.raises(ValueError):
        WallClockSim(a, b, ch, cpu=CpuModel(), robust=True, rx_window_model="genie")


def test_ideal_is_the_default_and_leaves_no_model_trace():
    rec = ps.run_one(_scenario("h6-static0"), 1)
    assert rec["rx_window_model"] == "ideal" and "rx_window" not in rec


def test_a_blind_crawl_session_resolves_every_crawl_window_at_its_ceiling():
    """h6-static0 (0 dB@4k) flies rungs 7/8 far below the energy tracker's threshold: without
    the crawl burst detector (``tracker``, its default since 2026-10-05) every crawl window the model governs resolves at
    its ceiling, and the session takes longer than under the ideal receiver while still
    completing, with no invariant violated. With the detector (``tracker-det``) those windows are
    DETECTED (the family is 11-13 dB above every floor there) and the session is faster."""
    ideal = ps.run_one(_crawl_scenario("h6-static0"), 1)
    tr = ps.run_one(_crawl_scenario("h6-static0"), 1, rx_window_model="tracker-nodet")
    c = tr["rx_window"]
    # `held` is the ceiling path too: a ceiling inside a crawl burst holds to the burst's end (D3).
    # Two of 35 windows land there since H-overlap R went default-on (2026-10-25).
    assert c["windows"] > 0 and c["carrier"] == 0 \
        and c["ceiling"] + c["held"] == c["windows"] - c["late"]
    assert tr["elapsed_virtual_s"] > ideal["elapsed_virtual_s"]
    assert all(v["ok"] for v in tr["invariants"].values())
    if rwm.DETECT_CAL:
        det = ps.run_one(_crawl_scenario("h6-static0"), 1, rx_window_model="tracker-det")
        d = det["rx_window"]
        assert d["detected"] > 0 and d["detected"] + d["ceiling"] + d["late"] + d["held"] \
            + d["carrier"] + d["scheduled"] >= d["windows"] - 1
        assert det["elapsed_virtual_s"] < tr["elapsed_virtual_s"]
        assert all(v["ok"] for v in det["invariants"].values())


def test_detection_reach_is_keyed_by_preamble_length():
    """L48 on rung 4 and the short control frame; L192 on 5/7/8/9; L384 on 6 -- and the
    calibrated table, once present, is monotone in SNR with P = 0 below and 1 above its span."""
    assert rwm.preamble_len_of(4) == 48 and rwm.preamble_len_of(6) == 384
    assert rwm.preamble_len_of(7) == 192 and rwm.preamble_len_of(7, 4.16) == 48
    assert rwm.preamble_len_of(7, 25.56) == 192 and rwm.preamble_len_of(3) is None
    for L, pts in rwm.DETECT_CAL.items():
        ys = [p[1] for p in pts]
        assert ys == sorted(ys) and 0.0 <= ys[0] and ys[-1] <= 1.0, L
    if rwm.DETECT_CAL:
        assert TrackerWindowModel.p_detect(6, -30.0) == 0.0
        assert TrackerWindowModel.p_detect(4, -5.0) == 1.0
        assert TrackerWindowModel.p_detect(3, 20.0) == 0.0


def test_the_capture_hooks_are_cleared_after_every_window():
    """The model sets ``capture_exclude`` / ``capture_tail_tol`` on the channel only for one
    capture; a leak would change every later ideal-model capture on the same channel."""
    import arq.wallclock_sim as wcs
    box = {}
    orig = wcs.WallClockSim.run

    def run(self, *a, **k):
        box["sim"] = self
        return orig(self, *a, **k)

    wcs.WallClockSim.run = run
    try:
        ps.run_one(_scenario("h6-static0"), 0, rx_window_model="tracker")
    finally:
        wcs.WallClockSim.run = orig
    ch = box["sim"].channel
    assert getattr(ch, "capture_exclude", None) is None
    assert getattr(ch, "capture_tail_tol", None) is None


def test_calibration_tables_cover_the_crawl_family():
    assert set(rwm.CARRIER_CAL) == set(rwm.CARRIER_OFFSET_S) == set(rwm.TAIL_TOL_S) \
        == set(rwm.CAL_FRAME_S) == {4, 5, 6, 7, 8, 9}
