"""C1/S2's descent is bounded at rung 7's floor by a BLOCK BOUNDARY, and that bound is pinned.

Superseded in part 2026-09-26: A7 (a) made -13 dB deliver WITHOUT crossing; see the re-pinned
tests at the end of this file.

Measured 2026-09-26
(`docs/bench_results/c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md`): the walk itself
reaches rungs 4, 5 and 6 -- `tx_rung` is observed at each in turn and the give-up credit pays
out at every step -- and the KEYED rung never leaves the mid-ladder family.

**What these tests pin is SHIPPED behaviour, not the root cause.** The root cause is one layer
away: ACK is in `_ANCHOR_TYPES`, so the peer answers on rung 3 where FER is 1.000 at these
depths, and the re-cut below is starved of the acks it needs. Lift that pin and the boundary
resolves itself through the ordinary path -- so if these tests ever fail because rungs 4/5/6
appear, the likely reason is that the anchor pin moved, and THAT gate is where the decision
lives. The composition that produces today's behaviour:

* the robust family spans two block sizes, 19/20/21 at 972 bits and 16/17/18 at 96;
* `TurnSession._apply_pending_rechunk` will not re-cut while data is in flight without a current
  ack, and a fade makes one impossible -- its designed escape wants "a frontier proven stable
  across a data-quiet probe window" and the peer is never heard;
* `AdaptiveLink.transmit_rung` then retargets the k=972 burst back into its own family.

So a sender that has delivered nothing since the fade began is locked into the block family it
had in flight. These tests exist so that bound cannot move silently in EITHER direction: if a
future change crosses the boundary, the last test fails and says so rather than quietly
improving, because crossing it is the thing whose naive form was measured to CORRUPT the byte
stream (1 integrity violation on an arm that was previously clean, 2 more at -13 dB).
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from arq import protosim as ps
from arq.link import DEFAULT_LADDER
from arq.phy import session_rungs

DOC = "docs/bench_results/c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md"


def _robust_ladder() -> list[int]:
    """The order S2's walk steps through: `AdaptiveLink._fade_walk` on the session ladder."""
    from arq.link import AdaptiveLink
    return AdaptiveLink(rungs=session_rungs(), robust_control=True)._fade_walk()


def test_the_robust_family_spans_two_block_sizes_and_the_walk_crosses_between_them():
    """The geometry the bound rests on. If this ever becomes one block size, the bound is gone
    and the scenario assertions below should be revisited rather than trusted."""
    walk = _robust_ladder()
    blocks = [DEFAULT_LADDER[r].block_bits for r in walk]
    assert set(blocks) == {96, 972}, f"the robust family's block sizes are now {sorted(set(blocks))}"
    # Shallowest-first, the 972 family comes before the 96 family -- so the walk reaches the
    # boundary partway down, which is exactly why it can descend at all and then stop.
    first_96 = blocks.index(96)
    assert set(blocks[:first_96]) == {972} and set(blocks[first_96:]) == {96}, (
        f"the walk order {walk} no longer groups by block size; it crosses the boundary "
        f"more than once and the single-crossing reasoning in {DOC} does not hold")
    # Rung 14 (k = 972, -14.4) joined the 972 side on 2026-10-14; rung 4 (k = 96, -11.9) is
    # shallower than it, so it leaves the walk and the crossing stays single. It stays in every
    # listen set.
    assert walk[:first_96] == [8, 9, 7, 14] and walk[first_96:] == [5, 6]
    from arq.link import AdaptiveLink
    assert 4 in AdaptiveLink(rungs=session_rungs(), robust_control=True)._robust_ladder()


@pytest.mark.parametrize("depth", [-13.0, -18.0])
def test_the_deep_crawl_rungs_carry_these_depths_where_the_mid_ladder_does_not(depth):
    """The rungs on the far side of the boundary are the ones that would end the fade.

    Without this the bound is merely a curiosity; with it, it is a cost.
    """
    fer = ps.FerModel("moderate", 0.5)
    assert fer.fer(7, depth) > 0.5, "rung 7 now carries this depth; the cost of the bound moved"
    assert fer.fer(6, depth) < 0.10, "rung 6 no longer carries this depth"


def test_at_minus_13_short_control_delivers_during_the_fade_without_crossing():
    """RE-PINNED 2026-11-12: the scenario now advertises robust control, as the deployable does, and the mechanism
    moved. A few of the responder's rung-7 replies land, the initiator's report puts its path below -5 dB, H-ctl
    routes its acknowledgements onto rungs 5/6, and honest reports put both ends on rung 14 (k = 972, so still no
    crossing). Seeds 0-7 move 108-756 B in the fade; the opt-out station (``robust_control=False``) moved under 100 B
    on 3 of 8 and was this test's strict xfail from the v8 flip until then (`prd_deep_fade_control_2026-11-12.md` §3).

    RE-PINNED 2026-09-26: the arm this file held at 0/16 now delivers -- and not by crossing.

    A7 (a), owner gate 2026-09-26 (`docs/reference/prd_short_payload_frame.md` step 4): lean
    control during a fade rides a 4.16 s short frame on rung 7's geometry, heard where the
    anchor was not. At -13 dB rung 7's FER is 0.69, so data still gets through within the k=972
    family, and what was missing was the acknowledgements. With them the session completes
    DURING the fade (16 seeds, `sim`: 0/16 -> 14/16, all 14 before the lift), with zero
    invariant violations. The block boundary is not crossed here and does not need to be; below
    about -14 dB, where only 16/17/18 are heard, see the next test.
    """
    sc = next(s for s in ps.deep_fade_scenarios() if s.name == "fade+6-to--13@10s")
    # RE-PINNED for owner gate 14 of 2026-09-28 (per-frame SNR timing is protosim's default).
    # The 14/16 above was measured under "keydown" timing, which credited a burst keyed just
    # before the drop with its pre-fade SNR for every frame. Under per-frame timing fewer seeds
    # finish inside the fade: 9 of 24 before the 612 s lift against 23 of 24 under "keydown"
    # (`sim`, the gate-13 sweep in `c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md`); seeds
    # 0-7 gave 3 during the fade (4, 6, 7) and 7 completions.
    #
    # RE-PINNED for T-fade (owner go 2026-10-13): the arm now carries FADE_PAYLOAD_BYTES (20 kB),
    # which cannot finish inside the fade, so "completed before the lift" no longer measures the
    # claim. The claim itself is unchanged and is now measured directly: wire bytes received while
    # the channel is held at -13 dB, from 30 s (after any burst keyed before the 10 s drop has
    # landed) to the 610 s lift. Seeds 0-7 receive 110-440 bytes in that window, and all 8 then
    # complete bit-exact (`sim`, measured when re-pinned).
    def rx_at(rec, t):
        return max([rx for tt, rx, _ in rec["progress"] if tt <= t] or [0])

    grew = 0
    for seed in range(8):
        rec = ps.run_one(sc, seed)
        for key, inv in rec["invariants"].items():
            assert inv["ok"], f"seed {seed} violated {key}: {inv['detail']}"
        if rec["delivery_complete"]:
            assert rec["bit_exact"]
        grew += rx_at(rec, 610.0) - rx_at(rec, 30.0) >= 100
    assert grew == 8, f"only {grew}/8 sessions moved data while the -13 dB fade was down"
    # The pre-gate-14 channel, kept selectable: delivery continues during the fade there too.
    rec = ps.run_one(replace(sc, snr_timing="keydown"), 0)
    assert rx_at(rec, 610.0) - rx_at(rec, 30.0) >= 100, "no data moved during the fade"


def test_minus_18_survives_the_fade_with_the_hold_and_since_v7_without_it():
    """Below about -14 dB no short frame is heard; that regime was part (b). The time-bounded hold
    (T = 900 s, owner gate 2026-09-27, `prd_time_bounded_hold.md`) is part (b)'s answer: it does
    not deliver DURING the -18 dB fade -- nothing tried does -- it keeps the session alive until
    the 612 s lift, and delivery lands after it (16/16 seeds, `sim`). Without the hold the window
    budget gave up inside the fade until frame v7; now it does not (below). Either way the run must end cleanly: never a
    corruption or a hang (the 644 s responder ceiling that caused hangs was fixed by pricing
    bursts, not frames)."""
    sc = next(s for s in ps.deep_fade_scenarios() if s.name == "fade+6-to--18@10s")
    # 6000 B, not the scenario's 3000: since rung 13 (2026-10-12) a 3 kB transfer at +6 dB flies
    # the 4x twin and is delivered at 11.9 s, before the fade bites, so it no longer straddles the
    # fade this test is about. 6 kB straddles it again (delivered after the 612 s lift).
    sc = replace(sc, payload_bytes=6000)
    rec = ps.run_one(sc, 0)                                   # shipped: the hold at 900 s
    assert rec["delivery_complete"] and rec["bit_exact"]
    assert rec["t_delivered_s"] > 612.0, "delivered DURING a -18 dB fade -- re-read part (b)"
    for key, inv in rec["invariants"].items():
        assert inv["ok"], f"violated {key}: {inv['detail']}"
    rec0 = ps.run_one(sc, 0, fade_hold_s=0.0)                 # the pre-gate window budget
    # Since frame v7 (2026-11-09) the hold-off arm completes too (799 s; d7ce8e1 does not): the
    # re-cut lands in flight, so the window budget no longer runs out at the old safe point. The
    # hold stays shipped; whether it still earns its place is an owner item (BACKLOG, H-hold7).
    assert rec0["delivery_complete"] and rec0["bit_exact"]
    for key, inv in rec0["invariants"].items():
        assert inv["ok"], f"violated {key}: {inv['detail']}"
