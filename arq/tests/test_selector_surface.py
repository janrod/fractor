"""`RateController.selector_surface` -- which measured rows the selector prices the coherent rungs on.

Built default-off as the WS-C repricing instrument
(`docs/bench_results/repricing_package_2026-09-28.md`); since OWNER GATE 4 of 2026-09-28 the
default is ``"shipped+rung8"`` (repricing option B: rung 3 on its station-chain row, the rest of
the coherent family on the genie surface; `docs/bench_results/ws_c_gates_2026-09-28.md`). The
``"shipped"`` value must still be the controller exactly as it was before the gate; the
alternatives must read exactly the emitted chain rows and nothing else; and the option must be
inert where the selector never reads a coherent row (unknown Doppler) -- the property the
package's P0 control rests on.
"""
from __future__ import annotations

import pytest

from arq import fer_surface_chain as fsc
from arq.fer_surface import FER_SURFACE, SNR_GRID_DB
from arq.rate_control import (DEFAULT_LADDER, DEFAULT_SELECTOR_SURFACE, SELECTOR_SURFACES,
                              RateController, expected_fer)

COHERENT = [i for i, p in enumerate(DEFAULT_LADDER) if p.mode == "turbo"]
ANCHOR = 3


def _ctl(surface: str = DEFAULT_SELECTOR_SURFACE) -> RateController:
    return RateController(criterion="goodput", selector_surface=surface)


def test_default_prices_rung_8_on_its_chain_row():
    """Re-pinned deliberately twice: owner gate 4 (2026-09-28) moved `"shipped"` to
    `"shipped+rung8"`; programme B (2026-10-11, adopted on its falsifier) moved it to `"chain"`."""
    assert DEFAULT_SELECTOR_SURFACE == "chain"
    assert RateController().selector_surface == DEFAULT_SELECTOR_SURFACE
    from arq.protosim import Scenario
    assert Scenario.static("x", 4.0).selector_surface == DEFAULT_SELECTOR_SURFACE
    anchor = DEFAULT_LADDER[ANCHOR]
    assert anchor.fer_key is None, "priced through the default surface, not a fer_key"
    row = fsc.FER_SURFACE_CHAIN[anchor.name]["moderate"]
    for s, v in zip(fsc.SNR_GRID_DB, row):
        assert expected_fer(anchor, s, "moderate") == pytest.approx(v, abs=1e-12)


def test_invalid_surface_is_refused():
    with pytest.raises(ValueError):
        RateController(selector_surface="genie")
    with pytest.raises(ValueError):
        expected_fer(DEFAULT_LADDER[ANCHOR], 0.0, "moderate", "genie")


@pytest.mark.parametrize("channel", ["good", "moderate"])
def test_shipped_reads_the_shipped_rows_exactly(channel):
    """At every shipped grid point the default returns the shipped row's own number."""
    for i in COHERENT:
        p = DEFAULT_LADDER[i]
        if p.fer_key is None:
            # the anchor is unpriced under "shipped" (the pre-gate-4 pricing)
            assert expected_fer(p, 10.0, channel, "shipped") is None
            continue
        row = FER_SURFACE[p.fer_key][channel]
        for s, v in zip(SNR_GRID_DB, row):
            assert expected_fer(p, s, channel, "shipped") == pytest.approx(v, abs=1e-12)
            # "shipped+rung8" (the default until programme B) moves only the chain-only rungs,
            # so every rung with a genie row reads the same row under it
            assert expected_fer(p, s, channel, "shipped") == expected_fer(p, s, channel,
                                                                          "shipped+rung8")


@pytest.mark.parametrize("channel", ["good", "moderate"])
def test_chain_reads_the_chain_rows_exactly(channel):
    for i in COHERENT:
        p = DEFAULT_LADDER[i]
        row = fsc.FER_SURFACE_CHAIN[p.name][channel]
        for s, v in zip(fsc.SNR_GRID_DB, row):
            assert expected_fer(p, s, channel, "chain") == pytest.approx(v, abs=1e-12)


def test_shipped_plus_rung8_moves_only_the_chain_priced_rungs():
    """It re-prices exactly the coherent rungs with no genie row (`fer_key is None`): the anchor,
    and since 2026-10-08 rung 10 (BACKLOG P-mid), chain-priced from its first day. Every other
    coherent rung reads the shipped genie surface unchanged."""
    for i in COHERENT:
        p = DEFAULT_LADDER[i]
        for s in (-2.0, 0.0, 8.0, 20.0):
            got = expected_fer(p, s, "moderate", "shipped+rung8")
            if p.fer_key is None:
                want = fsc.FER_SURFACE_CHAIN[p.name]["moderate"][fsc.SNR_GRID_DB.index(s)]
                assert got == pytest.approx(want, abs=1e-12)
            else:
                assert got == expected_fer(p, s, "moderate", "shipped")


def test_crawl_rungs_are_priced_identically_under_every_surface():
    for i, p in enumerate(DEFAULT_LADDER):
        if p.mode != "robust" or p.fer_key is None:
            continue
        for s in (-20.0, -11.0, -2.0, 4.0):
            ref = expected_fer(p, s, "moderate", "shipped")
            for surf in SELECTOR_SURFACES:
                assert expected_fer(p, s, "moderate", surf) == ref


def test_inert_when_doppler_unknown():
    """The selector reads no coherent row with Doppler None: all three are one controller."""
    ctls = {s: _ctl(s) for s in SELECTOR_SURFACES}
    for snr in range(-26, 27):
        picks = {s: c.select_stateless(float(snr), fast_fading=False, doppler_hz=None).name
                 for s, c in ctls.items()}
        assert len(set(picks.values())) == 1, (snr, picks)


def test_chain_row_is_measured_from_its_own_grid_bottom():
    """A chain-priced rung skips the floor test from -2 dB (its row's bottom), a shipped one
    only from +4 -- below its grid the shipped row is a clamp, not a measurement (T6)."""
    anchor = DEFAULT_LADDER[ANCHOR]
    assert _ctl("chain")._priced_on_curve(anchor, 0.5, -2.0)
    assert not _ctl("chain")._priced_on_curve(anchor, 0.5, -2.5)
    assert _ctl("shipped+rung8")._priced_on_curve(anchor, 0.5, -2.0)
    assert not _ctl("shipped")._priced_on_curve(anchor, 0.5, 10.0)     # no row at all
    rung4 = DEFAULT_LADDER[11]
    assert not _ctl("shipped")._priced_on_curve(rung4, 0.5, 2.0)
    assert _ctl("chain")._priced_on_curve(rung4, 0.5, 2.0)


def test_protosim_threads_the_surface_to_both_controllers():
    from dataclasses import replace

    from arq import protosim as ps
    with pytest.raises(ValueError):
        ps.Scenario.static("x", 4.0, selector_surface="genie")
    sc = replace(ps.Scenario.static("s4", 4.0, payload_bytes=200), doppler=0.5)
    for surf in SELECTOR_SURFACES:
        rec = ps.run_one(replace(sc, selector_surface=surf), 1)
        got = rec["pricing"].get("selector_surface")
        assert ((got is None) if surf == DEFAULT_SELECTOR_SURFACE
                else (set(got.values()) == {surf}))


def test_the_turn_charge_is_applied_to_burst_priced_rungs_only():
    """Owner gate 5 (2026-09-28): a burst-priced (coherent) rung is charged its end-of-turn frame
    and its ACK, x (1 - FER)**2 on top of selective repeat; a crawl rung is not (its one frame IS
    the end-of-turn frame, already charged, and its ACK rides another route)."""
    ctl = _ctl()
    cost = ctl.cost
    for i, p in enumerate(DEFAULT_LADDER):
        for s in (-11.0, 0.0, 2.0, 12.0):
            fer = ctl._fer(p, s, "moderate")
            if fer is None:
                continue
            k = p.block_bits or cost.k
            got = ctl.goodput_bps(p, s, "moderate")
            train = ctl._train(p)
            if p.frame_airtime_s is None:
                sr = cost.goodput_bps(p.info_bps, ctl.burst_frames, fer, k)
                assert got == pytest.approx(sr * (1.0 - fer) ** 2, rel=1e-12), (i, s)
            elif train is not None:
                # A robust rung that keys a train is priced on its full turn (step 3, rc-alpha 2026-11-28).
                assert got == pytest.approx(cost.train_goodput_bps(train[1], train[0], fer, k,
                                                                   ack_airtime_s=p.frame_airtime_s), rel=1e-12), (i, s)
            else:
                assert got == pytest.approx(
                    cost.keydown_goodput_bps(p.frame_airtime_s, fer, k), rel=1e-12), (i, s)


def test_turn_charge_limits():
    from arq.airtime import CostModel
    c = CostModel()
    for fer in (0.0, 1.0):                                  # floor-priced rungs unaffected
        assert c.turn_goodput_bps(669.4, 8, fer, 972) == c.goodput_bps(669.4, 8, fer, 972)
    assert c.turn_goodput_bps(669.4, 8, 0.3, 972) == pytest.approx(
        c.goodput_bps(669.4, 8, 0.3, 972) * 0.49)


def test_the_rung0_over_reach_is_gone_at_plus12_moderate():
    """The M5 mechanism, pinned: at +12 dB, 0.5 Hz the selector took rung 0 at FER ~0.38 over
    rung v4-2 at ~0.11 on a 4.6% modelled gain (`known_doppler_fade_2026-09-28.md`). With the turn
    charged it no longer does."""
    ctl = _ctl()
    pick = ctl.select_stateless(12.0, fast_fading=False, doppler_hz=0.5)
    assert pick.name != DEFAULT_LADDER[0].name
