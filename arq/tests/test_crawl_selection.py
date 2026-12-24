"""Crawl rungs 4/5/6 selected on expected goodput from their measured FER surface.

Owner gate 2026-09-17, crawl-rung selection option (b) (`docs/bench_results/ws2_on_air_2026-09-14.md`):
the crawl rungs used to be admitted at `snr_floor_db + margin_db` and ranked by raw bps, so with an
accurate in-burst SNR report the robust session held rung 6 where rung 5 still delivers. They are now
priced the way the coherent rungs are: expected delivered goodput read off a measured FER curve
(`arq.fer_surface_crawl`, emitted by `scripts/run_crawl_fer_surface.py`), per key-down at the
emitter-truth frame airtime. Evidence class of every number here: sim.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest

import arq.fer_surface_crawl as crawl
from arq.airtime import KEYDOWN_LOSS_COST, CostModel
from arq.link import AdaptiveLink
from arq.phy import RungLink, session_rungs
from arq.rate_control import DEFAULT_LADDER, RateController, expected_fer

CRAWL = (4, 5, 6)
GRID = crawl.SNR_GRID_DB


def _point(rung: int):
    return DEFAULT_LADDER[rung]


def _goodput(rung: int, snr: float, channel: str) -> float:
    p = _point(rung)
    return CostModel().keydown_goodput_bps(p.frame_airtime_s, expected_fer(p, snr, channel),
                                           p.block_bits)


# --------------------------------------------------------------------------- the model's inputs
def test_crawl_frame_airtime_is_the_emitted_airtime():
    """The pricing reads `OperatingPoint.frame_airtime_s`; it must be what the rung emits (FD1)."""
    for r in CRAWL:
        assert _point(r).frame_airtime_s == pytest.approx(RungLink(r).frame_airtime_s, abs=1e-9)
        assert _point(r).block_bits == RungLink(r).k


def test_every_crawl_rung_has_a_curve_on_every_channel_and_nothing_else_does():
    # Derived from the ladder, NOT from a literal rung tuple. This guard used to compare against
    # `CRAWL = (4, 5, 6)` and went red the moment rungs 7/8/9 were measured and given curves
    # (2026-09-25, A2) -- the third time a guard in this repo has been pinned to `(16, 17, 18)` or
    # a ladder literal and gone stale under a ladder change. Stated as "every robust rung priced by
    # this surface has a curve, and the surface carries nothing else", it holds before and after
    # that change and fails loudly for the two things it exists to catch: a robust rung given a
    # `fer_key` with no curve behind it, and a curve no rung points at.
    surfaced = {p.fer_key for p in DEFAULT_LADDER if p.mode == "robust" and p.fer_key}
    # v8: rung 4 prices on its 448-bit block's row; the 96-bit row stays, for its control frame and the corpus, and
    # rung 5's 560-bit row stays as F2's record (it fired on `flutter`, so rung 5 keeps its frame).
    assert set(crawl.FER_SURFACE) - surfaced == {"robust-crawl-establish", "turn-layer-r5-560"}
    assert surfaced <= set(crawl.FER_SURFACE)
    assert {"static", "good", "moderate", "poor", "flutter"} <= set(crawl.CHANNELS)
    for key, per in crawl.FER_SURFACE.items():
        if key == "turn-layer-r5-560":
            continue                                  # F2's record, unpriced: its flutter row is why it was not adopted
        assert set(per) == set(crawl.CHANNELS), key
        for ch, curve in per.items():
            assert len(curve) == len(GRID) and all(0.0 <= v <= 1.0 for v in curve), (key, ch)
            # Both ends are MEASURED, not extrapolated: the bottom clamps at a real 1.0 and the
            # top reaches the clean end. Exactly 0.0 held while the surface was rungs 4/5/6
            # only; rung 8 on `good` measures 0.0025 at the top of the grid (+4 dB) -- one frame
            # in 400 -- which still demonstrates the curve was carried to its clean end, so the
            # top is bounded rather than pinned. A curve that is genuinely unmeasured up there
            # would sit far above this.
            assert curve[0] == 1.0 and curve[1] == 1.0, (key, ch)
            # Rung 6's P9 geometry (2026-10-02) is the one curve with a measured FLOOR rather than
            # a clean end: on `flutter` its 7.09 Hz tones sit inside the 10 Hz Doppler spread and
            # it reads 0.0-1.7% FER flat from -14 to +4 dB (400 frames per point). That is the
            # channel, measured to the top of the grid, so it is bounded at its own floor.
            # Rung 5's comb geometry (2026-10-11 re-point, 8.33 Hz tones) does the same: 1.7-5.0%
            # flat from -12 to +4 dB on `flutter`, measured to the top of the grid.
            top = {("robust-crawl-hold", "flutter"): 0.02,
                   ("robust-crawl-deep", "flutter"): 0.04}.get((key, ch), 0.01)
            assert curve[-1] <= top, (key, ch, curve[-1])
    # Burst-priced: the coherent rungs. Key-down priced: the crawl rungs and the FSK floor rungs,
    # each at the airtime its link emits.
    assert all(p.frame_airtime_s is None for p in DEFAULT_LADDER if p.mode == "turbo")
    for i, p in enumerate(DEFAULT_LADDER):
        if p.mode == "floor":
            assert p.fer_key is None
            assert p.frame_airtime_s == pytest.approx(RungLink(i).frame_airtime_s, abs=1e-3), p.name


def test_surface_lookup_reproduces_the_table_at_grid_points_and_interpolates_between():
    for r in CRAWL:
        p = _point(r)
        for ch in crawl.CHANNELS:
            curve = crawl.FER_SURFACE[p.fer_key][ch]
            for i, g in enumerate(GRID):
                assert expected_fer(p, g, ch) == pytest.approx(curve[i], abs=1e-12)
            for i in range(len(GRID) - 1):
                mid = 0.5 * (GRID[i] + GRID[i + 1])
                assert expected_fer(p, mid, ch) == pytest.approx(0.5 * (curve[i] + curve[i + 1]))
            assert expected_fer(p, GRID[0] - 5.0, ch) == 1.0
            # Above the grid the lookup clamps to the top MEASURED value: 0.0 for every curve
            # that reaches its clean end, and rung 6's residual floor on `good` (3/400, a deep
            # slow fade outlasting a 46 s frame) and `flutter` (see the shape test) where not.
            assert expected_fer(p, GRID[-1] + 20.0, ch) == curve[-1]


def test_the_crawl_pricing_reads_emitter_airtime_not_the_coherent_burst_structure():
    """Closed form: goodput = k (1 - FER) / ((2 T_frame + 2 turnaround) (1 + (L - 1) FER)), with
    L = `KEYDOWN_LOSS_COST`. The coherent burst model priced rung 4 at 2.97x rung 5 from payload
    bps; the emitted frames give 1.85x."""
    rc = RateController(criterion="goodput")
    for r in CRAWL:
        p = _point(r)
        cycle = 2 * p.frame_airtime_s + 2 * 0.5
        want = 96 * (1 - 0.25) / (cycle * (1 + (KEYDOWN_LOSS_COST - 1) * 0.25))
        assert CostModel().keydown_goodput_bps(p.frame_airtime_s, 0.25, 96) == pytest.approx(want)
    g16 = rc.goodput_bps(_point(4), 4.0, "static")      # FER 0 at both: the loss term drops out
    g17 = rc.goodput_bps(_point(5), 4.0, "static")
    # Rung 4's DATA is a 448-bit block in 29.676 s since v8 (a 96-bit frame in 8.556 s at L48 before).
    # Rung 5's is 17.724 s since its 2026-10-11 re-point onto the comb (27.084 s before).
    assert g16 / g17 == pytest.approx((448 / (2 * 29.676 + 1)) / (96 / (2 * 17.724 + 1)), rel=1e-3)


def test_a_lost_key_down_is_charged_its_measured_recovery_cost():
    """Owner gate 2026-09-18. A lost crawl key-down costs 48.0 s (se 2.6) of session time where one
    turn is 30.2 s (`sim`, OLS over 215 delivered sessions, `arq.airtime.KEYDOWN_LOSS_COST`). At
    FER 0 or 1 the pricing is identical to charging one turn, so a floor rung — priced by its
    error-free floor, never by a curve — cannot move."""
    c = CostModel()
    # The break-even below is the one the constant was measured against: rung 4's L192 frame,
    # which it keyed until owner gate 9 (2026-09-28). At its L48 frame (8.556 s) rung 4 is the
    # better buy against today's rung 5 up to FER ~0.39 (0.56 before its re-point) -- asserted below.
    t = 14.604
    for fer in (0.0, 1.0):
        assert c.keydown_goodput_bps(t, fer, 96) == pytest.approx(
            (1 - fer) * 96 / c.keydown_cycle_s(t))
    # Break-even against rung 5 moves with the constant: priced at one turn it sat at FER 0.453,
    # against a measured break-even near 0.30.
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        # Rung 5's frame as the constant was measured against it (27.084 s, its BFSK geometry
        # before the 2026-10-11 re-point onto the comb; 17.724 s since).
        if c.keydown_goodput_bps(t, mid, 96) > c.keydown_goodput_bps(27.084, 0.0, 96):
            lo = mid
        else:
            hi = mid
    assert 0.33 < lo < 0.36, lo
    assert KEYDOWN_LOSS_COST == 1.59
    lo, hi = 0.0, 1.0
    from arq.phy import RungLink
    t48 = RungLink(4, message_len=96).frame_airtime_s     # the 96-bit L48 frame (v8's DATA block is 448 bits)
    assert t48 == pytest.approx(8.556, abs=1e-3)
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if c.keydown_goodput_bps(t48, mid, 96) > c.keydown_goodput_bps(
                _point(5).frame_airtime_s, 0.0, 96):
            lo = mid
        else:
            hi = mid
    # 0.56 against rung 5's 27.084 s BFSK frame; 0.39 since its 2026-10-11 re-point (17.724 s,
    # twice the rate): rung 4 stays the better buy against rung 5 only up to FER ~0.39.
    assert 0.37 < lo < 0.41, lo


def test_the_coherent_burst_pricing_is_untouched():
    """The KEYDOWN loss cost is crawl-only: `CostModel.goodput_bps` must still be the plain
    (1 - FER) k / cycle, and the selector prices a coherent rung on it times the turn charge
    (1 - FER)**2 -- RE-PINNED deliberately by owner gate 5, 2026-09-28 (`turn_goodput_bps`,
    `docs/bench_results/ws_c_gates_2026-09-28.md`); it was the bare `goodput_bps`."""
    c = CostModel()
    for bps, fer, k in ((803.3, 0.2, 972), (2757.4, 0.05, 972), (4344.0, 0.4, 1539)):
        assert c.goodput_bps(bps, 16, fer, k) == pytest.approx(
            16 * (1 - fer) * k / c.cycle_s(bps, 16, k))
    rc = RateController(criterion="goodput")
    for p in DEFAULT_LADDER:
        if p.mode != "turbo":
            continue
        for snr in (4.0, 12.0, 26.0):
            fer = expected_fer(p, snr, "moderate")
            if fer is None:
                continue
            k = p.block_bits or rc.cost.k
            assert rc.goodput_bps(p, snr, "moderate") == pytest.approx(
                rc.cost.goodput_bps(p.info_bps, rc.burst_frames, fer, k) * (1 - fer) ** 2)


# --------------------------------------------------------------------------- selection
def _rung_for(snr: float, doppler=None, rungs=(4, 5, 6)) -> int:
    return AdaptiveLink(rungs=list(rungs))._rung_for(float(snr), doppler)


def test_minus_17_static_path_commands_rung_5():
    """The owner's case: a -17 dB@4k report on a crawl-only session (Doppler unknown, as it always
    is there) commands rung 5, which fails 0 of 400 frames static and FER 0.062 on moderate there, not 6.
    On d6e9a52 this commanded 6 (rung 5's floor -17 + margin 1 dB was not met)."""
    assert _rung_for(-17.0) == 5


def test_selection_is_the_goodput_argmax_on_the_curve_at_every_snr():
    """The rule, pointwise, over the whole crawl range in 0.1 dB steps and each Doppler class:
    the commanded rung is the argmax of the priced goodput among rungs not measured dead, and
    the most robust rung when every rung is measured dead."""
    for doppler, ch in ((None, "moderate"), (float("nan"), "moderate"), (0.1, "good"),
                        (0.4, "moderate"), (0.8, "poor"), (8.0, "flutter")):
        link = AdaptiveLink(rungs=[4, 5, 6])
        for snr in np.arange(GRID[0] - 1.0, GRID[-1] + 1.0, 0.1):
            live = [r for r in CRAWL if expected_fer(_point(r), snr, ch) < 1.0]
            want = max(live, key=lambda r: _goodput(r, snr, ch)) if live else 6
            assert link._rung_for(float(snr), doppler) == want, (doppler, round(snr, 2))


def _crossover(lo_rung: int, hi_rung: int, ch: str) -> float:
    """Lowest SNR (0.01 dB grid) from which `hi_rung` out-earns `lo_rung` on the curve."""
    for snr in np.arange(GRID[0], GRID[-1], 0.01):
        if _goodput(hi_rung, snr, ch) > _goodput(lo_rung, snr, ch):
            return float(snr)
    raise AssertionError("no crossover")


def test_at_the_5_6_crossover_rung_6_is_picked_below_and_5_above():
    x = _crossover(6, 5, "moderate")
    assert _rung_for(x - 0.05) == 6
    assert _rung_for(x + 0.05) == 5
    # And the crossover sits on rung 5's measured waterfall, not in a flat region.
    fer = expected_fer(_point(5), x, "moderate")
    assert 0.05 < fer < 0.95, fer


def test_an_snr_below_every_waterfall_falls_to_the_most_robust_rung():
    assert _rung_for(-40.0) == 6
    assert _rung_for(GRID[0]) == 6


def test_a_doppler_faster_than_the_survey_falls_back_to_the_floor_rule():
    """Above 10 Hz nothing was measured: the declared floor + margin decides, as before."""
    rc = RateController(ladder=tuple(_point(r) for r in CRAWL), criterion="goodput")
    for snr, want in ((-9.0, 4), (-15.0, 5), (-18.5, 6)):
        assert rc.select_stateless(snr, fast_fading=False, doppler_hz=20.0) is _point(want)


# --------------------------------------------------------------------------- outer loop
def test_outer_loop_moves_on_a_crawl_waterfall_and_rests_above_it():
    """Same semantics as the coherent rungs: identifiable (a step up lowers the predicted FER) ->
    a delivery nudges the offset up by step x FER; flat at FER 0 -> a delivery rests, a failure
    backs off by a whole step."""
    x = _crossover(6, 5, "moderate")
    rc = RateController(criterion="goodput", olla_leak=0.0)
    p = expected_fer(_point(5), x, "moderate")
    assert rc.observe(True, point=_point(5), snr=x, doppler=None) == pytest.approx(0.5 * p)
    flat = RateController(criterion="goodput", olla_leak=0.0)
    assert flat.observe(True, point=_point(5), snr=0.0, doppler=None) == 0.0
    assert flat.observe(False, point=_point(5), snr=0.0, doppler=None) == pytest.approx(-0.5)


# --------------------------------------------------------------------------- coherent unchanged
def _head_ladder(ladder):
    """The ladder as d6e9a52 defined the floor and crawl rungs: no curve, no emitter airtime. With
    those two fields cleared every code path resolves exactly as it did there (checked against
    d6e9a52's own picks over this grid, `~/fractor-bench-data/2026-09-17_crawl_surface/identity/`)."""
    return tuple(dataclasses.replace(p, fer_key=None, frame_airtime_s=None)
                 if p.mode in ("robust", "floor") else p for p in ladder)


@pytest.mark.parametrize("which", ["session", "full"])
def test_every_coherent_selection_is_unchanged(which):
    """Coherent picks are identical to d6e9a52's, and so is everything under the error-free
    criterion. Under goodput a pick may move only between non-coherent rungs, and only to a rung
    the new pricing scores at least as high. On the session ladder that is crawl -> crawl; on the
    full ladder (FSK floor rungs too, never in a live session) also floor <-> crawl, where a
    crawl curve now shows the crawl rung out-earning the floor rung's error-free assumption."""
    ladder = (tuple(DEFAULT_LADDER[i] for i in sorted(session_rungs())) if which == "session"
              else DEFAULT_LADDER)
    moved = 0
    for crit in ("error_free", "goodput"):
        for doppler in (None, 0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 2.0, 12.0, float("nan")):
            for fast in (False, True):
                new = RateController(ladder=ladder, criterion=crit)
                old = RateController(ladder=_head_ladder(ladder), criterion=crit)
                for snr in np.arange(-35.0, 35.01, 0.25):
                    a = old.select_stateless(float(snr), fast_fading=fast, doppler_hz=doppler)
                    b = new.select_stateless(float(snr), fast_fading=fast, doppler_hz=doppler)
                    ctx = (which, crit, doppler, fast, float(snr), a.name, b.name)
                    if a.mode == "turbo" or b.mode == "turbo" or crit == "error_free":
                        assert b.name == a.name, ctx
                    elif b.name != a.name:
                        moved += 1
                        assert {a.mode, b.mode} <= {"robust", "floor"}, ctx
                        if which == "session":
                            assert a.mode == b.mode == "robust", ctx
                        key = new._rank(float(snr), doppler)
                        a_new = next(p for p in ladder if p.name == a.name)
                        assert key(b) >= key(a_new), ctx
    assert moved > 0     # the behaviour change this test fences is really exercised


def test_the_unknown_doppler_class_prices_on_the_channel_the_floors_were_declared_on():
    """`moderate` is where the shipped floors were measured (prd_robust_mode.md §5.1), and it is also
    the minimax choice on the measured surface: priced on `moderate`, the pick earns at worst 0.934
    of the best rung's goodput when the path is really `good`, `poor` or `flutter` (0.973-1.000 on
    those) and 0.557 when it is static, against 0.836 / 0.552 for the worst-case envelope and
    0.548-0.628 for d6e9a52's floor + 1 dB rule on an accurate report (sim, -24...-7 dB@4k in
    0.25 dB steps, `~/fractor-bench-data/2026-09-17_crawl_surface/analysis/`). Crawl FER is not
    monotone in Doppler: slow `good` fading (a fade longer than a frame) is the hardest channel."""
    from arq.rate_control import _crawl_channel_for
    assert _crawl_channel_for(None) == "moderate"
    assert _crawl_channel_for(math.nan) == "moderate"
    assert [_crawl_channel_for(d) for d in (0.0, 0.25, 0.3, 0.5, 0.9, 1.0, 1.5, 10.0, 10.5)] == \
        ["good", "good", "moderate", "moderate", "poor", "poor", "flutter", "flutter", None]


# --------------------------------------------------------------------------- model vs implementation
# A surface point is only as good as its match to the code that decodes today. Fresh frames through
# the harness's own layout (`scripts/run_crawl_fer_surface.job`: 1 s noise, frame, 0.5 s noise, 8 Hz
# dial offset, the shipped acquirer), on block seeds the surface never used, must land within 3 sigma
# of the tabulated FER at waterfall points, where a drift in the decode path would show first.
# Rung 6's point moved -21.0 -> -22.0 dB on 2026-09-28: at its L384 preamble FER at -21.0 is
# 0.10, off the waterfall this check needs; -22.0 reads 0.46 (`per_rung_preamble_2026-09-28.md`).
# Moved again -22.0 -> -23.5 dB on 2026-10-02 for the P9 re-point: -22.0 now reads 0.0325 and the
# new waterfall's mid-point is -23.5 (0.29).
# Rung 5's moved -19.5 -> -21.5 dB on 2026-10-11 for its re-point onto the comb: -19.5 now reads
# 0.0025, and the new waterfall reads 0.455 at -21.5.
# Rung 4's two points are its v8 448-bit row (`turn-layer-r4-448`), measured on this harness since 2026-11-12: F2's row,
# a paired shift of the 96-bit row, read 0.32 at good -14 dB where a fresh simulation read 0.54 (`v8_flip_2026-11-11.md`).
# Flutter's point moved -15.0 -> -14.0 dB with the row: -15.0 now reads 0.95, off the waterfall.
SPOT_POINTS = [("static", 5, -21.5), ("moderate", 6, -23.5), ("good", 4, -14.0), ("flutter", 4, -14.0)]
SPOT_FRAMES = 120


@pytest.mark.slow
@pytest.mark.parametrize("channel,rung,snr", SPOT_POINTS)
def test_surface_fer_matches_a_fresh_simulation(channel, rung, snr):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import run_crawl_fer_surface as harness

    table = expected_fer(_point(rung), snr, channel)
    assert snr in GRID and 0.15 < table < 0.85, (table, "a spot point must sit on the waterfall")
    fails = sum(not harness.job((channel, rung, snr, 50_000 + b))[4] for b in range(SPOT_FRAMES))
    fresh = fails / SPOT_FRAMES
    sigma = math.sqrt(table * (1 - table) * (1 / SPOT_FRAMES + 1 / 400))
    assert abs(fresh - table) <= 3 * sigma, (channel, rung, snr, fresh, table, sigma)


def test_the_surface_harness_names_each_rung_by_its_ladder_fer_key():
    """`run_crawl_fer_surface.FER_KEY` is a literal (emission must not import the ladder), so hold
    it to the ladder: the v5 renumber left it on v4 keys and nothing failed (T-rq, 2026-10-23)."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import run_crawl_fer_surface as harness

    assert {r: DEFAULT_LADDER[r].fer_key for r in harness.FER_KEY} == harness.FER_KEY
    assert set(harness.FER_KEY) == set(harness.RUNG_BOTTOM_DB)
