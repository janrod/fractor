"""Tests for the active leg's transmission plan (PRD §3, §6, §9).

The plan is the artifact the owner's go/no-go acts on, so what matters is that
its costs are real (taken from `RungLink`, not from a table someone typed) and
that it refuses a session which would be cut off, overrun, or hog the band.

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest scripts/tests/test_active_sounding_plan.py -o addopts=
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest

from arq.phy import RungLink
from scripts.active_sounding_plan import (
    DEFAULT_DRIVE_STEPS,
    FRAME_GAP_S,
    build_plan,
    check_plan,
)

COHERENT = [0, 2, 3, 10, 11, 12, 13]  # rung 1 deleted 2026-12-10 (prd_retire_rung1); rung v4-7 retired for rung 13 2026-10-12; rung v4-2 retired 2026-10-11; rung 10 (P-mid, 2026-10-08) soundable; rung v4-1 retired 2026-10-09 (P-r1);
                                           # rungs v4-4 / v4-5 retired 2026-10-10/11 for their 4x twins 11 / 12 (N4)


def test_airtime_comes_from_the_ladder_not_from_a_typed_table():
    """The plan's cost per frame must be the PHY's own number.

    CLAUDE.md's standing failure: a model and an implementation describing the
    same system with no test between them. `CostModel.burst_s` and the station
    disagreed about preambles for months, making every published goodput figure
    optimistic.
    """
    plan = build_plan([0, 11, 3], repeats=1)
    for t in plan.transmissions:
        assert t.frame_airtime_s == pytest.approx(RungLink(t.rung).frame_airtime_s)


def test_keyed_time_counts_the_gaps_between_frames():
    plan = build_plan([0], repeats=4, drive_steps=(1.0,))
    t = plan.transmissions[0]
    assert t.keyed_s == pytest.approx(4 * t.frame_airtime_s + 3 * FRAME_GAP_S)


def test_every_rung_is_sent_at_every_drive_step():
    """The power ladder is what separates a path's usable level from clipping,
    so a rung missing at a step is a hole in the surface (PRD §6)."""
    plan = build_plan([0, 2, 3], repeats=2, drive_steps=(1.0, 0.35, 0.1))
    pairs = {(t.rung, t.drive) for t in plan.transmissions}
    assert pairs == {(r, d) for r in (0, 2, 3) for d in (1.0, 0.35, 0.1)}


def test_loud_steps_go_first_and_rungs_ascend_within_a_step():
    """Order is deliberate: the loud steps run while the operator is certainly
    watching, and a truncated session still holds the robust rungs."""
    plan = build_plan([0, 11, 3], repeats=1, drive_steps=(0.1, 1.0, 0.35))
    drives = [t.drive for t in plan.transmissions]
    assert drives == sorted(drives, reverse=True)
    first_step = [t.rung for t in plan.transmissions if t.drive == 1.0]
    assert first_step == sorted(first_step)


# --- the checks that make a plan refusable -----------------------------------

def test_a_plan_that_the_watchdog_would_cut_is_rejected():
    """Keying past the PTT watchdog's bound means the watchdog ends the
    transmission mid-frame — correct behaviour of the watchdog, broken session."""
    plan = build_plan([6], repeats=3, drive_steps=(1.0,))     # the 45.8 s crawl rung
    problems = check_plan(plan, watchdog_max_key_s=90.0, session_budget_s=3600)
    assert any("watchdog" in p for p in problems)


def test_the_realistic_coherent_session_passes_every_check():
    """Rungs 0-3 and 10, 4 frames each, three drive steps: the session actually proposed.

    Costed at 108 frames, 1.9 min keyed, 4.3 min wall, longest key-down 7.8 s —
    small enough that the operator-present constraint costs nothing (PRD §6).
    Re-costed 2026-09-21 for the 2400 -> 2000 Bd narrowing: keyed time 103 -> 115 s and the
    longest key-down 6.8 -> 7.8 s, both exactly the 1.2x the airtime grew by. The FRAME COUNT
    is unchanged, which is the check that matters here — the planner did not respond to a
    slower link by proposing a different session.

    Re-costed 2026-10-08 for rung 10 (P-mid, 2.95 s frames): 120 frames, 155 s keyed, 5.6 min
    wall, and the longest key-down is rung 10's four repeats at 13.3 s -- inside the 15 s
    key-down budget a session keys, so the plan stays one an operator can sit through.

    Re-costed 2026-10-09 for rung v4-1's retirement from selection (P-r1): 108 frames, 146 s keyed,
    5.2 min wall, the longest key-down unchanged at 13.3 s.

    Re-costed 2026-10-10 for rung v4-4 -> rung 11 (N4, the 4x codeword, 2.48 s frames): still 108
    frames, 165 s keyed; rung 11's four repeats key ~10.5 s, so rung 10's 13.3 s stays longest.
    Re-costed 2026-10-11 for rung v4-5 -> rung 12 (the same, 1.45 s frames): 108 frames, 178 s keyed.
    Re-costed 2026-10-11 for rung v4-2's retirement (never picked): 96 frames, 168 s keyed.
    Re-costed 2026-10-12 for rung v4-7 -> rung 13 (2.95 s frames against 1.3 s): 96 frames, 193 s
    keyed; the longest key-down is still rung 10's 13.3 s.
    Re-costed 2026-12-10 for rung 1's deletion (prd_retire_rung1): 84 frames, 182 s keyed, the longest key-down 13.3 s.
    """
    plan = build_plan(COHERENT, repeats=4, drive_steps=DEFAULT_DRIVE_STEPS)
    assert plan.frames() == 84                            # 96 with rung 1, 108 with rung v4-2, 120 with rung v4-1
    assert plan.keyed_s == pytest.approx(182, abs=8)      # 193 with rung 1, 168 with rung v4-7, 178 with rung v4-2
    assert plan.longest_key_down_s < 15
    assert check_plan(plan, watchdog_max_key_s=90.0, session_budget_s=20 * 60) == []


def test_build_plan_never_exceeds_the_duty_cap():
    """The planner satisfies the duty rule by construction, not by being refused.

    `gap_after` owes at least the preceding key-down, and every gap is counted
    including the one after the last block, so no plan `build_plan` produces can
    exceed 50%. Before that, the gap was a flat 5 s whatever the key length and
    every deep-rung plan came out at 66-84% duty and was rejected outright -- a
    27 s crawl frame is not a 1.7 s coherent frame.
    """
    for rungs in ([3], [3, 4], [3, 4, 5, 6], COHERENT):
        plan = build_plan(rungs, repeats=2, drive_steps=(1.0,))
        assert plan.duty_cycle <= 0.5 + 1e-9, (
            f"rungs {rungs} plan at {plan.duty_cycle:.0%} duty")
        assert not [p for p in check_plan(plan, watchdog_max_key_s=1e6,
                                          session_budget_s=1e6) if "duty" in p]


def test_the_duty_cap_still_rejects_a_plan_that_violates_it():
    """The guard must stay live even though `build_plan` can no longer trip it.

    A planner that satisfies a rule by construction is the fix; deleting the
    check that enforces it is not. This hands `check_plan` a plan whose gaps are
    too short -- the shape a hand-built or future planner could produce.
    """
    from types import SimpleNamespace

    hot = SimpleNamespace(longest_key_down_s=10.0, wall_s=100.0,
                          keyed_s=90.0, duty_cycle=0.9, transmissions=())
    problems = check_plan(hot, watchdog_max_key_s=1e6, session_budget_s=1e6)
    assert any("duty" in p for p in problems), problems


def test_a_session_over_budget_is_rejected():
    plan = build_plan(COHERENT, repeats=4, drive_steps=DEFAULT_DRIVE_STEPS)
    assert any("budget" in p for p in check_plan(plan, 90.0, session_budget_s=60))


def test_malformed_plans_raise_rather_than_producing_a_silly_schedule():
    with pytest.raises(ValueError):
        build_plan([])
    with pytest.raises(ValueError):
        build_plan([0], repeats=0)
    with pytest.raises(ValueError):
        build_plan([0], drive_steps=(1.5,))
    with pytest.raises(ValueError):
        build_plan([0], drive_steps=())


def test_the_module_transmits_nothing():
    """A gated artifact (PRD §9.5) must not be able to key a radio by accident."""
    import scripts.active_sounding_plan as mod
    src = open(mod.__file__).read()
    for forbidden in ("ptt(", "HamlibRig", "subprocess", "sounddevice"):
        assert forbidden not in src, f"plan module reaches for {forbidden}"


# --- the default rung set, after it shipped a plan its own checker rejects ---


def test_the_default_sounding_ladder_produces_a_plan_that_passes_its_own_checks():
    """The regression: the default plan was rejected by `check_plan` for months.

    `selectable_rungs` admits the crawl rungs (4-6) under its 64 s robust cap,
    which exists so a marginal *link* can fall back to them. Sounding is not that
    case: their frames are 14.6, 27.1 and 45.8 s, so three repeats is a
    44.8-138.4 s key-down, and the default session came out at 14.5 min keyed and
    83% duty — past the watchdog bound and past the duty cap both.

    A default that this module's own checker refuses is a defect, not a warning.
    """
    from scripts.active_sounding_plan import default_sounding_rungs

    plan = build_plan(default_sounding_rungs(), repeats=3)
    assert check_plan(plan, watchdog_max_key_s=90.0, session_budget_s=20 * 60) == []
    assert plan.duty_cycle <= 0.5
    assert plan.longest_key_down_s < 90.0


def test_the_default_sounding_ladder_excludes_the_crawl_rungs_and_keeps_the_coherent_set():
    from scripts.active_sounding_plan import (
        SOUNDING_MAX_FRAME_S,
        default_sounding_rungs,
    )

    rungs = default_sounding_rungs()
    assert rungs == COHERENT
    for r in rungs:
        assert RungLink(r).frame_airtime_s <= SOUNDING_MAX_FRAME_S
    for crawl in (4, 5, 6):
        assert crawl not in rungs
