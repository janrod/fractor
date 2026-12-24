"""Tests for the pedestal audit — and the model-vs-emitter assertions it makes possible.

The load-bearing ones are the cross-asserts against emitted samples. An airtime instrument
whose numbers came from :class:`~arq.airtime.CostModel` could not see a gap *in* CostModel,
and a gap in CostModel is exactly what this audit found: the station emits 0.40833 s of keyed
silence and pulse-shaping runout per key-down that the model charges nothing for. That is the
same failure mode as the one ``test_cost_model_burst_structure_matches_what_the_phy_transmits``
was written after — two codebases describing one system with no test between them — and it
survived that test because the test compares against :class:`~modem.otalink.OTALink`, which
emits no brackets, rather than against :class:`~arq.phy.RungLink`, which is what the station
keys through.

Numbers here are asserted against closed forms or emitted sample counts, never against
"whatever it printed last time" (``CLAUDE.md``: a plausible-but-wrong result is the worst
outcome).
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.airtime import CostModel
from arq.frame import FrameType
from arq.pedestal_audit import (
    COMPONENTS,
    FRAME_OVERHEAD_BITS,
    KeyDown,
    Ledger,
    PricingOptions,
    anchor_types,
    audit_session,
    cost_model_gap_s,
    counterfactuals,
    cycle_ledger,
    price_keydown,
    rung_geometry,
)
from arq.phy import RungLink
from arq.rate_control import DEFAULT_LADDER
from modem.passband import SHIPPED_SYMBOL_RATE

# Rungs the audit is exercised on: the top coherent rung (k=1458), a mid one and the anchor.
# Not the whole ladder — building a coherent RungLink costs ~0.4-1.5 s and the geometry is a
# fixed structure in seconds, so three rungs across two block sizes pin it.
COHERENT = (0, 11, 3)


def _emitted_s(link: RungLink, n: int) -> float:
    """Seconds of audio ``transmit_burst`` really produces. The ground truth in this file."""
    return link.transmit_burst([np.zeros(link.k, dtype=int)] * n).size / float(link.fs)


# --------------------------------------------------------------------------- #
# Geometry is emitter truth
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("rate_idx", COHERENT)
@pytest.mark.parametrize("n", (1, 4, 16))
def test_geometry_reproduces_the_emitted_sample_count_exactly(rate_idx, n):
    """``RungGeometry`` must be the modulator's arithmetic, not a second one beside it."""
    link = RungLink(rate_idx)
    geo = rung_geometry(rate_idx)
    assert geo.burst_audio_s(n) == pytest.approx(_emitted_s(link, n), abs=1e-9)


@pytest.mark.parametrize("rate_idx", COHERENT)
@pytest.mark.parametrize("n", (1, 8))
def test_keydown_airtime_is_what_the_phy_puts_on_the_channel(rate_idx, n):
    """:meth:`arq.phy.RungLink.keydown_airtime_s` is the occupancy figure anything pricing
    airtime should call, so it must equal the emitted samples to the sample."""
    link = RungLink(rate_idx)
    assert link.keydown_airtime_s(n) == pytest.approx(_emitted_s(link, n), abs=1e-9)
    # ...and it is strictly more than the modulated span a receiver sizes its window from.
    assert link.keydown_airtime_s(n) > link.burst_airtime_s(n)


def test_shaping_runout_is_the_rrc_filter_flush_not_a_fudge():
    """Closed form: ``np.convolve`` returns ``n*sps + len(rrc) - 1`` samples and the RRC is
    ``2*span*sps + 1`` long, so the runout past the last symbol is ``2*span*sps`` samples."""
    link = RungLink(3)
    pm = link.ota.pm
    assert link.shaping_tail_s == pytest.approx(2 * pm.span * pm.sps / link.fs)
    # Emitted: exactly one frame period's worth of symbols plus preamble plus the runout.
    modulated = _emitted_s(link, 1) - (link.LEAD_SILENCE_S + link.TAIL_SILENCE_S)
    assert modulated == pytest.approx(link.burst_airtime_s(1) + link.shaping_tail_s, abs=1e-9)


# --------------------------------------------------------------------------- #
# The defect: CostModel does not charge what the station transmits
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("rate_idx", COHERENT)
@pytest.mark.parametrize("n", (1, 4, 16))
def test_cost_model_undercharges_every_keydown_by_exactly_the_bracket(rate_idx, n):
    """The drift, pinned as a number — measured against the PRE-D1 model on purpose.

    ``keydown_silence_s`` defaults to the bracket since the D1 gate (2026-09-22), so at the
    default this gap is the sub-symbol rounding alone (which
    :func:`test_charging_the_bracket_closes_the_gap_to_the_runout_alone` pins). What this
    test owns is the SIZE of the thing that was missing, and that is only visible against
    ``keydown_silence_s=0.0`` — so the zero is passed explicitly here rather than inherited
    from a default that has now moved. Pinning it still matters: it is the quantity every
    pre-2026-09-22 figure is optimistic by, and the one a caller re-pricing an old result
    has to set back to zero to reproduce it.

    ``CostModel.burst_s`` at that setting prices preamble + blocks. ``RungLink.transmit_burst``
    emits that plus 0.3 s of lead silence (also the receiver's noise-floor window), 0.1 s of tail and
    the RRC runout. That part is a fixed structure in seconds — the SAME on every coherent
    rung and independent of burst length — which is why it bites hardest on a short key-down
    (52.5 % of a single-frame rung-0 key-down; 8.7 % at rung 0, burst 16).

    On top of it sits a second, much smaller discrepancy that this test also pins rather than
    hides: ``block_s`` is ``k / info_bps``, which idealises a block to a fractional symbol
    count, while the modulator emits whole symbols. Under 1e-5 s per frame at every audited
    rung, and it can run either way — documented at
    :attr:`arq.phy.RungLink.burst_frame_period_s`, and asserted here so a change to either
    side shows up as a failure rather than as a drifting constant.
    """
    geo = rung_geometry(rate_idx)
    pre_d1 = CostModel(k=geo.k, keydown_silence_s=0.0)
    rounding = n * (geo.frame_period_s - pre_d1.block_s(geo.info_bps))
    # The idealisation stays SUB-SYMBOL. Expressed as a symbol period rather than the
    # 1e-5 s it used to be: that was a tight empirical fit at sps 20 (2400 Bd) and the
    # narrowing to 2000 Bd pushed the real value to 1.4e-5..4.7e-5 without anything being
    # wrong. The invariant is "under one symbol", and it is 25x inside it.
    one_symbol_s = 1.0 / SHIPPED_SYMBOL_RATE
    assert abs(rounding / n) < one_symbol_s
    gap = cost_model_gap_s(rate_idx, n, cost=pre_d1)
    assert gap == pytest.approx(CostModel.UNCHARGED_KEYDOWN_S + rounding, abs=1e-9)
    # And the same figure derived from the emitter's own geometry, so the CostModel
    # constant above and the PHY still check each other rather than agreeing by habit.
    link = RungLink(rate_idx)
    assert gap == pytest.approx(
        link.LEAD_SILENCE_S + link.TAIL_SILENCE_S + link.shaping_tail_s, abs=2 * one_symbol_s)


def test_the_gap_is_what_the_cost_model_itself_now_reports():
    """The model must state its own shortfall, so the two can never disagree silently.

    The two sides are not identical by construction and must not be asserted as if they
    were: ``uncharged_keydown_s`` is derived from the emitter's geometry while
    ``cost_model_gap_s`` measures real emitted samples, and they differ by the sub-symbol
    idealisation in ``block_s`` (``k / info_bps`` is a fractional symbol count; the
    modulator emits whole symbols). So the tolerance is ONE SYMBOL. It was ``1e-5`` s,
    which is a true bound only at sps 20 (2400 Bd) -- at the shipped 2000 Bd the residue is
    4.7e-5 s, still 10x inside a symbol.

    Asserted at BOTH settings of ``keydown_silence_s`` since the D1 gate (2026-09-22), so
    the property stays load-bearing rather than becoming a vacuous ``0 == 0`` at the new
    default: a model that charges the bracket must report no shortfall, and one that does
    not must report the whole bracket.
    """
    for silence in (0.0, CostModel.UNCHARGED_KEYDOWN_S):
        cost = CostModel(keydown_silence_s=silence)
        assert cost.uncharged_keydown_s == pytest.approx(
            cost_model_gap_s(3, 1, cost=cost), abs=1.0 / SHIPPED_SYMBOL_RATE)
    assert CostModel(keydown_silence_s=0.0).uncharged_keydown_s > 0.4
    assert CostModel().uncharged_keydown_s == 0.0        # the shipped default is honest now


@pytest.mark.parametrize("rate_idx", COHERENT)
def test_charging_the_bracket_closes_the_gap_to_the_runout_alone(rate_idx):
    """``keydown_silence_s`` is the switch that makes the model match the emitter.

    Setting it to the PHY's own bracket leaves only the RRC runout — a real 0.0083 s of
    emitted energy, two orders below the silence, and the reason the field is named for the
    silence rather than for the whole gap.
    """
    link = RungLink(rate_idx)
    geo = rung_geometry(rate_idx)
    cost = CostModel(k=link.k, keydown_silence_s=link.LEAD_SILENCE_S + link.TAIL_SILENCE_S)
    rounding = 4 * (geo.frame_period_s - cost.block_s(geo.info_bps))
    residual = _emitted_s(link, 4) - cost.burst_s(rate_idx, 4)
    assert residual == pytest.approx(link.shaping_tail_s + rounding, abs=1e-9)
    # `rounding` is the sub-symbol idealisation, so the residual sits within a symbol of
    # the runout. Was `abs=1e-4`, a value only true at sps 20.
    assert residual == pytest.approx(link.shaping_tail_s, abs=1.0 / SHIPPED_SYMBOL_RATE)


def test_the_shipped_default_charges_the_bracket_the_phy_emits():
    """D1, owner gate 2026-09-22: the default is the PHY's own bracket, not zero.

    It was ``0.0`` from 2026-09-21 (instrument only, default inert) until the gate's
    measurement came back — ``scripts/run_d1_bracket_repricing.py``, three arms paired on
    32 seeds over 156 (burst, channel, SNR) points: the bracketed model never selected a
    worse rung and selected a 1.11-1.45x better one at the 5 points where the two arms
    differ (burst 4/8/32 near a crossover). At the shipped
    ``RateController.burst_frames`` = 16 the two arms pick identically at every point in
    +2...+26 dB@4k on both channels, so the DEPLOYED selector's behaviour is unchanged and
    what moved is the pricing being honest.

    Asserted against the emitter, never against a literal: the default must equal what
    ``RungLink`` brackets a key-down with, so a geometry change moves both together.
    """
    link = RungLink(3)
    assert CostModel().keydown_silence_s == pytest.approx(
        link.LEAD_SILENCE_S + link.TAIL_SILENCE_S + link.shaping_tail_s, abs=1e-12)
    for n in (1, 8, 16):
        # Rung 3's rate comes FROM the ladder. It was written here as 803.3 -- the
        # 2400-baud figure -- and the narrowing made it 669.4 without this line noticing.
        cost = CostModel()
        assert cost.burst_s(3, n) == pytest.approx(
            cost.keydown_silence_s + cost.preamble_s
            + n * cost.block_s(DEFAULT_LADDER[3].info_bps))
        # ...and the bracket is charged ONCE per key-down, not once per frame, which is the
        # whole reason `arq.phy.rung_airtime_s` (a per-FRAME quantity) still prices at zero.
        assert (cost.burst_s(3, n) - CostModel(keydown_silence_s=0.0).burst_s(3, n)
                == pytest.approx(cost.keydown_silence_s))


# --------------------------------------------------------------------------- #
# The ledger is an exact partition
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("rate_idx", COHERENT)
@pytest.mark.parametrize("n", (1, 4, 16))
def test_ledger_components_sum_to_the_emitted_keydown_plus_its_turnaround(rate_idx, n):
    """Six disjoint slices, and their sum is channel occupancy — not an approximation."""
    link = RungLink(rate_idx)
    geo = rung_geometry(rate_idx)
    kd = KeyDown(rate_idx=rate_idx, frames=n,
                 payload_bits=n * (geo.k - FRAME_OVERHEAD_BITS), all_control=False)
    led = price_keydown(kd, PricingOptions())
    assert led.total_s == pytest.approx(_emitted_s(link, n) + 0.5, abs=1e-9)
    assert led.turnaround_s == pytest.approx(0.5)
    # First key-down of a session follows no direction change.
    assert price_keydown(kd, PricingOptions(), first=True).turnaround_s == 0.0


@pytest.mark.parametrize("n", (1, 7, 16))
def test_block_seconds_are_split_by_bits_and_every_bit_is_accounted(n):
    """payload + header/CRC + pad must be exactly ``n * k`` bits, hence exactly n blocks."""
    geo = rung_geometry(0)
    payload_bits = 3 * 8            # a short frame: most of the block is pad
    kd = KeyDown(rate_idx=0, frames=n, payload_bits=payload_bits, all_control=False)
    led = price_keydown(kd, PricingOptions())
    block_seconds = led.payload_s + led.header_crc_s + led.pad_s
    assert block_seconds == pytest.approx(n * geo.frame_period_s, abs=1e-12)
    per_bit = geo.frame_period_s / geo.k
    assert led.header_crc_s == pytest.approx(n * FRAME_OVERHEAD_BITS * per_bit)
    assert led.pad_s == pytest.approx(
        (n * geo.k - n * FRAME_OVERHEAD_BITS - payload_bits) * per_bit)


def test_shares_sum_to_one_and_pedestal_is_the_complement_of_payload():
    led = cycle_ledger(0, 16)
    assert sum(led.shares.values()) == pytest.approx(1.0)
    assert led.pedestal_share == pytest.approx(1.0 - led.share("payload"))
    assert set(led.shares) == set(COMPONENTS)


def test_empty_ledger_is_safe_to_divide_by():
    assert Ledger().total_s == 0.0
    assert Ledger().delivered_bps == 0.0
    assert Ledger().share("payload") == 0.0


# --------------------------------------------------------------------------- #
# Counterfactual pricing: direction and magnitude
# --------------------------------------------------------------------------- #

def test_bursting_really_is_one_acquisition_and_the_saving_is_n_minus_one_preambles():
    """Suspected cost #2, settled against the emitter: acquisition IS amortised per key-down.

    The emitted sample count for n frames grows by exactly one frame period per frame, so a
    16-frame rung-0 burst carries ONE preamble, not 16. The per-frame counterfactual is what
    it would cost if it did not.
    """
    link, geo = RungLink(0), rung_geometry(0)
    for n in (2, 8, 16):
        saved = n * _emitted_s(link, 1) - _emitted_s(link, n)
        assert saved == pytest.approx(
            (n - 1) * (geo.preamble_s + geo.silence_s + geo.shaping_tail_s), abs=1e-9)
    per_frame = cycle_ledger(0, 16, PricingOptions(preamble_per_frame=True))
    assert per_frame.total_s > cycle_ledger(0, 16).total_s
    # 15 extra preambles on a 6.49 s cycle: the burst structure is worth ~20% at this point.
    assert per_frame.total_s - cycle_ledger(0, 16).total_s == pytest.approx(
        15 * geo.preamble_s, abs=1e-9)


def test_dropping_the_keying_silence_is_worth_more_on_a_short_key_down():
    """Suspected cost #3, priced. The bracket is fixed seconds, so its share falls as the
    burst grows — the reason it must never be quoted without a burst size."""
    short = cycle_ledger(0, 1)
    long = cycle_ledger(0, 32)
    # The claim is the RATIO, not either level: the bracket is fixed seconds, so its share
    # falls as the burst grows. The absolute floor was 0.30, which the narrowing to 2000 Bd
    # broke by lengthening rung 0's frame (0.263 -> 0.315 s) and so shrinking the bracket's
    # share to 0.296 -- the finding unchanged, the magic number stale.
    assert short.share("silence") > 3 * long.share("silence")
    assert short.share("silence") > 0.25        # rung 0, burst 1
    assert long.share("silence") < 0.10         # rung 0, burst 32
    for n in (1, 32):
        base, quiet = cycle_ledger(0, n), cycle_ledger(0, n, PricingOptions(charge_silence=False))
        # Two key-downs per cycle, so exactly two brackets come off.
        assert base.total_s - quiet.total_s == pytest.approx(2 * rung_geometry(0).silence_s)
        assert quiet.delivered_bps > base.delivered_bps


# --------------------------------------------------------------------------- #
# The routing rule the pricing depends on
# --------------------------------------------------------------------------- #

def test_keepalive_is_not_anchor_class_so_a_steady_state_ack_is_not_priced_at_the_anchor():
    """If this flips, every session figure in the audit is wrong by an anchor block per turn."""
    types = anchor_types()
    assert FrameType.KEEPALIVE not in types
    assert {FrameType.ACK, FrameType.CONNECT, FrameType.DISCONNECT} <= set(types)
    # ...and the pricing honours it: an un-anchored control key-down stays at its own rung.
    kd = KeyDown(rate_idx=0, frames=1, payload_bits=0, all_control=True, anchored=False)
    opts = PricingOptions(anchor_rung=3)
    assert price_keydown(kd, opts).total_s == pytest.approx(
        price_keydown(kd, PricingOptions()).total_s)
    anchored = KeyDown(rate_idx=0, frames=1, payload_bits=0, all_control=True, anchored=True)
    assert price_keydown(anchored, opts).total_s > price_keydown(anchored,
                                                                 PricingOptions()).total_s


# --------------------------------------------------------------------------- #
# Session audit
# --------------------------------------------------------------------------- #

def _payload(n: int, seed: int = 7) -> bytes:
    return bytes(np.random.default_rng(seed).integers(32, 127, n).tolist())


def test_a_clean_session_delivers_bit_exact_and_the_ledger_covers_every_keydown():
    audit = audit_session(_payload(3600), rate_idx=0, fer=0.0, seed=3)
    assert audit.bit_exact and audit.clean_close
    assert audit.delivered_bytes == 3600
    led = audit.ledger(PricingOptions(anchor_rung=3))
    assert led.keydowns == len(audit.keydowns)
    assert led.frames == audit.frames_on_air
    assert led.total_s > 0 and led.delivered_bps > 0
    # A 3.6 kB transfer is mostly pedestal at rung 0: the handshake is four anchored
    # key-downs of almost pure padding against one data burst.
    assert 0.5 < led.pedestal_share < 0.85


def test_counterfactuals_move_delivered_bps_in_the_direction_each_one_claims():
    audit = audit_session(_payload(3600), rate_idx=0, fer=0.10, seed=3)
    cf = counterfactuals(audit, PricingOptions(anchor_rung=3))
    base = cf["as built"].delivered_bps
    assert cf["no keying silence"].delivered_bps > base
    assert cf["no turnaround (RESULTS convention)"].delivered_bps > base
    assert cf["acquisition per frame"].delivered_bps < base
    # The published delivered-goodput convention charges keyed audio only, so a figure quoted
    # under it is optimistic against a half-duplex link by the turnaround share.
    assert cf["no turnaround (RESULTS convention)"].total_s < cf["as built"].total_s


def test_repeats_are_bit_identical_except_for_the_burst_shape_fields():
    """Suspected cost #4, and M8 already fixed most of it.

    ``snr_q``/the command/``ack_seq`` — the fields ``CLAUDE.md`` names as the reason Chase
    is inert — are frozen by the M8 frame cache and must NEVER appear as the reason a repeat
    differs. What does still appear is ``burst_len`` (frame v4 §2.4, added after M8) and the
    position flags, because a retry burst is usually a different size than the original and
    the cache guard refuses a stale announced count. That is a real residual, and naming it
    exactly is the difference between a fix and a guess.
    """
    moved = set()
    verbatim = repeats = 0
    for seed in (1, 2, 3, 4):
        audit = audit_session(_payload(3600), rate_idx=0, fer=0.25, seed=seed)
        repeats += audit.repeats
        verbatim += audit.verbatim_repeats
        for fields in audit.repeat_diffs:
            moved.update(fields)
    assert repeats > 20, "the loss rate must actually produce repeats for this to mean anything"
    assert verbatim > 0, "M8's verbatim replay must engage at all"
    assert not moved & {"snr_q", "cmd_rung", "ack_seq", "seq", "session_id", "rate_idx"}, (
        f"a repeat moved a field M8 is supposed to freeze: {sorted(moved)}")
    assert moved <= {"burst_len", "more_queued", "more_fragments", "end_of_turn",
                     "stream_complete"}


def test_the_audit_is_deterministic_for_a_seed():
    """A sweep that cannot be reproduced is not a measurement."""
    a = audit_session(_payload(1000), rate_idx=3, fer=0.2, seed=11)
    b = audit_session(_payload(1000), rate_idx=3, fer=0.2, seed=11)
    assert [(k.frames, k.payload_bits, k.anchored) for k in a.keydowns] == \
           [(k.frames, k.payload_bits, k.anchored) for k in b.keydowns]
    assert a.ledger().total_s == pytest.approx(b.ledger().total_s)


def test_every_reported_figure_carries_its_operating_point():
    """``CLAUDE.md``: no ratio without its operating point — enforced, not merely intended."""
    audit = audit_session(_payload(600), rate_idx=3, fer=0.1, seed=2)
    ctx = audit.context
    for token in ("rung 3", "600 B", "FER 0.10", "seed 2", "burst"):
        assert token in ctx
    assert ctx in audit.ledger().describe(ctx)
