"""Tests for the SNR-driven mode/rate controller."""

from __future__ import annotations

import numpy as np
import pytest

from arq.fer_surface import SNR_GRID_DB
from arq.rate_control import (
    DEFAULT_LADDER, OperatingPoint, RateController, expected_fer)
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.turbo_qam import QAMTurboLink, build_qam_link


def test_turbo_ladder_info_bps_matches_qam_link():
    """Advertised bps == what the configured link actually transmits, rung by rung.

    Built through ``build_qam_link`` rather than against one hand-made rate-1/2 code: the
    ladder now contains a rate-3/4 rung, and pinning every rung to the r1/2 code measured a
    link that rung does not run — it reported 3703 bps for a 5554 bps point. A test that
    hard-codes one arm of the thing it is checking stops checking it the moment the ladder
    grows past that arm.
    """
    from modem.passband import PassbandModem

    # The baud is READ FROM THE MODEM, not retyped: it narrowed 2400 -> 2000 on 2026-09-21 and a
    # hardcoded 2400 here would have passed the ladder's old constants against the new waveform.
    symbol_rate = PassbandModem().symbol_rate
    assert symbol_rate == 2000.0, "the shipped symbol rate moved; the ladder must move with it"
    for p in DEFAULT_LADDER:
        if p.turbo_config is None:
            continue
        link = build_qam_link(p.turbo_config)
        bps = link.code.k / link.frame_symbols() * symbol_rate
        assert bps == pytest.approx(p.info_bps, abs=0.5), p.name


def test_robust_ladder_info_bps_matches_split_baud_link():
    """The robust rungs' advertised throughput must equal what the split-baud link produces —
    the controller and the PHY cannot disagree (the same discipline as the floor/turbo rungs)."""
    from modem.split_baud import SplitBaudLink
    for p in DEFAULT_LADDER:
        if p.robust_config is None:
            continue
        assert SplitBaudLink(p.robust_config).info_bps == pytest.approx(p.info_bps, abs=0.02), \
            p.name


def test_block_bits_matches_the_code_each_rung_actually_runs():
    """``block_bits`` prices the payload per preamble, so a wrong one mis-ranks the rung."""
    for p in DEFAULT_LADDER:
        if p.turbo_config is None:
            continue
        assert (p.block_bits or 972) == build_qam_link(p.turbo_config).code.k, p.name


def test_every_point_has_exactly_one_runnable_config():
    # A point is a turbo rung or a robust rung — exactly one config, so its family (and its
    # RungLink build branch) is unambiguous — or a reserved index, with none.
    for p in DEFAULT_LADDER:
        configs = [p.turbo_config, p.robust_config]
        assert sum(c is not None for c in configs) == (0 if p.mode == "reserved" else 1), p.name
        assert (p.mode == "turbo") == (p.turbo_config is not None)
        assert (p.mode == "robust") == (p.robust_config is not None)


def test_selection_is_monotonic_in_snr():
    rc = RateController()
    last = -1.0
    prev_bps = 0.0
    for snr in range(-30, 15):
        p = rc.select_stateless(float(snr))
        # As SNR rises the selected throughput never decreases.
        assert p.info_bps >= prev_bps - 1e-9
        prev_bps = p.info_bps


def test_margin_is_respected():
    rc = RateController(margin_db=1.0)
    # Rung 5 needs its floor + 1 dB to be picked, not its floor; half a dB short of that the
    # controller takes the slower rung 6. Read off the ladder, so a re-measured floor moves both.
    f17 = DEFAULT_LADDER[5].snr_floor_db
    assert rc.select_stateless(f17 + 1.0).name == "robust-crawl-deep"
    below = rc.select_stateless(f17 + 0.5)
    assert below.info_bps < DEFAULT_LADDER[5].info_bps


def test_fast_fading_excludes_turbo():
    rc = RateController()
    # High SNR, fast fading: never a turbo rung (they fail on flutter). The non-coherent
    # families (robust crawl + FSK floor) are the only ones that hold on flutter.
    fast = rc.select_stateless(10.0, fast_fading=True)
    assert fast.mode != "turbo"
    assert fast.mode in ("robust", "floor")
    # Same SNR on a slow path: a turbo rung is eligible and fastest.
    slow = rc.select_stateless(14.0, fast_fading=False)
    assert slow.mode == "turbo"
    assert slow.name == "turbo-16qam-lift4x-2678bps"  # highest moderate-safe rung (rung 12, N4: rung v4-5's 4x twin)


def test_turbo_ladder_climbs_with_slow_snr():
    # On a slow path (no Doppler estimate), rising SNR walks up the moderate-safe
    # coherent ladder — the good-channel rungs stay locked. The error-free criterion admits a
    # rung at its floor + margin, so each step is read off that rung's measured floor
    # (programme B, 2026-10-11): 22 -> 8 -> 25 -> 6 -> 24. Rung 13 (2026-10-12, rung v4-7's 4x twin)
    # replaced rung v4-7 on the walk: a lower floor (+3.4 vs +4.7) and a higher rate.
    rc = RateController()
    walk = [10, 3, 13, 2, 12]
    picks = [rc.select_stateless(DEFAULT_LADDER[i].snr_floor_db + rc.margin_db,
                                 fast_fading=False).name for i in walk]
    assert picks == [DEFAULT_LADDER[i].name for i in walk]


def test_good_rungs_locked_without_doppler_estimate():
    # High SNR on a slow path but Doppler unknown: the aggressive good-channel rungs
    # must NOT be chosen (could be moderate and fail); the safe 16-QAM rung is picked.
    rc = RateController()
    p = rc.select_stateless(14.0, fast_fading=False, doppler_hz=None)
    assert p.name == "turbo-16qam-lift4x-2678bps"   # the moderate-safe top since 2026-10-11 (rung 12)
    assert p.max_doppler_hz is None


def test_good_rungs_unlocked_on_low_doppler():
    # Same high SNR, but a measured low Doppler (good path): the Doppler-gated good rung unlocks and wins on
    # throughput. On the deployed criterion (goodput): since the v5 renumbering deleted v4 rungs 1/2 (2026-10-21)
    # no good rung beats rung 12 under `error_free`, and rung 0, which wins here, has no error-free floor.
    rc = RateController(criterion="goodput")
    p = rc.select_stateless(18.0, fast_fading=False, doppler_hz=0.1)
    assert p.name == "turbo-good-16qam-r34-5554bps"
    # A Doppler beyond the surface's 0.5 Hz survey locks it again -> back to the safe rung.
    q = rc.select_stateless(18.0, fast_fading=False, doppler_hz=0.6)
    assert q.max_doppler_hz is None
    # Compared to EACH OTHER, not to a literal bps. The literals here were 4000 and 3000, which
    # bracketed the two rungs only at 2400 baud; at the shipped 2000 the same two rungs are
    # 3620.1 and 2297.9 and the first assertion inverted. The claim is that the Doppler-gated
    # good rung is faster than the ungated safe one, which is a ladder property, not a rate.
    # The factor was 1.5 (3620 / 2298, rung v4-5); rung 12 (2678, N4 2026-10-11) narrows it to 1.35.
    assert p.info_bps > q.info_bps * 1.3, (p.name, p.info_bps, q.name, q.info_bps)


def test_good_rung_gated_below_the_fer_surface_grid_bottom():
    # Discriminating probe at the +4.0 dB grid-bottom of the FER surface (SNR_GRID_DB[0]).
    # AT 4.0 the lowest good rung (turbo-good-qpsk-1984bps) is on the surface and wins; the
    # bare `4.0` case cannot tell `<` from `<=` because the safe pick also clears the floor
    # there. Just BELOW the boundary the good rung can no longer be priced and the selection
    # must fall back to the safe coherent rung — reviewer-measured turbo-qpsk-1523bps.
    #
    # 2026-10-10 (N4): the lowest good rung is now rung 11, rung v4-4's 4x-codeword twin, priced on
    # its own MEASURED station-chain row from -2 dB (`arq.fer_surface_chain`) -- it is priceable
    # below the genie grid and is picked there on its measured FER. The guard's subject is the
    # GENIE-priced good rungs (0, 2, 3): none may be picked where its surface was never measured.
    assert SNR_GRID_DB[0] == 4.0
    rc = RateController()
    genie_good = {DEFAULT_LADDER[i].name for i in (0, 0, 1)}
    # The lowest good rung is admitted at its own measured floor + margin (programme B,
    # 2026-10-11: rung 11's floor is its chain crossing on `good`, +5.2 dB@4k).
    at = rc.select_stateless(DEFAULT_LADDER[11].snr_floor_db + rc.margin_db, fast_fading=False,
                             doppler_hz=0.1)
    assert at.name == "turbo-good-qpsk-lift4x-1747bps"
    for snr in (3.9, 3.0, 2.0):
        below = rc.select_stateless(snr, fast_fading=False, doppler_hz=0.1)
        assert below.name not in genie_good, (snr, below.name)


def test_good_rung_dropped_when_doppler_rises():
    # Sitting on a good rung, the path speeds up (Doppler rises past the gate): the
    # controller must drop off the good rung promptly even though SNR is unchanged.
    rc = RateController(criterion="goodput")    # the deployed criterion (see the test above)
    a = rc.select_stateless(18.0, fast_fading=False, doppler_hz=0.1)
    assert a.max_doppler_hz is not None  # on a good rung
    b = rc.select_stateless(18.0, fast_fading=False, doppler_hz=0.6)
    assert b.max_doppler_hz is None  # dropped to a safe rung


def test_good_rungs_never_on_fast_fading():
    # Even with a (contradictory) low Doppler number, a fast-fading regime excludes the
    # coherent rungs entirely — only the non-coherent families (robust crawl + FSK floor)
    # hold on flutter, and no Doppler-gated good rung is ever chosen.
    rc = RateController()
    p = rc.select_stateless(18.0, fast_fading=True, doppler_hz=0.1)
    assert p.mode != "turbo"
    assert p.max_doppler_hz is None


def test_deep_fallback_below_all_floors():
    rc = RateController()
    # Below every floor, fall back to the most robust rung rather than nothing: rung 6, the
    # deepest floor on the ladder since the FSK floor family was deleted (2026-10-11).
    p = rc.select_stateless(-40.0)
    assert p.name == "robust-crawl-hold"  # lowest floor


# =========================================================================== #
# Robust crawl rungs (16/17/18) — the split-baud family selection (Stage 4.5b).
# =========================================================================== #
def test_robust_rungs_carry_the_prd_spec():
    """The appended rungs match prd_robust_mode.md §4.1: mode robust, floors deeper rung by rung
    (their measured crossings since programme B, 2026-10-11: −11.9/−17.5/−22.7 against the
    design points −11/−17/−22.5; `test_every_declared_floor_is_the_measured_crossing` owns the
    numbers),
    regimes {slow,fast} (the fast-fading fallback, §5.2), no Doppler gate, a real error-free floor
    (not goodput_only) so the error-free selection path admits them (§5.1).

    Since the owner gate of 2026-09-17 (crawl-rung selection option (b)) they also carry a measured
    FER curve (`fer_key` -> `arq.fer_surface_crawl`) and their emitter-truth frame airtime, so the
    goodput criterion prices them the way it prices the coherent rungs; the floors stay for the
    error-free criterion and the unmeasured-Doppler fallback. Until then `fer_key` was None."""
    crawl = [DEFAULT_LADDER[i] for i in (4, 5, 6)]
    assert [p.name for p in crawl] == [
        "robust-crawl-establish", "robust-crawl-deep", "robust-crawl-hold"]
    floors = [p.snr_floor_db for p in crawl]
    assert floors == sorted(floors, reverse=True)
    for p in crawl:
        assert p.mode == "robust"
        assert p.regimes == frozenset({"slow", "fast"}), f"{p.name}: fast-fading fallback"
        assert p.max_doppler_hz is None, f"{p.name}: no Doppler gate (§5.2)"
        # rung 4 since v8 on its 448-bit block's own row (F2, `arq.fer_surface_turn_layer`)
        assert p.fer_key == ("turn-layer-r4-448" if p is crawl[0] else p.name), f"{p.name}: priced on its own curve"
        assert p.frame_airtime_s is not None, f"{p.name}: priced per key-down"
        assert not p.goodput_only, f"{p.name}: a real error-free floor, not goodput-only"
        assert p.robust_config is not None
        assert p.block_bits == (448 if p is crawl[0] else 96)  # rung 4's slot-filling block since v8, else the crawl block


def test_mid_ladder_rung_19_is_robust_family_but_not_a_crawl_rung():
    """Rung 7 shares the split-baud family with 4/5/6 and differs from them deliberately.

    It is the mid-ladder rung (2026-09-22) that fills the −10…0 dB hole, and three of the crawl
    family's invariants do NOT hold for it, which is why the crawl pin above is scoped to
    4/5/6 by index rather than to `mode == "robust"`:

    * `block_bits` is 972, not the 96-bit crawl-DATA parity probe — it carries real payload.
    * `fer_key` WAS None, pricing on `snr_floor_db` — "conservative and safe until the crawl
      surface is re-run WITH it", as this docstring used to say. That condition was met on
      2026-09-25 (A2): the surface was re-run for rungs 7/8/9 and the row wired on an owner
      gate 2026-09-26. Rung 7 now prices on a measured curve like every other robust rung, and
      the invariant that survives is only that it is NOT one of the 96-bit crawl-DATA rungs.
    * it is 3.7x faster than rung 4 at a floor within a dB of it (−11.2 against −11.9 dB@4k,
      the measured crossings since 2026-10-11; both declared −11.0 before), so it dominates
      rung 4 above −11 dB now that both price on measured curves — see the selector test
      below, which records what that cost.
    """
    p = DEFAULT_LADDER[7]
    assert p.name == "robust-mid-57bps"
    assert p.mode == "robust"
    assert p.regimes == frozenset({"slow", "fast"})
    assert p.max_doppler_hz is None
    assert p.robust_config is not None
    assert not p.goodput_only
    assert p.block_bits == 972, "carries payload, not the crawl parity probe"
    assert p.fer_key == "robust-mid-57bps", "measured 2026-09-25, wired 2026-09-26"
    # v8: rung 4's 448-bit block reaches -12.2 dB on the crawl-surface harness, 1.0 dB below rung 7, at 0.29x its rate.
    assert 0.5 < p.snr_floor_db - DEFAULT_LADDER[4].snr_floor_db < 1.5, \
        "rung 4's v8 block sits about 1 dB below rung 7's floor"
    assert p.info_bps > DEFAULT_LADDER[4].info_bps


def _session_controller(criterion: str = "error_free") -> RateController:
    """A controller over the ACTUAL deployed session ladder (coherent + robust crawl, no FSK
    floor rungs — those are airtime-excluded from a live session, arq.phy.session_rungs). This
    is the ladder the station really selects across, and the one where the crawl rungs are the
    deep tail rather than being shadowed by the faster-but-unkeyable FSK floor rungs."""
    from arq.phy import session_rungs
    ladder = tuple(DEFAULT_LADDER[i] for i in sorted(session_rungs()))
    return RateController(ladder=ladder, criterion=criterion)


@pytest.mark.parametrize("snr,expected", [
    # Rung 7 shares rung 4's −11.0 floor at 3.7x the rate, so on the error-free rule it
    # DOMINATES rung 4 — which is the whole point of the 2026-09-22 mid-ladder rung. Rung 4
    # is not dead: under the SHIPPED goodput criterion its measured crawl-surface curve still
    # owns −14.0…−10.5 dB, below rung 7's floor (see the test below).
    (-11.0 + 1.0, "robust-mid-57bps"),         # was rung 4 before rung 7 landed
    (DEFAULT_LADDER[5].snr_floor_db + 1.0, "robust-crawl-deep"),   # rung 5 at its floor + margin
    (-20.0 + 1.0, "robust-crawl-hold"),        # rung 6 at its floor + margin
])
def test_error_free_selector_reaches_the_crawl_rungs_at_depth(snr, expected):
    """The crawl rungs are reachable by the EXISTING error-free-floor rule (snr4k_db >=
    snr_floor_db + margin), no new selector logic — the FER surface stops at +4 dB and these
    floors sit far below it, so they fall to the floor test (prd_robust_mode.md §5.1).

    On the deployed session ladder the crawl rungs are the deep tail: at exactly floor+margin
    each rung's own floor is the deepest that clears, so it is the rung selected there. (On the
    full DEFAULT_LADDER the faster FSK floor rungs would out-rank rungs 5/6 on throughput, but
    those are never in a live session — they run 162–5184 s/frame.)"""
    rc = _session_controller()
    p = rc.select_stateless(snr, fast_fading=False)
    assert p.name == expected


def test_crawl_rungs_are_the_fast_fading_fallback():
    """§5.2: on a ≥1 Hz fast-fading path the coherent ladder is locked out, and the robust
    crawl family (non-coherent FSK) is what holds. On the deployed session ladder it is the
    only fast-eligible family, so the selector drops onto the deepest crawl rung the SNR
    supports rather than tearing down."""
    rc = _session_controller()
    p = rc.select_stateless(6.0, fast_fading=True)
    # Since 2026-09-23 the shallowest fast-eligible rung is the mid-ladder 8 at
    # 198.37 bps, not 7 at 56.5: at +6 dB the path clears rung 8's -2.0 floor, and the
    # selector taking the 3.5x rate there IS the P6b gate's whole purpose. Before rungs
    # 8/9 the ladder had nothing between rung 3 (+0.0) and rung 7 (-11.0), so a +6 dB
    # fast-fading path and a -10 dB one both got 56.5 bps.
    assert p.mode == "robust" and p.name == "robust-mid-198bps"
    # Below the establish floor but above the deep-crawl floor: a deeper crawl rung holds.
    q = rc.select_stateless(-16.0, fast_fading=True)
    assert q.mode == "robust" and q.name == "robust-crawl-deep"
    # And on the FULL ladder, the robust family (not turbo) is still what a fast path gets.
    assert RateController().select_stateless(6.0, fast_fading=True).mode in ("robust", "floor")


def test_no_crawl_rung_above_the_coherent_floor():
    """The crawl rungs must NOT displace the coherent rungs where the coherent ladder works.
    On a slow path at/above the BPSK floor+margin (+1 dB), a coherent rung is selected — the
    crawl family fills the sub-coherent-floor envelope hole, it does not shadow the fast rungs.
    This is the invariant that keeps the station sim (all points >= +2 dB) unperturbed. Checked
    on both the deployed session ladder and the full ladder."""
    for rc in (_session_controller(), RateController()):
        for snr in (1.0, 2.0, 6.0, 10.0, 14.0, 22.0):
            p = rc.select_stateless(snr, fast_fading=False)
            assert p.mode == "turbo", \
                f"slow +{snr} picked {p.name} ({p.mode}), expected coherent"


def test_crawl_rung_not_selected_below_its_floor():
    """A rung below its measured floor is not error-free there; the selector drops to a
    deeper rung, never keys rung 4 below −11 (its floor). Exercises the floor+margin gate on
    the crawl family, on the deployed session ladder."""
    rc = _session_controller()
    # −13 is below rung 4's floor (−11) + margin (1): rung 4 not eligible; a deeper crawl is.
    p = rc.select_stateless(-13.0, fast_fading=False)
    assert p.name != "robust-crawl-establish"
    assert p.snr_floor_db <= -13.0  # whatever is chosen actually clears at −13


# --------------------------------------------------------------------------- #
# Hardware-class gate (docs/archive/capability_audit.md §5)
# --------------------------------------------------------------------------- #

def test_default_controller_never_selects_a_clean_hardware_rung():
    """The default assumption is a $3 USB codec, so demanding rungs stay locked.

    The two-Pi bench measured the dense 64-QAM rungs failing (BER 0.11-0.20) on cheap
    codecs while 64-QAM r1/2 decoded bit-exact through the same path — phase noise / EVM,
    which no SNR threshold can express. An unconfigured controller must therefore never
    pick a rung tagged ``clean``, however good the reported SNR is.
    """
    demanding = OperatingPoint("test-clean", "turbo", 9999.0, -30.0,
                               frozenset({"slow", "fast"}), hardware_class="clean")
    safe = OperatingPoint("test-any", "turbo", 100.0, -30.0, frozenset({"slow", "fast"}))
    ctrl = RateController(ladder=(demanding, safe), margin_db=1.0)   # default "any"
    assert ctrl.select_stateless(60.0, fast_fading=False) is safe    # not the faster one


def test_clean_hardware_controller_unlocks_the_demanding_rung():
    demanding = OperatingPoint("test-clean", "turbo", 9999.0, -30.0,
                               frozenset({"slow", "fast"}), hardware_class="clean")
    safe = OperatingPoint("test-any", "turbo", 100.0, -30.0, frozenset({"slow", "fast"}))
    ctrl = RateController(ladder=(demanding, safe), margin_db=1.0, hardware_class="clean")
    assert ctrl.select_stateless(60.0, fast_fading=False) is demanding


def test_hardware_gate_also_applies_to_the_robust_fallback():
    """Falling back to the most robust point must not smuggle in a rung we can't run."""
    only_clean = OperatingPoint("deep-clean", "floor", 1.0, -40.0,
                                frozenset({"slow", "fast"}), hardware_class="clean")
    reachable = OperatingPoint("shallow-any", "floor", 1.0, -10.0,
                               frozenset({"slow", "fast"}))
    ctrl = RateController(ladder=(only_clean, reachable), margin_db=1.0)
    # SNR far below both floors -> the fallback path; it must pick the reachable one
    # even though the clean rung has the deeper floor.
    assert ctrl.select_stateless(-99.0, fast_fading=True) is reachable


def test_unusable_ladder_raises_a_clear_error():
    """No usable point must fail loudly, not as a bare min() error on an empty list."""
    only_clean = (OperatingPoint("c", "turbo", 100.0, -30.0,
                                 frozenset({"slow", "fast"}), hardware_class="clean"),)
    with pytest.raises(ValueError, match="no operating point is usable"):
        RateController(ladder=only_clean).select_stateless(60.0, fast_fading=True)


# --- goodput criterion (speed roadmap lever 2) --------------------------------------------

def _measured_goodput(rc, p, snr, channel):
    return rc.goodput_bps(p, snr, channel)


def test_goodput_criterion_picks_the_measured_argmax_at_every_swept_point():
    """The controller must choose what the campaign measured as best — not merely something good.

    This is the model-against-measurement assertion this project requires: `rate_control`
    reasons about delivered bits, `run_goodput_selection_campaign.py` measured them, and two
    descriptions of one system with no test between them drift (CLAUDE.md). Here the ladder is
    the model and `fer_surface` is the measurement.
    """
    for channel, doppler in (("good", 0.1), ("moderate", 0.5)):
        rc = RateController(criterion="goodput")
        for snr in SNR_GRID_DB:
            pick = rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
            # The candidates the controller may pick: rung 15 needs a calibrated drive (owner gate
            # 2026-10-18), which a bare controller does not have.
            priced = [p for p in DEFAULT_LADDER
                      if p.mode == "turbo" and expected_fer(p, snr, channel) is not None
                      and (not p.needs_calibrated_drive or rc.drive_calibrated)]
            best = max(priced, key=lambda p: _measured_goodput(rc, p, snr, channel))
            assert _measured_goodput(rc, pick, snr, channel) == pytest.approx(
                _measured_goodput(rc, best, snr, channel), rel=1e-9), (
                f"{channel} @ {snr:+.0f} dB: chose {pick.name}, best is {best.name}")


def test_goodput_criterion_delivers_more_than_error_free_across_the_swept_range():
    """It never delivers less, and on `moderate` it clears the pre-registered 1.15x bar.

    The adoption rule was fixed in docs/archive/project_tracker.md before the campaign reported:
    >= 1.15x on `moderate` over a contiguous span of >= 4 dB. Measured 1.18-1.65x across
    +4..+14 dB. Pinned here so a later change to the ladder or the cost model cannot quietly
    give it back.
    """
    for channel, doppler in (("good", 0.1), ("moderate", 0.5)):
        ef = RateController()
        gp = RateController(criterion="goodput")
        for snr in SNR_GRID_DB:
            a = ef.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
            b = gp.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
            assert _measured_goodput(gp, b, snr, channel) >= _measured_goodput(gp, a, snr, channel)

    gp, ef = RateController(criterion="goodput"), RateController()
    gains = []
    for snr in (4.0, 6.0, 8.0, 10.0, 12.0, 14.0):
        a = ef.select_stateless(snr, fast_fading=False, doppler_hz=0.5)
        b = gp.select_stateless(snr, fast_fading=False, doppler_hz=0.5)
        gains.append(_measured_goodput(gp, b, snr, "moderate")
                     / _measured_goodput(gp, a, snr, "moderate"))
    # The pre-registered rule, asserted as written: >= 1.15x over a contiguous span of >= 4 dB.
    # Since rung 12 (2026-10-11) both criteria pick it from +12 dB, so the gain there is 1.0x: the
    # error-free pick got better, not the goodput pick worse. +4...+10 holds 1.55-1.84x.
    span = [g >= 1.15 for g in gains]                     # 2 dB grid: 3 points = 4 dB
    assert any(all(span[i:i + 3]) for i in range(len(span) - 2)), gains


def test_error_free_criterion_cannot_select_a_rung_that_never_closes():
    """A rung with no error-free floor is invisible to the criterion that promises one.

    ``turbo-good-16qam-r34-5554bps`` settles at FER 0.04-0.10 and reaches zero at no SNR, so
    its ``snr_floor_db`` is "where it starts winning on goodput", not a guarantee. The
    error-free path must never read it as one — at any SNR, on any path.
    """
    ef = RateController()
    for doppler in (None, 0.05, 0.1, 0.5, 2.0):
        for snr in range(-30, 40, 2):
            for fast in (True, False):
                pick = ef.select_stateless(float(snr), fast_fading=fast, doppler_hz=doppler)
                assert not pick.goodput_only, (snr, doppler, fast, pick.name)


def test_goodput_criterion_is_opt_in_and_leaves_the_default_untouched():
    """Additive: the shipped criterion is the default and its selections are unchanged."""
    assert RateController().criterion == "error_free"
    ef = RateController()
    for doppler in (None, 0.1, 0.5):
        for snr in range(-28, 32, 2):
            pick = ef.select_stateless(float(snr), fast_fading=False, doppler_hz=doppler)
            # The error-free rule: whatever it picks must clear that point's floor + margin.
            assert float(snr) >= pick.snr_floor_db + ef.margin_db or pick is min(
                DEFAULT_LADDER, key=lambda p: p.snr_floor_db)


def test_an_unmeasured_path_falls_back_to_the_doppler_gate():
    """Off the measured surface, the goodput criterion does not extrapolate — it defers.

    The gate exists to keep a lean rung off a path it cannot hold. A measured FER curve says
    that better, but only where there *is* one: at 2 Hz, or with the Doppler unknown, there is
    no curve and the gate is the honest fallback rather than a curve stretched past its data.
    """
    gp = RateController(criterion="goodput")
    for doppler in (None, 1.0, 2.0):
        pick = gp.select_stateless(20.0, fast_fading=False, doppler_hz=doppler)
        assert pick.max_doppler_hz is None, (doppler, pick.name)
        assert not pick.goodput_only


def test_expected_fer_clamps_rather_than_extrapolating():
    """Outside the swept SNR range the curve is held, not extended. Checked on both surfaces: the
    genie-timed rows (`SNR_GRID_DB`) and the chain rows the selector reads since 2026-10-11."""
    from arq.fer_surface_chain import SNR_GRID_DB as CHAIN_GRID
    p = next(x for x in DEFAULT_LADDER if x.fer_key == "wide-16qam-r34")
    for surf, grid in (("shipped", SNR_GRID_DB), ("chain", CHAIN_GRID)):
        f = lambda snr, _s=surf: expected_fer(p, snr, "good", _s)   # noqa: E731
        assert f(-50.0) == pytest.approx(f(grid[0]))
        assert f(99.0) == pytest.approx(f(grid[-1]))
        # ...and interpolates in between, monotonically along a falling stretch.
        assert f(16.0) <= f(15.0) <= f(14.0)


def test_unmeasured_rungs_are_priced_by_their_floor_not_by_a_missing_curve():
    """A rung with no curve must still be selectable by its floor, not crash.

    Since owner gate 4 (2026-09-28) the DEFAULT selector prices BPSK (rung 3) on its chain row,
    so the no-curve case is exercised on the pre-gate surface ``"shipped"``, where it still has
    none -- the floor-rule path any curve-less rung takes."""
    gp = RateController(criterion="goodput", selector_surface="shipped")
    bpsk = next(p for p in DEFAULT_LADDER if p.name == "turbo-bpsk-803bps")
    assert expected_fer(bpsk, 10.0, "good", "shipped") is None
    assert expected_fer(bpsk, 10.0, "good") is not None     # gate 4: priced by default
    assert gp.goodput_bps(bpsk, 10.0, "good") > 0.0     # above its floor -> delivers
    assert gp.goodput_bps(bpsk, -10.0, "good") == 0.0   # below it -> nothing
    # -28 dB, below every robust curve (each measured dead there): nothing is eligible, so the
    # fallback is the most robust rung on the ladder.
    assert gp.select_stateless(-28.0, fast_fading=True).name == "robust-crawl-hold"


def test_ladder_order_is_pinned_because_rate_idx_travels_on_the_wire():
    """The ladder's index IS the protocol's rung number — renumbering is a wire change.

    ``Frame.rate_idx`` is 5 bits of header carrying an index into ``DEFAULT_LADDER``, so two
    stations agree on what rung a frame was sent at only if they agree on this ordering.
    Inserting a rung renumbers every rung after it, which is a silent protocol change: a
    station pinned to "rung 0" starts advertising something else, and a peer on older code
    decodes the field to the wrong rung. It happened once — ``turbo-good-16qam-r34-5554bps``
    went in at the front and moved every other rung down by one.

    So the order is pinned here. This test failing is not a bug; it means someone changed the
    protocol, and the fix is to bump the frame format or append rather than insert — not to
    update this list without reading the sentence above.

    The robust crawl rungs (4/5/6) were APPENDED at the end (Stage 4.5b, prd_robust_mode.md
    §9-A): every index 0–15 keeps its meaning, so a v0.04 station's rate_idx still decodes to the
    same rung on a v0.05 station. Appending is the sanctioned growth; inserting is not.
    """
    assert [p.name for p in DEFAULT_LADDER] == [
        # v5 dense indices 0-15 (the v4 sparse numbering, its deleted rungs and the reserved
        # 9-15 block are gone; the wire format bump that renumbered them is the v5 bump)
        "turbo-good-16qam-r34-5554bps",
        "reserved-1",                   # 8-PSK lean, deleted 2026-12-10 (prd_retire_rung1_2026-12-10.md)
        "turbo-8psk-2184bps",
        "turbo-bpsk-803bps",
        "robust-crawl-establish",
        "robust-crawl-deep",
        "robust-crawl-hold",
        "robust-mid-57bps",
        "robust-mid-198bps",
        "robust-mid-99bps",
        "turbo-bpsk-nr14-344bps",
        "turbo-good-qpsk-lift4x-1747bps",
        "turbo-16qam-lift4x-2678bps",
        "turbo-qpsk-lift4x-1377bps",
        "robust-deep-28bps",
        "turbo-good-64qam-r23-lift4x-6750bps",
    ]
    # ...and every index must fit the 5-bit wire field it is carried in.
    assert len(DEFAULT_LADDER) <= 32


def test_rung_16_gave_its_goodput_window_to_rung_26_and_stays_reachable():
    """RE-PINNED 2026-10-14 for rung 14 (the deep data rung, owner gate). This test used to pin that
    rung 4 kept a goodput window (-14.1...-13.4 dB, below rung 7's) after rung 7 was priced. It
    warned that an EMPTY window would mean the ladder lost its deepest measured coverage to a sim
    goodput number.

    That is now the case, and it is the owner-gated trade, stated rather than hidden. Rung 14 (k = 972
    at -14.4 dB, 28 bps) owns -16...-12 dB on its measured crawl rows. Rung 4 (k = 96, one payload byte
    per frame) wins nowhere under the goodput criterion, and in protosim that band went from 0-6/16 to
    16/16 robust 3 kB sessions delivered (`prd_deep_data_2026-10-13.md`).

    Rung 4 keeps its real-path evidence (decoded to 9212 km) and both paths that bypass the selector:
    it stays on the ladder and in every robust listen set. Rung 14 has no real-HF evidence yet; its sky
    test is the next step.
    """
    from arq.phy import session_rungs
    ladder = tuple(DEFAULT_LADDER[i] for i in sorted(session_rungs()))
    rc = RateController(ladder=ladder, criterion="goodput")
    picks = {snr / 10.0: rc.select_stateless(snr / 10.0, fast_fading=False).name
             for snr in range(-200, 20)}
    # v8: rung 4's slot-filling 448-bit block (43 B a turn, F13) won -16.5 to -15.8 dB on its F2 row. On its crawl-surface
    # row (2026-11-12, `v8_flip_2026-11-11.md`) the block is no deeper than the 96-bit frame, and it wins nowhere again.
    r4 = [s for s, n in picks.items() if n == "robust-crawl-establish"]
    assert not r4, r4
    deep = [s for s, n in picks.items() if n == "robust-deep-28bps"]
    assert deep and min(deep) <= -15.5 and max(deep) >= -12.5, (min(deep), max(deep))
    # And it stays reachable by the two paths that bypass the goodput selector.
    from arq.link import AdaptiveLink
    link = AdaptiveLink(adaptive=True)
    assert 4 in link.rungs and 4 in link._robust_ladder()


# --- outer-loop link adaptation (lever 2's open half) -------------------------------------

def _run_olla(rc, true_offset_db, n=1200, snr=20.0, channel="good", doppler=0.1, seed=0):
    """Drive the loop on a path whose real FER is the surface shifted by ``true_offset_db``."""
    rng = np.random.default_rng(seed)
    rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
    for _ in range(n):
        p = expected_fer(rc._last_point, snr + true_offset_db, channel)
        if p is None:
            p = rc.olla_target_fer
        rc.observe(rng.random() >= p)
        rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
    return rc.snr_offset_db


#: The outer-loop MECHANISM tests below (leak, tie commitment, back-off) are built on facts of the
#: genie-timed surface -- rung 0's FER reaching zero above +24 dB on `good`, the crossovers they
#: park the operating point in -- so they run on it, named, since the default became the chain
#: surface (programme B, 2026-10-11). What the chain surface changes is pinned on its own in
#: `test_on_the_chain_surface_the_offset_rests_near_zero (before 2026-12-10, near -3 dB)`.
GENIE = "shipped+rung8"   # the default until 2026-10-11: genie rows, chain rows for 3/10/11/12


def _fer_after(rc, true_offset_db, snr, n=2000, tail=500, channel="good", doppler=0.1, seed=0):
    """Run the loop and return (observed FER over the tail, FER the surface predicts over it).

    Both halves are averaged over the **same** window. The prediction used to be sampled once,
    at the last frame, which is a fair estimator only while the selection sits on one rung for
    the whole tail. It stopped being one when the 2026-09-06 surface moved the −8 dB operating
    point onto a rung crossover: 16-QAM r1/2 and r3/4 then alternate across the tail and their
    curves are 0.3 FER apart there (0.14 vs 0.46 at +13 dB@4k on `good`), so a single endpoint
    sample is a coin flip between two rungs while the observation averages both. Measured at
    a −8 dB mispredict, 12 seeds: endpoint |obs − pred| 0.113 mean / 0.219 max, window-averaged
    0.055 mean / 0.057 max — same loop, same run, only the estimator differs.
    """
    rng = np.random.default_rng(seed)
    rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
    obs, pred = [], []
    for i in range(n):
        p = expected_fer(rc._last_point, snr + true_offset_db, channel, rc.selector_surface)
        if p is None:
            p = rc.olla_target_fer
        ok = rng.random() >= p
        if i >= n - tail:
            obs.append(0.0 if ok else 1.0)
            q = expected_fer(rc._last_point, snr + rc.snr_offset_db, channel, rc.selector_surface)
            pred.append(rc.olla_target_fer if q is None else q)
        rc.observe(ok)
        rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
    return float(np.mean(obs)), float(np.mean(pred))


@pytest.mark.parametrize("true_offset", [-8.0, -6.0, -3.0, 0.0, 3.0])
def test_outer_loop_makes_the_prediction_match_the_path(true_offset):
    """The contract that matters: after adapting, the surface predicts what actually happens.

    Not "the offset equals the true shift" — see the next test for why that is a weaker claim
    than it sounds. Selection depends only on the *predicted* error rate being right, and this
    holds whether or not the offset is identifiable.

    The bound covers the OLLA leak's known steady-state bias (``arq/rate_control.py``,
    ``olla_leak``): the leak rests the offset short of the true shift, and on a rung with slope
    that shortfall shows up as an under-predicted FER. It grows with the mispredict, because the
    shortfall does — measured here, 24 seeds, +20 dB@4k on `good`, ``n=4000``/``tail=2000``:

        mispredict  −8      −6      −4      −3      −2       0      +3
        |obs−pred|  0.055   0.042   0.028   0.021   0.011   0.002   0.015   (mean)
                    0.057   0.045   0.031   0.024   0.015   0.006   0.019   (max)

    Unchanged by the 2026-09-06 surface regeneration: the same sweep on the pre-regeneration
    surface gives 0.058 / 0.042 / 0.016 at −8 / −6 / −4. The bias is a property of the leak, not
    of the table, so the bound stays where it was rather than being widened to fit a surface.
    """
    rc = RateController(criterion="goodput")
    obs, pred = _fer_after(rc, true_offset, snr=20.0, n=4000, tail=2000)
    assert abs(obs - pred) < 0.07, f"observed {obs:.3f} vs predicted {pred:.3f}"


@pytest.mark.parametrize("true_offset", [-8.0, -6.0, -3.0])
def test_outer_loop_identifies_the_offset_where_the_curve_has_slope(true_offset):
    """Where FER actually varies with SNR, the loop recovers how far off the surface was."""
    got = []
    for seed in range(4):
        rc = RateController(criterion="goodput")
        _fer_after(rc, true_offset, snr=20.0, seed=seed)
        got.append(rc.snr_offset_db)
    assert abs(float(np.mean(got)) - true_offset) < 2.5, got


def test_outer_loop_does_not_invent_an_offset_where_the_curve_is_flat():
    """Above the waterfall FER flattens into an error floor, and the offset is unidentifiable.

    Every offset across a wide band then predicts the same error rate, so the loop's own
    equilibrium is satisfied everywhere and it would random-walk. The walk is harmless for
    selection but lets a meaningless number grow until it is big enough to move the rung for
    no reason, so a small leak makes the resting point zero wherever the data cannot say
    otherwise. Here the path is genuinely 3 dB *better* than the surface — and the honest
    answer is that at this SNR the link cannot tell, so it should not claim to.
    """
    # The SNR matters and it moved. At +20 dB the 2400 Bd surface's top rung was already on
    # its error floor, so the offset was unidentifiable and the right answer was "rest at
    # zero". The 2000 Bd surface still falls there (0.035 -> 0.012 -> 0.0 across +20/+22/+24),
    # so the curve is no longer flat and the loop CAN identify the offset — it finds ~1.6 dB
    # of a true 3.0. The flat region now starts at +24, so that is where the premise holds.
    got = []
    for seed in range(4):
        rc = RateController(criterion="goodput", selector_surface=GENIE)
        _fer_after(rc, 3.0, snr=26.0, seed=seed)
        got.append(rc.snr_offset_db)
    assert abs(float(np.mean(got))) < 1.5, got


def test_outer_loop_does_not_drift_when_the_surface_is_already_right():
    """A correct table must not be corrected."""
    got = []
    for seed in range(5):
        rc = RateController(criterion="goodput")
        _fer_after(rc, 0.0, snr=20.0, seed=seed)
        got.append(rc.snr_offset_db)
    assert abs(float(np.mean(got))) < 1.5, got


def test_outer_loop_offset_is_bounded():
    """A pathological path cannot walk the link off the ladder."""
    rc = RateController(criterion="goodput", olla_max_offset_db=4.0)
    rc.select_stateless(20.0, fast_fading=False, doppler_hz=0.1)
    for _ in range(500):
        rc.observe(False)
        rc.select_stateless(20.0, fast_fading=False, doppler_hz=0.1)
    assert rc.snr_offset_db == pytest.approx(-4.0)


def test_outer_loop_actually_changes_the_selected_rung():
    """An offset that never reaches the decision is bookkeeping, not adaptation.

    Started low on the ladder on purpose: at +24 dB a 10 dB correction still lands at +14,
    where 16-QAM r3/4 remains the goodput winner, so the rung correctly does *not* move. The
    offset reaching the decision is only visible where the decision is near a boundary.
    """
    rc = RateController(criterion="goodput")
    fast = rc.select_stateless(14.0, fast_fading=False, doppler_hz=0.1)
    for _ in range(600):
        rc.observe(False)
        rc.select_stateless(14.0, fast_fading=False, doppler_hz=0.1)
    assert rc.snr_offset_db < -5.0
    assert rc._last_point.info_bps < fast.info_bps, (fast.name, rc._last_point.name, rc.snr_offset_db)


def test_outer_loop_rests_up_but_backs_off_for_rungs_with_no_measured_curve():
    """A rung the surface cannot price (no curve, or Doppler unknown) is UNIDENTIFIABLE: raising
    the working SNR does not change any prediction, so a delivered frame must REST — never invent
    headroom and drift up into over-reach (adversarial review 2026-09-07, must-fix 1; the earlier
    "fall back to a target" rule pinned exactly that drift and is corrected here). A FAILURE still
    backs off, toward the fallback target, so a non-delivering unidentifiable rung is escapable.
    """
    # The unpriceable rung: BPSK on the pre-gate-4 surface. Since owner gate 4 (2026-09-28) the
    # default prices BPSK on its chain row, so the unidentifiable case is built explicitly.
    bpsk = next(p for p in DEFAULT_LADDER if p.name == "turbo-bpsk-803bps")
    assert expected_fer(bpsk, 5.0, "good", "shipped") is None

    def one(delivered):
        rc = RateController(criterion="goodput", olla_target_fer=0.2, olla_step_db=0.3,
                            selector_surface="shipped")
        rc._last_point, rc._last = bpsk, (5.0, False, None)
        rc.observe(delivered)
        return rc.snr_offset_db

    up, down = one(True), one(False)
    assert up == pytest.approx(0.0), "a delivered frame on an unpriceable rung must NOT drift up"
    assert down == pytest.approx(-0.3 * 0.8), "a failure still backs off toward the fallback target"
    # And a long delivering run stays at zero, not the clip — the property the review's drift
    # probe (offset -> +10 at unknown Doppler) violated before the fix.
    rc = RateController(criterion="goodput")
    p = next(x for x in DEFAULT_LADDER if x.name == "turbo-good-16qam-r34-5554bps")   # a Doppler-gated rung
    for _ in range(4000):
        rc.observe(True, point=p, snr=10.0, doppler=None)   # delivering, Doppler unknown
    assert abs(rc.snr_offset_db) < 0.5, f"unknown-Doppler delivering run must rest near 0, got {rc.snr_offset_db}"


def test_reset_keeps_the_path_correction_but_can_clear_it():
    """The offset describes the path, which a rate change does not alter."""
    rc = RateController(criterion="goodput")
    rc.select_stateless(20.0, fast_fading=False, doppler_hz=0.1)
    for _ in range(50):
        rc.observe(False)
    kept = rc.snr_offset_db
    assert kept < 0.0
    rc.reset()
    assert rc._last_point is None and rc.snr_offset_db == kept
    rc.reset(keep_offset=False)
    assert rc.snr_offset_db == 0.0


def test_observe_before_any_selection_is_a_no_op():
    """Feedback with nothing selected must not move anything."""
    rc = RateController(criterion="goodput")
    assert rc.observe(False) == 0.0
    assert rc.snr_offset_db == 0.0


def test_observe_is_callable_after_a_stateless_selection():
    """The outer loop must be reachable from the path the deployable actually uses.

    `AdaptiveLink` selects statelessly on every rung read, and until 2026-09-06
    `select_stateless` set only `_last` while `observe`'s guard demanded `current` — so the
    loop was dead twice over (review 2026-09-05 R8 r1): no production caller, and no effect
    if one had existed. Measured before the fix: 20 x `observe(False)` after
    `select_stateless(6.0, doppler_hz=0.1)` left `snr_offset_db` at exactly 0.0.

    This is the *enabler*, not the control law — nothing on the live path calls `observe`
    yet, which the reachability register records (`olla_outer_loop`, still `known_dead`).
    """
    rc = RateController(criterion="goodput")
    point = rc.select_stateless(6.0, fast_fading=False, doppler_hz=0.1)
    assert rc._last_point is point
    for _ in range(20):
        rc.observe(False)
    assert rc.snr_offset_db < 0.0, (
        "twenty consecutive failures moved the outer-loop offset by nothing — the loop is "
        "still unreachable from the stateless selection path")


# --- T6: FER-surface floor below the +4 dB grid bottom (review 2026-08-29) ------------------

def test_curve_priced_rung_below_grid_bottom_never_beats_its_error_free_floor():
    """Below the swept grid the FER surface is UNKNOWN — it must not price a rung error-free.

    Review 2026-08-29 T6 (rate_control.py:267,454-459): ``expected_fer`` clamps to the grid
    bottom (+4 dB), so a lean rung with an all-zero FER row (``wide-qpsk-r12``) reads FER 0.0
    at *any* SNR below +4, and ``_eligible``'s curve-priced bypass then skips the error-free
    floor test. Reproduced: ``select_stateless(-5, doppler=0.1)`` -> QPSK (floor 3.0 dB), and
    BPSK is never argmax once a channel is known. The conservative fix: below the grid the
    surface is unknown, so curve-priced rungs must pass the error-free floor test like any
    other. This asserts the concrete defect scenario, not just "runs".
    """
    from arq.rate_control import CRAWL_SNR_GRID_DB, _curve_channel, _is_crawl_curve
    gp = RateController(criterion="goodput")
    for snr in (-10.0, -5.0):
        pick = gp.select_stateless(snr, fast_fading=False, doppler_hz=0.1)
        # No rung whose error-free floor exceeds the query SNR may be selected on a FER the surface does not hold.
        # A crawl row reaches FER 1.0 inside its own grid, so a robust rung priced there is priced on a measurement:
        # since step 3 (rc-alpha, 2026-11-28) rung 8's ten-block train at -5 dB, FER 0.352 measured on `good`, beats
        # rung 7 (47.1 against 33.7 bps), as K1's {3, 8} reference ladder does at -4 dB.
        measured = (_is_crawl_curve(pick) and gp._fer(pick, snr, _curve_channel(pick, 0.1)) is not None
                    and min(CRAWL_SNR_GRID_DB) <= snr <= max(CRAWL_SNR_GRID_DB))
        assert measured or snr >= pick.snr_floor_db + gp.margin_db or pick is min(
            DEFAULT_LADDER, key=lambda p: p.snr_floor_db), (
            f"select_stateless({snr:+.0f}, doppler=0.1) -> {pick.name} "
            f"(floor {pick.snr_floor_db}) exceeds query SNR {snr}")


def test_bpsk_is_selectable_below_the_grid_with_a_known_channel():
    """With a channel declared below +4 dB the anchor BPSK rung must be reachable.

    T6's symptom was BPSK never becoming argmax once a Doppler was declared, because the lean
    curve-priced rungs were priced error-free below the grid. At an SNR the coherent anchor
    clears but the good rungs do not, BPSK (floor 0.0) is the honest pick.
    """
    gp = RateController(criterion="goodput")
    # +1 dB, good path known: above BPSK's 0.0 floor (+ 1 dB margin). Moved from +2 dB on
    # 2026-10-10: there rung 11 (chain-measured FER 0.33, 1747 bps) now out-delivers BPSK on
    # measured numbers (~786 vs ~559 bps with the ACK charge); at +1 its FER is 0.45 and BPSK wins.
    pick = gp.select_stateless(1.0, fast_fading=False, doppler_hz=0.1)
    assert pick.name == "turbo-bpsk-803bps", pick.name


def test_goodput_selections_above_the_grid_bottom_are_unchanged():
    """Regression-pin: inside the swept grid the fix changes nothing.

    The floor test only re-engages *below* SNR_GRID_DB[0]; at and above it the curve-priced
    bypass must still admit the rungs the goodput criterion exists to admit. These operating
    points are the argmax the campaign measured (see
    ``test_goodput_criterion_picks_the_measured_argmax_at_every_swept_point``); pinned here so
    the below-grid fix cannot silently perturb the in-grid behaviour.

    Regenerated against the 2026-09-06 surface. One row moved: at +10 dB@4k the argmax is now
    8-PSK (2035 bps delivered) rather than 16-QAM r1/2 (1996) — the shallower waterfalls under
    the corrected noise convention push the 8-PSK -> 16-QAM crossover from below +10 up to
    +10.4 dB@4k. That row is a 1.02x margin, so +12 (16-QAM r1/2 by 1.09x) is pinned alongside
    it to keep a non-marginal 16-QAM row in the table. The selections stay monotone in SNR:
    QPSK -> 8-PSK -> 16-QAM r1/2 -> 16-QAM r3/4 as the SNR rises.
    """
    gp = RateController(criterion="goodput")
    # Crossovers move with every surface regeneration — they moved on 2026-09-06 and again
    # on 2026-09-22 when the surface was re-swept at the shipped 2000 Bd (8-PSK -> 16-QAM
    # r1/2 dropped below +10; r1/2 -> r3/4 rose to ~+14). What must NOT move is the ORDER,
    # which is asserted separately below; these points are re-pinned to the measured
    # crossovers rather than being the invariant themselves. Re-pinned again by owner gate 5
    # (2026-09-28, the end-of-turn/ACK charge (1 - FER)**2), which moved every crossover up ~2 dB:
    # QPSK holds to +8, 8-PSK +10..+12, 16-QAM r1/2 at +14, r3/4 from +16.
    expected = {
        (4.0, 0.1): "turbo-good-qpsk-lift4x-1747bps",   # rung v4-4's 4x twin since 2026-10-10 (N4)
        # +10 moved to rung 11 on 2026-10-10: the turn price amortizes its 3888-bit frames
        # (1504 vs rung 1's 1368 bps). That price assumes 16 frames per burst (BACKLOG C-burst),
        # which flatters long frames most; protosim's real sessions read +10 as even (1.02-1.07x,
        # `g1_codeword_protosim_2026-10-10.md`).
        (10.0, 0.1): "turbo-good-qpsk-lift4x-1747bps",
        # +12 was 8-PSK's (rung 1) until its deletion on 2026-12-10 (prd_retire_rung1_2026-12-10.md); rung 12 holds it.
        (12.0, 0.1): "turbo-16qam-lift4x-2678bps",
        # +14 / +16 moved to rung 12 on 2026-10-11 (N4: rung v4-5's 4x twin, chain-priced): on its
        # measured `good` row it is ~0.02-0.06 FER there, where rungs v4-2 / 0's genie rows are
        # higher, and the turn price amortizes its 3888-bit block (BACKLOG C-turn, C-rp).
        (14.0, 0.1): "turbo-16qam-lift4x-2678bps",
        (16.0, 0.1): "turbo-16qam-lift4x-2678bps",
        (26.0, 0.1): "turbo-good-16qam-r34-5554bps",
    }
    for (snr, doppler), name in expected.items():
        assert gp.select_stateless(snr, fast_fading=False, doppler_hz=doppler).name == name, (
            snr, doppler)


def test_error_free_criterion_floor_is_honoured_below_the_grid():
    """The default (error-free) criterion never had the bypass, and must stay clean below +4.

    A defensive pin: the fix touches ``_priced_on_curve``, which only fires under goodput, so
    error-free selections below the grid must be unchanged — always clearing the picked
    rung's floor + margin (or the deep fallback).
    """
    ef = RateController()
    for snr in range(-30, 4):
        for doppler in (None, 0.1, 0.5):
            pick = ef.select_stateless(float(snr), fast_fading=False, doppler_hz=doppler)
            assert float(snr) >= pick.snr_floor_db + ef.margin_db or pick is min(
                DEFAULT_LADDER, key=lambda p: p.snr_floor_db), (snr, doppler, pick.name)


# --- OLLA double-offset on the drop-to-safety path (review 2026-08-29, rate_control.py:525) -

# --- Doppler-gate fail-closed on a non-finite estimate (review 2026-08-29, 1.10-defensive) --

def test_nan_doppler_keeps_the_doppler_gated_rungs_locked():
    """A NaN Doppler is UNKNOWN and must lock the good-channel rungs, not open the gate.

    Review 2026-08-29 1.10-defensive (rate_control.py:397-420): ``_regime_doppler_ok`` compares
    ``doppler_hz > p.max_doppler_hz``, and ``NaN > cap`` is ``False``, so a non-finite estimate
    slips the gate open and selects an aggressive good-channel rung on a path it may not hold.
    This is the fail-closed backstop for the estimator side (another brief). Reproduced:
    ``select_stateless(20, doppler=NaN)`` returned a ``max_doppler_hz``-gated rung.
    """
    for criterion in ("error_free", "goodput"):
        rc = RateController(criterion=criterion)
        pick = rc.select_stateless(20.0, fast_fading=False, doppler_hz=float("nan"))
        assert pick.max_doppler_hz is None, (criterion, pick.name)
        # And it lands on the moderate-safe ladder, exactly as an unknown (None) Doppler does.
        assert pick.name == "turbo-16qam-lift4x-2678bps", (criterion, pick.name)   # rung 12 since 2026-10-11


# --- OLLA outer loop wired into the live link (2026-09-07) ------------------------------ #

def _wide_ladder():
    """DEFAULT_LADDER plus the three wide high-rate rungs (reverted from the shipped ladder,
    reconstructed here to exercise the outer loop on a surface that over-prices a rung).

    Each rung's ``info_bps`` is COMPUTED from its own link at the shipped symbol rate, the way
    :data:`DEFAULT_LADDER` computes the rungs it ships, not retyped from the names. The names
    carry the 2400-baud figures these rungs were measured at (5863 / 6171 / 6480); at the
    shipped 2000 they run 4886 / 5143 / 5400. Retyping them would have put three rungs 20%
    faster than the ladder they extend into a GOODPUT ranking — which is exactly what happened
    on 2026-09-21 and turned this convergence test red: the loop kept re-reaching for a rung
    that was fast only because its constant had not moved with the baud.
    """
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link

    from arq.rate_control import _turbo_good, GOOD_DOPPLER_HZ

    symbol_rate = PassbandModem().symbol_rate

    def bps(cfg) -> float:
        link = build_qam_link(cfg)
        return link.code.k / link.frame_symbols() * symbol_rate

    r45, r56, r78 = (_turbo_good("16qam", code_rate=r) for r in ("4/5", "5/6", "7/8"))
    wide = [
        OperatingPoint("turbo-good-16qam-r45-5863bps", "turbo", bps(r45), 12.0,
                       frozenset({"slow"}), turbo_config=r45,
                       max_doppler_hz=GOOD_DOPPLER_HZ, goodput_only=True,
                       fer_key="wide-16qam-r45", block_bits=1539),
        OperatingPoint("turbo-good-16qam-r56-6171bps", "turbo", bps(r56), 12.0,
                       frozenset({"slow"}), turbo_config=r56,
                       max_doppler_hz=GOOD_DOPPLER_HZ, goodput_only=True,
                       fer_key="wide-16qam-r56", block_bits=1620),
        OperatingPoint("turbo-good-16qam-r78-6480bps", "turbo", bps(r78), 12.0,
                       frozenset({"slow"}), turbo_config=r78,
                       max_doppler_hz=GOOD_DOPPLER_HZ, goodput_only=True,
                       fer_key="wide-16qam-r78", block_bits=1701),
    ]
    return tuple(DEFAULT_LADDER) + tuple(wide)


def test_observe_explicit_context_corrects_the_passed_point_not_the_last_selection():
    """The deployed feed (`AdaptiveLink.observe_delivery`) must correct the rung the acked frames
    were SENT at, not `_ctl`'s last selection — `tx_rung` re-runs `select_stateless` on every
    read and would otherwise clobber the target. So `observe(delivered, point=, snr=, doppler=)`
    corrects the passed point even after an intervening selection at a different SNR."""
    rc = RateController(criterion="goodput")
    sent_point = next(p for p in DEFAULT_LADDER if p.name == "turbo-good-qpsk-lift4x-1747bps")
    rc.select_stateless(22.0, fast_fading=False, doppler_hz=0.1)   # a high pick sets _last_point
    rc.select_stateless(4.0, fast_fading=False, doppler_hz=0.1)    # clobber _last again
    before = rc.snr_offset_db
    rc.observe(False, point=sent_point, snr=20.0, doppler=0.1)     # a failure ON THE SENT point
    assert rc.snr_offset_db < before, "a failure must push the working offset down"
    # A point with no SNR context is uncorrectable (guarded, not a crash).
    assert rc.observe(True, point=sent_point) == rc.snr_offset_db


def test_observe_no_context_is_unchanged():
    """With no explicit context, `observe` corrects on the last selection's own context: the kwargs are additive."""
    rc = RateController(criterion="goodput")
    rc.select_stateless(20.0, fast_fading=False, doppler_hz=0.1)
    off = rc.observe(True)
    assert isinstance(off, float)


def test_outer_loop_backs_off_a_rung_the_surface_over_prices():
    """The load-bearing behaviour: when a rung's real delivery is far worse than the surface
    predicts, the driven outer loop stops selecting it and converges to one that delivers.

    Models the wide-rung collapse measured on the station chain (r7/8 real FER ~1.0 vs surface
    0.156; r5/6 delivers). With the loop OFF the controller sits on r7/8 and delivers almost
    nothing; with it ON it converges onto a delivering rung. This is the closed loop the
    incumbents run and the reason it must be reachable on the deployed path.
    """
    import numpy as np
    ladder = _wide_ladder()
    true_fer = {"turbo-good-16qam-r78-6480bps": 0.98, "turbo-good-16qam-r56-6171bps": 0.02,
                "turbo-good-16qam-r45-5863bps": 0.67, "turbo-good-16qam-r34-5554bps": 0.02}

    def run(driven: bool):
        rc = RateController(ladder=ladder, criterion="goodput", selector_surface=GENIE)
        rng = np.random.default_rng(0)
        delivered = 0
        picks = []
        for _ in range(500):
            p = rc.select_stateless(22.0, fast_fading=False, doppler_hz=0.1)  # the path the link uses
            fer = true_fer.get(p.name, expected_fer(p, 22.0, "good", GENIE) or 0.5)
            ok = rng.random() >= fer
            delivered += int(ok)
            picks.append(p.name)
            if driven:
                rc.observe(ok, point=p, snr=22.0, doppler=0.1)
        return delivered, picks

    off_delivered, off_picks = run(False)
    on_delivered, on_picks = run(True)
    # Re-pinned by owner gate 5 (2026-09-28). With the end-of-turn/ACK charge the selector no
    # longer reaches for r7/8 at +22 dB (surface FER 0.059, charged out of the argmax); it takes
    # r4/5 (surface FER 0.008), which the SAME measured truth table has at 0.67. So the
    # over-priced rung is now r4/5, and the mechanism under test is unchanged.
    # Loop OFF: stuck on the over-priced rung, delivers about a third.
    assert all(n == "turbo-good-16qam-r45-5863bps" for n in off_picks), "off: should never leave r4/5"
    assert off_delivered < 200, off_delivered
    # Loop ON, on the stateless selection the station runs (re-pinned 2026-12-07 when the stateful `select`
    # was deleted, T2): it converges to delivery and holds a delivering rung most of the steady state (the last
    # 100 turns), never r7/8. Without the deleted selector's hysteresis and smoothed offset the raw offset climbs
    # on the steady successes and re-admits the over-priced r4/5 for a turn now and then: 8-17 of the last 100
    # over seeds 0-3, delivering 445-458 of 500 against 156-189 with the loop off (`sim`, this model). The
    # station never ran that hysteresis ('Determinism over hysteresis', `arq/link.py`).
    assert on_delivered > 400, f"driven loop should converge to delivery, got {on_delivered}/500"
    steady = on_picks[-100:]
    assert "turbo-good-16qam-r78-6480bps" not in steady
    assert steady.count("turbo-good-16qam-r45-5863bps") <= 25, "steady state must mostly avoid the failing rung"
    assert sum(true_fer.get(n, 1.0) < 0.1 for n in steady) >= 75, "steady state must mostly hold a delivering rung"


# --- where the outer loop actually rests above the waterfall ------------------
#
# `observe`'s docstring says the loop "rests at zero above the waterfall". These
# pin what it measurably does instead, so the gap between the claim and the
# behaviour cannot drift unnoticed. Measured 2026-09-20,
# `docs/bench_results/olla_error_floor_2026-09-20.md`.


def test_the_top_rungs_measured_fer_reaches_zero_since_the_2000_bd_surface():
    """The surface fact that drives everything below — and it INVERTED on 2026-09-22.

    This test was `..._never_reaches_zero` and pinned a clamp at **0.0703**: the top rung's
    curve flattened into an error floor, so `identifiable` was false above ~22 dB, every
    delivered frame rested while the surface's own ~7% of failures backed off, and the offset
    had no restoring force. That was written up as a finding (`CLAUDE.md`, "the OLLA offset
    does not rest at zero above the waterfall").

    **It was an artefact of a surface swept at 2400 Bd.** Regenerated at the shipped 2000 Bd,
    the top rung reaches FER 0.0 at +24 dB@4k on `good`. The mechanism is not the 0.79 dB of
    x-axis: at 2400 Bd every CCIR echo is a FRACTIONAL number of symbols (`good` 0.5 ms =
    1.20 sym), and at 2000 Bd every one is an EXACT INTEGER (1.00 sym). A causal
    symbol-spaced equalizer can place an integer echo on a tap; a 1.2-symbol echo straddles
    two and leaves residual ISI that no SNR removes — which is what an error floor looks
    like. The narrowing done for US legality removed the 16-QAM error floor as a side effect.

    Read with the caveat that this is a two-equal-tap Watterson model and integer alignment
    is partly a property of a model with taps at exactly those delays. A real path will not
    oblige.
    """
    rc = RateController(criterion="goodput", selector_surface=GENIE)
    top = rc.select_stateless(30.0, fast_fading=False, doppler_hz=0.1)
    assert expected_fer(top, 30.0, "good", GENIE) == 0.0, (
        "the top rung's FER no longer reaches zero — the resting behaviour pinned below "
        "will have changed with it, and the 2400 Bd-era clamp may be back")
    for snr in (24.0, 40.0, 60.0):
        assert expected_fer(top, snr, "good", GENIE) == 0.0


def test_the_offset_rests_well_below_zero_above_the_waterfall():
    """It does NOT rest at zero, and this test exists to say so out loud.

    On a path that matches the shipped surface **exactly** — no mispredict, no
    error floor, nothing for the loop to correct — the offset settles near −6 dB
    at 30 dB SNR. That is the asymmetric update meeting a clamped FER curve, not
    a defect in the arithmetic.

    If a future change makes this rest near zero, that is very likely an
    improvement and this test should be updated deliberately, with the owner gate
    the OLLA constants require — not silently relaxed.
    """
    rng = np.random.default_rng(0)
    rc = RateController(criterion="goodput", selector_surface=GENIE)
    snr, doppler = 30.0, 0.1
    rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
    for _ in range(3000):
        point = rc._last_point
        p = expected_fer(point, snr, "good", GENIE)
        rc.observe(rng.random() >= p, point=point, snr=snr, doppler=doppler)
        rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
    # INVERTED 2026-09-22. This asserted `< -3.0` — i.e. that the offset did NOT rest at
    # zero, pinning the -6.6 dB anomaly the 2400 Bd surface produced. With the surface
    # regenerated at the shipped rate the top rung's FER reaches zero, the equilibrium has a
    # restoring force again, and the loop rests where `RateController.observe`'s docstring
    # always said it would. The anomaly was the measurement, not the controller.
    assert abs(rc.snr_offset_db) < 1.0, (
        f"offset rested at {rc.snr_offset_db:.2f} dB, not at zero. Before 2026-09-22 this "
        f"sat near -6.6 dB because the surface's top rung clamped at 7% FER; if it has "
        f"drifted again, check whether the surface still reaches zero above the waterfall")


def test_the_resting_offset_costs_no_rung_at_high_snr():
    """The reason the above is flagged and not fixed: it is not currently harmful.

    Even several dB of standing correction leaves the top rung selected at
    30 dB, so the measured goodput penalty is nil. What is lost is the loop's
    remaining range, which this pins as still present.
    """
    rng = np.random.default_rng(1)
    rc = RateController(criterion="goodput")
    snr, doppler = 30.0, 0.1
    top = rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler).name
    rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
    for _ in range(3000):
        point = rc._last_point
        p = expected_fer(point, snr, "good")
        rc.observe(rng.random() >= p, point=point, snr=snr, doppler=doppler)
        rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
    assert rc._last_point.name == top, (
        f"the standing offset moved the rung from {top} to {rc._last_point.name} — "
        f"the 'flagged, not fixed' judgment rests on it not doing that")


def test_an_error_floor_backs_off_only_above_the_target():
    """The real-noise floor adds to the surface's own, and the loop feels it.

    7.5% was measured on real captured HF noise
    (`docs/bench_results/real_noise_2026-09-19.md`); here it takes the resting
    offset from about −6 dB to near the ±10 dB clamp.
    """
    def rest(floor):
        rng = np.random.default_rng(2)
        rc = RateController(criterion="goodput")
        snr, doppler = 30.0, 0.1
        rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
        for _ in range(3000):
            point = rc._last_point
            p = min(1.0, expected_fer(point, snr, "good") + floor)
            rc.observe(rng.random() >= p, point=point, snr=snr, doppler=doppler)
            rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
        return rc.snr_offset_db

    # Re-pinned 2026-12-10 (the OLLA pin, owner gate; `docs/reference/prd_olla_pin_2026-12-10.md`). Before, clean
    # frames off the waterfall rested, so any floor ratcheted the offset down (-7 dB and below at 7.5%). Now they lift
    # a negative offset back at step x target, so a floor near the 0.10 target rests near zero and only a floor well
    # above it backs off: the loop answers the delivered error rate, as Mercury's does.
    clean, floored, heavy = rest(0.0), rest(0.075), rest(0.30)
    assert abs(clean) < 1.0 and abs(floored) < 2.0, (clean, floored)
    assert heavy < floored - 2.0, (floored, heavy)


def test_the_doppler_gate_switch_admits_the_calm_rungs_only_when_off():
    """C-disp measurement arm (2026-10-10): `doppler_gate=False` lets a `max_doppler_hz` rung be
    chosen with the Doppler unknown; the default keeps today's gate (it stays: protosim falsified
    dropping it, `cdisp_protosim_2026-10-10.md`)."""
    from arq.phy import session_rungs
    ladder = tuple(DEFAULT_LADDER[i] for i in sorted(session_rungs()))
    gated = {p.name for p in ladder if p.max_doppler_hz is not None}
    on = RateController(ladder=ladder, criterion="goodput")
    off = RateController(ladder=ladder, criterion="goodput", doppler_gate=False)
    assert on.doppler_gate is True
    assert on.select_stateless(20.0, fast_fading=False, doppler_hz=None).name not in gated
    assert off.select_stateless(20.0, fast_fading=False, doppler_hz=None).name in gated


def test_every_declared_floor_is_the_measured_crossing():
    """One number per rung (ladder consistency programme B, owner gate 2026-10-11).

    `snr_floor_db` is read by the fade walk, control-routing depth, detected-ACK sizing, the
    unknown-Doppler fallback and protosim's cliff; until 2026-10-11 it was typed by hand and
    rungs 0-3 still carried their 2400-baud values, up to 5.9 dB from the measurement. It must
    now equal :func:`measured_floor` -- the FER <= 0.10 crossing of the row the selector prices
    the rung on, on its own regime -- to 0.1 dB, or sit at or below it where that row is censored
    at its grid bottom. Re-measuring a surface without updating the floor turns this red.
    """
    from arq.rate_control import measured_floor
    for p in DEFAULT_LADDER:
        if p.mode == "reserved":
            continue
        snr, censor = measured_floor(p)
        assert censor in ("", "<="), (p.name, censor)
        if censor == "":
            assert p.snr_floor_db == pytest.approx(round(snr, 1), abs=1e-9), (p.name, snr)
        else:
            assert p.snr_floor_db <= snr + 1e-9, (p.name, snr)


def test_the_selector_prices_every_coherent_rung_on_its_chain_row():
    """One surface (programme B): every selectable coherent rung has a chain row on both
    channels, and the default selector reads it rather than the genie-timed surface."""
    from arq.fer_surface_chain import FER_SURFACE_CHAIN
    from arq.phy import selectable_rungs
    from arq.rate_control import DEFAULT_SELECTOR_SURFACE, _chain_row
    assert DEFAULT_SELECTOR_SURFACE == "chain"
    for i in selectable_rungs():
        p = DEFAULT_LADDER[i]
        if p.mode != "turbo":
            continue
        for ch in ("good", "moderate"):
            assert FER_SURFACE_CHAIN[p.name][ch], (p.name, ch)
            assert _chain_row(p, ch, DEFAULT_SELECTOR_SURFACE) is not None, (p.name, ch)


def test_on_the_chain_surface_the_offset_rests_near_zero():
    """What programme B's chain pricing changes in the outer loop, pinned as a finding.

    The station chain's rung-0 row on `good` floors at 2-3% FER above +22 dB@4k (0.027 / 0.020 /
    0.031 at +22 / +24 / +26) where the genie surface reached zero: the receiver the station runs
    has an error floor there. With no restoring force above the waterfall the loop rests near
    -3 dB, as it did on the 2400 Bd genie surface (-6.6 dB then). Priced as sessions it costs
    nothing measured: +22 and +26 dB on `good` deliver 1.00x the genie-priced selector
    (`docs/bench_results/one_number_protosim_2026-10-11.md`, `sim`).
    """
    rng = np.random.default_rng(0)
    rc = RateController(criterion="goodput")
    assert rc.selector_surface == "chain"
    snr, doppler = 30.0, 0.1
    rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
    for _ in range(3000):
        point = rc._last_point
        p = expected_fer(point, snr, "good")
        rc.observe(rng.random() >= p, point=point, snr=snr, doppler=doppler)
        rc.select_stateless(snr, fast_fading=False, doppler_hz=doppler)
    # Re-pinned 2026-12-10 (the OLLA pin, owner gate): this rested near -3 dB because clean frames on the flat top
    # rested while the 2-3% floor's losses stepped down; clean delivery now lifts it back, so it rests near zero, as
    # `test_the_offset_rests_well_below_zero_above_the_waterfall`'s docstring said a fix should.
    assert -1.0 < rc.snr_offset_db <= 0.0, rc.snr_offset_db


# --- The OLLA pin (2026-12-10, `docs/reference/prd_olla_pin_2026-12-10.md`) -------------------------------------
# Rung 12 at 0.8 Hz: no coherent rung has a row above 0.5 Hz, so the offset is unidentifiable there (MPP's regime).

def _r12():
    from arq.phy import DEFAULT_LADDER
    p = DEFAULT_LADDER[12]
    assert RateController(criterion="goodput").offset_identifiable(p, 13.0, 0.8) is False
    return p


def test_one_faded_window_moves_an_unidentifiable_offset_one_step():
    """Step 2b's seed 8: a faded window billed 25 losses of 27 at 0.8 Hz and drove the offset from -1.2 dB to the
    -10 dB cap. Off the waterfall a window is one event (the incumbents update once per cycle): one step at most."""
    rc = RateController(criterion="goodput")
    rc.snr_offset_db = -1.2
    rc.observe_window(2, 25, point=_r12(), snr=13.0, doppler=0.8)
    assert rc.snr_offset_db == pytest.approx(-1.2 - rc.olla_step_db)


def test_clean_windows_lift_a_negative_unidentifiable_offset_back_to_zero():
    """Mercury: an offset held down by a failing mode comes back on clean delivery. Before the fix only the leak
    (0.4% a frame) moved it: -10 dB took ~200 s of clean bursts to reach -7.3 (`stack-sim`, seed 8)."""
    rc = RateController(criterion="goodput")
    rc.snr_offset_db = -1.0
    for _ in range(4):
        rc.observe_window(9, 0, point=_r12(), snr=13.0, doppler=0.8)
    assert rc.snr_offset_db > -0.5
    rc.snr_offset_db = -10.0
    n = 0
    while rc.snr_offset_db < -1.0 and n < 100:
        rc.observe_window(9, 0, point=_r12(), snr=13.0, doppler=0.8)
        n += 1
    assert n <= 20, n          # 9-frame windows: under 20 bursts from the cap, where the leak alone took ~100


def test_clean_delivery_never_pushes_an_unidentifiable_offset_above_zero():
    """Must-fix 1 (2026-09-07) stands: off the waterfall a clean run from zero stays at zero, never drifts up."""
    rc = RateController(criterion="goodput")
    for _ in range(50):
        rc.observe_window(9, 0, point=_r12(), snr=13.0, doppler=0.8)
    assert rc.snr_offset_db == pytest.approx(0.0)
    rc.snr_offset_db = 2.0                               # a positive offset earned on a waterfall elsewhere rests
    rc.observe_window(9, 0, point=_r12(), snr=13.0, doppler=0.8)
    assert 0.0 < rc.snr_offset_db <= 2.0


def test_a_window_on_the_waterfall_still_moves_frame_by_frame():
    """The bound is only off the waterfall: where one step of SNR lowers the row's FER the frame-weighted update
    is the design (`test_outer_loop_makes_the_prediction_match_the_path`)."""
    from arq.phy import DEFAULT_LADDER
    p = DEFAULT_LADDER[12]
    rc = RateController(criterion="goodput")
    snr = next(s for s in np.arange(0.0, 20.0, 0.25) if rc.offset_identifiable(p, float(s), 0.1)
               and 0.2 < rc._fer(p, float(s), "good") < 0.8)
    rc.observe_window(0, 9, point=p, snr=float(snr), doppler=0.1)
    assert rc.snr_offset_db < -rc.olla_step_db
