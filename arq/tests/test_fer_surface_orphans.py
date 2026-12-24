"""Every measured curve in the coherent FER surface is either flown or a recorded decision.

Why this file exists. The **crawl** surface already has this guard — an exact set equality
at ``arq/tests/test_crawl_selection.py``
(``test_every_crawl_rung_has_a_curve_on_every_channel_and_nothing_else_does``:
``set(crawl.FER_SURFACE) == {point(r).fer_key for r in CRAWL}``) — and that is precisely why
``arq/fer_surface_crawl.py`` has no orphan keys. The **coherent** surface
(:mod:`arq.fer_surface`) had no such guard, and accumulated **12 orphan rows out of 20**, 24
measured curves that no rung on ``DEFAULT_LADDER`` can ever reach. They were found by the
2026-09-21 audit, not by the suite, because the nearest existing test
(``test_rate_control.py::test_goodput_criterion_picks_the_measured_argmax_at_every_swept_point``)
ranks only over ``DEFAULT_LADDER``: a surface row that beats every shipped rung is invisible
to it.

The two surfaces need different guards because they have different histories. An exact
equality is right for the crawl surface, which was measured once for three rungs. It is wrong
here, because this surface is also the **record** of measurements that decided against a
waveform, and deleting that record would let the same 64-QAM rung be proposed a fourth time.
So the orphans are enumerated with their verdicts instead, and the assertion is that the set
does not GROW: a thirteenth orphan turns this red, and retiring one is a deliberate edit to
:data:`ORPHANS` in the same commit that removes the row.

Every entry is a **measured loser**, not an unshipped opportunity — the distinction CLAUDE.md
asks for. Read ``docs/RESULTS.md`` §"64-QAM never wins on delivered goodput, at any SNR on
either profile" for the 64-QAM family, ``docs/devlog.md`` (2026-08-27) and
``docs/archive/project_tracker.md`` for the wide-equalizer adoption that superseded the
``lean-*`` rows, and ``docs/archive/STATUS_2026-10-06.md`` §"Wide high-rate rungs — built, measured, REVERTED"
for the ``r45``/``r56``/``r78`` family.
"""

from __future__ import annotations

from arq import fer_surface
from arq.rate_control import DEFAULT_LADDER

#: orphan key -> why it is not flown. One line each; the doc that adjudicated it is named.
#:
#: Three families, three different verdicts, and none of them "nobody got round to it":
#:
#: * ``lean-*`` — the SAME transmitted waveform as its ``wide-*`` twin, differing only in the
#:   receiver's equalizer geometry (4 taps / half-window 8 against the adopted 6/20;
#:   ``scripts/run_goodput_selection_campaign.py`` declares both). The wide receiver was
#:   adopted 2026-08-27 and the five good-channel rungs were repointed at the ``wide-*`` rows,
#:   so these are the retired receiver's measurements of a waveform still on the ladder.
#:   Keeping them costs nothing and deleting them would erase the before half of that A/B.
#: * ``lean-64qam-*`` — measured and condemned outright; see ``docs/RESULTS.md``. CLAUDE.md's
#:   master plan (2026-09-21) restates it as a standing instruction: "Do NOT ship 64-QAM."
#: * ``wide-16qam-r45|r56|r78`` — the interesting ones, and the reason this table says
#:   "measured loser" rather than "opportunity". They WIN on this surface (argmax at 7 of 24
#:   points) and LOSE through the deployed station chain: appended as rungs 7/8/9 under an
#:   owner-authorised build 2026-09-07, then reverted after 0/6 sessions delivered at +22 dB
#:   against 6/6 without them. ``arq/rate_control.py`` carries the revert note and its
#:   reopening condition ("do NOT re-add until the surface is re-measured THROUGH the station
#:   chain"). A surface argmax is not a delivered-goodput result.
#: * ``wide-16qam-r34-t10`` — never a candidate. It was measured as a CONTROL, to show that
#:   widening the equalizer *window* is receiver-only and free while widening its *taps* costs
#:   transmitted symbols (10 taps needs 19 pilots, a wire change). Its verdict lives only in a
#:   comment in ``scripts/run_goodput_selection_campaign.py`` — the one key of the twelve whose
#:   conclusion reached no document, which is why it is written down here.
ORPHANS: dict[str, str] = {
    "lean-16qam-r12": "retired 4/8 receiver; rung v4-2 flies the wide-* twin (adopted 2026-08-27)",
    "lean-16qam-r34": "retired 4/8 receiver; rung 0 flies the wide-* twin",
    "lean-16qam-r35": "retired 4/8 receiver; rung v4-1 flies the wide-* twin",
    "lean-8psk-r12": "retired 4/8 receiver; its wide-* twin flew rung 1, deleted 2026-12-10",
    "lean-qpsk-r12": "retired 4/8 receiver; rung v4-4 flies the wide-* twin",
    "lean-64qam-r12": "64-QAM never wins on delivered goodput, at any SNR (RESULTS.md)",
    "lean-64qam-r23": "64-QAM never wins on delivered goodput, at any SNR (RESULTS.md)",
    "lean-64qam-r34": "64-QAM never wins on delivered goodput, at any SNR (RESULTS.md)",
    "wide-16qam-r45": "surface argmax, REVERTED off the ladder on station-chain delivery",
    "wide-16qam-r56": "surface argmax, REVERTED off the ladder on station-chain delivery",
    "wide-16qam-r78": "surface argmax, REVERTED; also a shallow AWGN error floor at +26 dB",
    "wide-16qam-r34-t10": "a control, not a candidate: 10 taps needs 19 pilots, a wire change",
    # The rungs these flew were deleted with the v5 renumbering (2026-10-21, DECISIONS; retired from selection
    # 2026-10-09..12, each replaced by its 4x-codeword twin or rung 0).
    "safe-16qam-r12": "flown by v4 rung 5 (turbo-16qam-2757bps), deleted at v5; its twin rung 12 replaced it",
    "safe-qpsk-r12": "flown by v4 rung 7 (turbo-qpsk-1523bps), deleted at v5; its twin rung 13 replaced it",
    "wide-16qam-r12": "flown by v4 rung 2 (turbo-good-16qam-3703bps), deleted at v5; never picked",
    "wide-16qam-r35": "flown by v4 rung 1 (turbo-good-16qam-r35-4344bps), deleted at v5; never picked",
    "wide-qpsk-r12": "flown by v4 rung 4 (turbo-good-qpsk-1984bps), deleted at v5; its twin rung 11 replaced it",
    "wide-8psk-r12": "flown by rung 1 (turbo-good-8psk-2901bps), deleted 2026-12-10: 1.08x rung 12, a 0.5 dB band "
                     "(prd_retire_rung1_2026-12-10.md)",
}


def _flown_keys() -> set[str]:
    """The coherent surface's keys that a rung actually names.

    Intersected with :mod:`arq.fer_surface`'s own keys on purpose: ``DEFAULT_LADDER`` also
    carries three ``robust-crawl-*`` keys, which live in the sibling ``fer_surface_crawl``
    and are guarded by their own exact-equality test. Eight rungs (0-4 wide, 5-7 safe) price
    against this file; rung 3 and the floor rungs v4-9-v4-15 have ``fer_key is None`` by design.
    """
    named = {p.fer_key for p in DEFAULT_LADDER if p.fer_key is not None}
    return named & set(fer_surface.FER_SURFACE)


def test_every_coherent_surface_row_is_flown_or_a_recorded_decision():
    """No surface row is merely sitting there — the guard the crawl surface already had.

    A NEW orphan fails here. That is the point: a sweep that emits a row nobody flies must
    say, in :data:`ORPHANS`, what the measurement concluded — which is the step that was
    missing when twelve of them accumulated unnoticed.
    """
    unaccounted = set(fer_surface.FER_SURFACE) - _flown_keys() - set(ORPHANS)
    assert not unaccounted, (
        f"{sorted(unaccounted)}: measured into arq/fer_surface.py and flown by no rung on "
        f"DEFAULT_LADDER, and not recorded in ORPHANS. Add a row saying what the measurement "
        f"CONCLUDED (a measured loser, with the doc that adjudicated it), or point a rung at "
        f"it. A surface key with no verdict is how 64-QAM gets proposed a fourth time.")


def test_no_orphan_entry_outlives_the_row_it_explains():
    """The table cannot rot the other way — a verdict for a key that is gone, or now flown."""
    stale = set(ORPHANS) - set(fer_surface.FER_SURFACE)
    assert not stale, f"{sorted(stale)}: in ORPHANS but no longer in the surface — drop them"
    revived = set(ORPHANS) & _flown_keys()
    assert not revived, (
        f"{sorted(revived)}: a rung now flies this, and ORPHANS still calls it a measured "
        f"loser. Each of these was reverted or superseded on evidence; re-adding one needs "
        f"that evidence overturned, not this line deleted.")


def test_every_orphan_verdict_names_a_reason():
    for key, why in ORPHANS.items():
        assert len(why) > 20, f"{key}: a one-word verdict is not a verdict"


def test_the_orphans_are_the_majority_of_what_was_measured():
    """Pinned so the scale is not lost: 18 of 20 rows unflown (12 measured losers, 5 whose rungs were deleted at v5, rung
    1's deleted 2026-12-10).

    Not an error — it is what measuring a ladder honestly looks like, and the losers are the
    record that stops the same rung being re-proposed. It is here because the planned
    2000-baud regeneration (CLAUDE.md master plan, item 3) invalidates **every** row in this
    file, orphans included: every FER row was measured at 2400 baud. Whoever regenerates it
    should re-measure the three ``wide-16qam-r45|r56|r78`` rows in the same run — they are the
    only family with a documented reopening condition — and need not re-measure the rest.
    """
    assert len(ORPHANS) == 18
    assert len(fer_surface.FER_SURFACE) == 20
    assert len(_flown_keys()) == 2


#: The ONE coherent row outside :mod:`arq.fer_surface` that the shipped selector prices on.
#: A deliberate exception, not a loosened guard (owner gate 4, 2026-09-28, repricing option B;
#: ``docs/bench_results/ws_c_gates_2026-09-28.md``): rung 3, the anchor, has no genie-surface row
#: and is priced on its row measured THROUGH THE STATION CHAIN
#: (:data:`arq.fer_surface_chain.FER_SURFACE_CHAIN`, keyed by rung name). The rest of the chain
#: column is an instrument. Adding a rung here is the same kind of owner decision.
CHAIN_PRICED_RUNGS: dict[str, str] = {
    "turbo-bpsk-803bps": "rung 3 on its chain row: +2.05 dB@4k crossing vs 0.0 declared (gate 4)",
    "turbo-bpsk-nr14-344bps": "rung 10 (P-mid, 2026-10-08 owner mandate) is chain-priced from its "
                              "first day: no genie row exists, by design",
    "turbo-good-qpsk-lift4x-1747bps": "rung 11 (N4, owner gate 2026-10-10: rung v4-4 with a 4x codeword) "
                                      "is chain-priced from its first day, like rung 10",
    "turbo-16qam-lift4x-2678bps": "rung 12 (N4, owner gate 2026-10-11: rung v4-5 with a 4x codeword), "
                                  "chain-priced from its first day",
    "turbo-qpsk-lift4x-1377bps": "rung 13 (N4, owner gate 2026-10-12: rung v4-7 with a 4x codeword), "
                                 "chain-priced from its first day",
    "turbo-good-64qam-r23-lift4x-6750bps": "rung 15 (T-qam, owner gate 2026-10-18: land, calibrated "
                                           "only), chain-priced from its first day",
    # Programme B (ladder consistency, 2026-10-11, adopted on its falsifier): every coherent rung
    # on its chain row -- `DEFAULT_SELECTOR_SURFACE = "chain"`.
    **{name: "programme B (2026-10-11): the default prices every coherent rung on its chain row"
       for name in ("turbo-good-16qam-r34-5554bps", "turbo-8psk-2184bps")},
}


def test_the_shipped_selector_reads_exactly_the_recorded_chain_rows():
    """Which coherent rungs the DEFAULT selector prices off the chain column, not this surface.

    The guards above cover :mod:`arq.fer_surface`; a chain row that prices a shipped rung lives
    in a different module and would be invisible to them. So it is enumerated here: a second
    chain-priced rung (a flip to ``selector_surface="chain"``, say) turns this red.
    """
    from arq import fer_surface_chain as fsc
    from arq.rate_control import DEFAULT_SELECTOR_SURFACE, _chain_row

    priced = {p.name for p in DEFAULT_LADDER if p.mode == "turbo"
              and any(_chain_row(p, ch, DEFAULT_SELECTOR_SURFACE) is not None
                      for ch in ("good", "moderate"))}
    assert priced == set(CHAIN_PRICED_RUNGS), (
        f"{sorted(priced ^ set(CHAIN_PRICED_RUNGS))}: the shipped selector's chain-priced rungs "
        f"changed. Record the decision in CHAIN_PRICED_RUNGS, with the gate that took it.")
    for name in CHAIN_PRICED_RUNGS:
        assert name in fsc.FER_SURFACE_CHAIN, f"{name}: its chain row is gone"
        p = next(q for q in DEFAULT_LADDER if q.name == name)
        if "programme B" not in CHAIN_PRICED_RUNGS[name]:
            assert p.fer_key is None, f"{name}: carries a fer_key now -- price it one way, not both"
