#!/usr/bin/env python3
"""The two 15.0 s airtime budgets must know about each other.

`arq.phy.MAX_FRAME_AIRTIME_S` and `arq.turn.TurnConfig.max_burst_s` are both 15.0 and both
bound how long the transmitter is keyed, and until 2026-09-22 neither named the other.
That is the exact shape of the drift `CLAUDE.md` "Measurement discipline" was written
after — *"the model and the implementation must assert against each other. They drifted
once … and nothing caught it because two codebases described the same system with no test
between them."* `test_cost_model_burst_structure_matches_what_the_phy_transmits` is that
lesson applied to burst structure; this file applies it to the airtime budgets.

They are **not** the same quantity, which is why a test rather than a shared constant:

* `MAX_FRAME_AIRTIME_S` gates **rung selection** — may a rung be chosen at all, given that
  ONE frame of it keys the transmitter for that long. It is mode-scoped
  (`MAX_ROBUST_FRAME_AIRTIME_S = 64.0` for the crawl family) so a rung's exclusion is tied
  to its own identity rather than to an accident of the number.
* `TurnConfig.max_burst_s` gates **burst sizing** — how many frames of an already-selected
  rung go into one key-down (`TurnSession._max_frames`).

They bind at opposite ends of the ladder: the 16-frame cap binds the fast rungs whose
frames are short, and the 15 s budget binds the anchor. The relationship that has to hold
is an ORDERING, not an equality, and the audit of 2026-09-22 found one rung already
outside it.

Neither value is derived. `arq/phy.py` justifies *having* a cap — the 0.19 bps rung keys
for 5184 s and rate control bootstraps at the most robust point, so an unbounded controller
would open every CONNECT there — but nothing in the repo derives **15.0**, in contrast to
`MAX_ROBUST_FRAME_AIRTIME_S = 64.0`, which is derived ("admits the ~63 s deep CONNECT with
a thin margin"). Deriving it is an owner gate
(`docs/reference/prd_tap_alignment_2026-09-22.md` is a separate gate; the airtime one is
recorded in the ladder audit). These tests pin the *relationships*, so that whichever value
moves, the other is forced to move with it or this file turns red.
"""

from __future__ import annotations

import pytest

from arq.phy import (
    MAX_FRAME_AIRTIME_S,
    MAX_ROBUST_FRAME_AIRTIME_S,
    RungLink,
    selectable_rungs,
)
from arq.rate_control import DEFAULT_LADDER
from arq.turn import MAX_KEYDOWN_AIRTIME_S, TurnConfig


def test_the_burst_budget_admits_at_least_one_frame_of_every_selectable_coherent_rung():
    """A burst budget below a selectable rung's frame airtime would price a burst at zero
    frames. `_max_frames` floors at one, so the budget is silently exceeded rather than
    violated — which is how rung 6 came to key 3.05x the nominal budget unnoticed."""
    budget = TurnConfig().max_burst_s
    for idx in selectable_rungs():
        if DEFAULT_LADDER[idx].mode != "turbo":
            continue          # the crawl family lives under its own, larger cap
        frame_s = RungLink(idx).frame_airtime_s
        assert frame_s <= budget, (
            f"rung {idx} ({DEFAULT_LADDER[idx].name}) keys {frame_s:.2f} s for ONE frame "
            f"against a {budget:.1f} s burst budget, so `_max_frames` floors at one and the "
            f"budget is exceeded rather than enforced"
        )


def test_the_burst_budget_and_the_selection_cap_are_the_same_number_deliberately():
    """Both are 15.0. If one moves without the other, that is a decision, not a typo —
    and it has to be made visible here rather than discovered on the air.

    Since 2026-09-22 each has a name of its own (`arq.turn.MAX_KEYDOWN_AIRTIME_S` and
    `arq.phy.MAX_FRAME_AIRTIME_S`) and the field defaults to the named constant, so a
    deliberate split is a one-line edit and an accidental one still turns this red.
    """
    assert TurnConfig().max_burst_s == MAX_KEYDOWN_AIRTIME_S, (
        "`TurnConfig.max_burst_s` no longer defaults to its own named constant"
    )
    assert MAX_KEYDOWN_AIRTIME_S == MAX_FRAME_AIRTIME_S, (
        "`TurnConfig.max_burst_s` and `arq.phy.MAX_FRAME_AIRTIME_S` have always been the "
        "same 15.0 s and bound the same physical thing from opposite ends (burst sizing vs "
        "rung selection). One has moved without the other. If that is intended, update this "
        "test and say in the commit which budget changed and why; if it is not, the two have "
        "drifted exactly the way CLAUDE.md's measurement discipline warns about."
    )


def test_the_robust_cap_is_the_one_that_is_actually_derived():
    """`MAX_ROBUST_FRAME_AIRTIME_S` admits the ~63 s deep-establishment CONNECT with a thin
    margin (`prd_robust_mode.md` §9-D). That derivation is the reason it is 64 and not a
    round number, and it is the model for the derivation `MAX_FRAME_AIRTIME_S` still lacks."""
    assert MAX_ROBUST_FRAME_AIRTIME_S == 64.0
    assert MAX_ROBUST_FRAME_AIRTIME_S > 63.0, "must still admit the deep CONNECT"
    assert MAX_ROBUST_FRAME_AIRTIME_S > MAX_FRAME_AIRTIME_S, (
        "the crawl family's cap is deliberately the looser of the two"
    )


@pytest.mark.parametrize("idx", sorted(selectable_rungs()))
def test_every_selectable_rung_fits_its_own_mode_scoped_cap(idx):
    """The invariant `selectable_rungs` exists to enforce, asserted against the emitter's
    own airtime rather than against the ladder's declared figure."""
    op = DEFAULT_LADDER[idx]
    cap = MAX_ROBUST_FRAME_AIRTIME_S if op.mode == "robust" else MAX_FRAME_AIRTIME_S
    frame_s = RungLink(idx).frame_airtime_s
    assert frame_s <= cap, (
        f"rung {idx} ({op.name}, mode={op.mode}) emits a {frame_s:.2f} s frame against its "
        f"{cap:.1f} s cap, yet `selectable_rungs()` offers it"
    )


def test_every_ladder_rung_is_selectable():
    """Nothing is kept out of selection by its airtime: the floor family (162-5184 s per frame) was deleted on
    2026-10-11, and since the v5 renumbering (2026-10-21) the ladder holds no retired entry either; its one reserved
    index (rung 1, deleted 2026-12-10) names no rung. Every rung on it is selectable, so the cap's undeclared value is
    deciding no rung's fate."""
    from arq.phy import RETIRED_FROM_SELECTION
    from arq.rate_control import live_rate_idx
    assert set(selectable_rungs()) == set(live_rate_idx())
    assert not RETIRED_FROM_SELECTION


def test_the_keying_bracket_is_duplicated_deliberately_and_cannot_drift():
    """`arq.airtime` carries its own copy of the lead/tail silences, and must equal `arq.phy`'s.

    `arq.phy` OWNS them (`RungLink.LEAD_SILENCE_S` / `TAIL_SILENCE_S`) and imports
    `arq.airtime`, so airtime cannot import it back. The duplication is the same shape as
    `arq.phy._resample` against `radio.hardware.SoundDeviceAudio._resample` — deliberate,
    and carrying the obligation that a test pins the two together.
    """
    from arq.airtime import LEAD_SILENCE_S, TAIL_SILENCE_S

    assert LEAD_SILENCE_S == RungLink.LEAD_SILENCE_S
    assert TAIL_SILENCE_S == RungLink.TAIL_SILENCE_S


def test_the_uncharged_bracket_is_derived_from_the_emitter_not_written_down():
    """`CostModel.UNCHARGED_KEYDOWN_S` must equal what a coherent rung actually emits.

    It was the literal 0.40833333333333333 until 2026-09-22 — 0.3 + 0.1 + a 0.00833 s RRC
    runout, which is `2*span*sps/fs` at **sps 20**, i.e. 2400 Bd. The narrowing to 2000 Bd
    made the real runout 0.01000 s and the real bracket 0.41000 s, and the constant went on
    describing a waveform the project had stopped transmitting.

    Its own comment claimed it "cannot drift from the waveform the way `burst_s` once did"
    because the pedestal tests assert the two agree. That guard was correct and it *did*
    fire — it had simply been red since the narrowing, with no full-suite run in between.
    This test states the invariant directly rather than by consequence, and it holds at any
    symbol rate.
    """
    from arq.airtime import CostModel

    for idx in sorted(selectable_rungs()):
        link = RungLink(idx)
        if link.is_robust:
            continue            # the floor/robust family's airtime is already emitter truth
        expected = link.LEAD_SILENCE_S + link.TAIL_SILENCE_S + link.shaping_tail_s
        assert CostModel.UNCHARGED_KEYDOWN_S == pytest.approx(expected, abs=1e-12), (
            f"rung {idx}: the model charges a {CostModel.UNCHARGED_KEYDOWN_S:.6f} s bracket "
            f"against an emitted {expected:.6f} s. The bracket is a fixed structure in "
            f"seconds and must be identical on every coherent rung."
        )
