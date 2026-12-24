"""Tests for the two-station ARQ testbed."""

from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.rate_control import DEFAULT_LADDER
from arq.two_station_sim import CostModel, StatChannel

MSG = b"CQ CQ de FRACTOR " * 8  # ~136 bytes -> multiple frames


# --------------------------------------------------------------------------- #
# Airtime cost model (docs/reference/prd_turn_protocol.md M1)
# --------------------------------------------------------------------------- #

def _idx(name):
    return next(i for i, p in enumerate(DEFAULT_LADDER) if p.name == name)


def test_preamble_cost_is_the_measured_acquisition_preamble():
    """The preamble charge is the OTALink acquisition preamble, closed-form.

    ``OTALinkConfig(ls=16, m=16)`` prepends ls*m = 256 symbols at the passband's
    samples/symbol on a 48 kHz passband: 24 sps at the shipped 2000 Bd, so 0.1280 s
    (20 sps and 0.1067 s at the 2400 Bd retired 2026-09-21; measured directly then, by
    transmitting with and without the preamble). It is a fixed STRUCTURE — rung-independent —
    but not a fixed number of SECONDS across symbol rates, which is why this asserts the
    geometry rather than a literal. The literal followed the geometry here for years and
    silently stopped tracking it the moment the baud moved.
    """
    from modem.otalink import OTALinkConfig
    from modem.passband import PassbandModem

    cfg, pm = OTALinkConfig(), PassbandModem()
    assert (cfg.ls, cfg.m, pm.sps) == (16, 16, 24), "the acquisition geometry moved"
    assert CostModel().preamble_s == pytest.approx(cfg.ls * cfg.m * pm.sps / pm.audio_fs)
    assert CostModel().preamble_s == pytest.approx(0.1280, abs=1e-4)


def test_cost_model_reproduces_measured_onair_time():
    """Fed a waveform's own rate, the model must reproduce its measured on-air time.

    Reference measurement: the field waveform (E2 coherent BPSK r1/2, ``TurboLink``
    through ``OTALink(ls=16, m=16)``) puts **1.5083 s** on air for one k=972 block,
    of which 1.4017 s is the turbo stream (972 / 1.4017 = 693.5 bps) and 0.1067 s the
    acquisition preamble. If this identity drifts, the goodput numbers are wrong.

    That measurement was taken at **2400 baud**, and both of its terms scale with the
    symbol rate, so the identity is checked at the geometry it was measured at (0.1067 s
    preamble, 693.5 bps) and then again at the shipped 2000 Bd, where the same waveform is
    693.5 x 2000/2400 = 577.9 bps behind a 0.1280 s preamble. The model has to reproduce
    both from the same arithmetic; a model that only reproduced one would be fitting a
    number rather than describing a burst.
    """
    cost = CostModel()
    traced = CostModel(preamble_s=256 * 20 / 48000.0)        # the 2400-baud geometry
    field_waveform_bps = 693.5
    assert traced.preamble_s + traced.k / field_waveform_bps == pytest.approx(1.5083, abs=0.002)
    narrowed_bps = field_waveform_bps * 2000.0 / 2400.0
    assert cost.preamble_s + cost.k / narrowed_bps == pytest.approx(1.8100, abs=0.002)


def test_ladder_bpsk_rung_is_not_the_field_waveform():
    """Guard a known framing gap, so it is not mistaken for a cost-model error.

    The ladder's ``turbo-bpsk-803bps`` is the *QAM-turbo* framing (803.3 bps at the 2400 Bd
    it was named at, 669.4 at the shipped 2000); the deployed field station runs
    ``TurboLink``, whose data-only rate is 693.5 bps at 2400 and 577.9 at 2000 —
    ~14% slower for nominally the same BPSK r1/2. Two different implementations, not
    a bug in either, but it means sim goodput on this rung reads ~14% optimistic
    against the waveform that actually flew. Flagged in docs/reference/prd_turn_protocol.md.

    The GAP is what this guards, and it is a framing ratio, so it survives the symbol rate
    untouched. Both sides are compared at the same baud: comparing the narrowed ladder rung
    (669.4) against the un-narrowed field figure (693.5) would invert the sign of a gap that
    has not moved. The rung's NAME still carries its 2400-baud bps; renaming the ladder is a
    separate change from rescaling it.
    """
    ladder_bps = DEFAULT_LADDER[_idx("turbo-bpsk-803bps")].info_bps
    assert ladder_bps == pytest.approx(669.4)                     # 803.3 at 2400 Bd
    field_bps = 693.5 * 2000.0 / 2400.0                           # the field waveform, same baud
    assert ladder_bps > field_bps                                 # the field waveform is slower
    assert ladder_bps / field_bps == pytest.approx(803.3 / 693.5, rel=1e-3)   # the gap is a ratio


def test_ack_and_full_data_frame_cost_the_same_air():
    """A bare ACK occupies a whole PHY block, exactly like a full DATA frame.

    This is the defect the old model got wrong (it billed an ACK at its own 72 bits,
    ~17x cheap). The root fact is that the ARQ layer zero-pads every frame to k bits.
    """
    k = 972
    ack = Frame(type=FrameType.ACK, ack_seq=3)
    data = Frame(type=FrameType.DATA, payload=b"x" * Frame.max_payload_bytes(k))
    assert ack.frame_bits < data.frame_bits          # different frames...
    assert ack.to_bits(k).size == data.to_bits(k).size == k   # ...identical on air
    # ...so the cost model must be payload-independent: it keys off the rung alone.
    cost = CostModel()
    assert cost.transmission_s(_idx("turbo-bpsk-803bps")) > 0


def test_collision_never_decodes_however_strong_the_signal():
    """Two stations keyed at once lose both frames — half-duplex has no carrier sense."""
    ch = StatChannel(snr_ab=60.0, snr_ba=60.0, fast_fading=True, seed=1)
    f = Frame(type=FrameType.DATA, payload=b"hi")
    idx = _idx("robust-crawl-establish")
    clear, _, _ = ch.deliver(f, idx, a_to_b=True, collided=False)
    hit, _, _ = ch.deliver(f, idx, a_to_b=True, collided=True)
    assert clear is not None   # a 60 dB path decodes...
    assert hit is None         # ...unless the far end was transmitting


def test_fading_is_time_correlated_within_a_burst():
    """Frames close together must share a fade; far apart must not.

    Without this the channel draws every frame independently, which silently assumes an
    infinitely fast path — a burst could never fade as a unit, and any question about burst
    length would be unanswerable by construction.
    """
    def lag1(x):
        x = np.asarray(x)
        return float(np.corrcoef(x[:-1], x[1:])[0, 1])

    n = 4000
    near = StatChannel(snr_ab=10.0, snr_ba=10.0, fast_fading=False,
                       fade_depth_db=6.0, seed=1)
    far = StatChannel(snr_ab=10.0, snr_ba=10.0, fast_fading=False,
                      fade_depth_db=6.0, seed=1)
    dop = 0.5                                     # Tc = 2 s
    within = [near._advance_fade(True, dop, 0.35) for _ in range(n)]
    across = [far._advance_fade(True, dop, 100.0) for _ in range(n)]
    assert lag1(within) == pytest.approx(np.exp(-0.35 / 2.0), abs=0.05)
    assert abs(lag1(across)) < 0.05
    assert np.std(within) == pytest.approx(6.0, rel=0.1)


def test_zero_fade_depth_is_the_old_memoryless_channel():
    ch = StatChannel(snr_ab=10.0, snr_ba=10.0, fast_fading=False, fade_depth_db=0.0, seed=1)
    assert all(ch._advance_fade(True, 0.5, 0.35) == 0.0 for _ in range(10))


# --------------------------------------------------------------------------- #
# The two link-layer harnesses must be measuring what they claim to measure
# (engineering review 2026-09-05, R5). These guard `scripts/run_burst_sizing.py` against the defects that made
# it vacuous:
# an asymmetric-compression control, and a burst sweep over a 1-frame payload.
# --------------------------------------------------------------------------- #
def test_burst_sizing_payload_spans_at_least_64_frames():
    """The burst axis needs frames to move. It had one.

    ``run_burst_sizing`` swept ``max_burst_frames`` over 4/8/16/32 while its payload compressed
    to a **single** frame, so every arm keyed one frame per key-down, the adaptive/fixed ratio
    was 1.000 at every row, and the gate passed for a month having measured nothing (R5). 64 is
    twice the widest burst swept — enough that a burst-32 row is not simply the whole payload.
    """
    from scripts.run_burst_sizing import BURSTS, MSG, frames_queued

    idx = _idx("turbo-16qam-lift4x-2678bps")
    n = frames_queued(idx)
    assert n >= 64, (
        f"the burst sweep's payload is {len(MSG)} B = {n} frames; the axis tops out at "
        f"{max(BURSTS)}, so the widest rows cannot differ")


def test_a_one_frame_payload_makes_the_burst_sweep_vacuous_and_the_harness_says_so():
    """The falsifier, run: put the defect back and the harness must exit 2, not 0.

    A guard that has never been shown to fire is a hypothesis. This drives the exact shape of
    the R5 defect — every burst row producing the same goodput — through the assertion the
    harness now wraps its table in, and requires the vacuity exit rather than a passing gate.
    """
    from scripts._sweep import VacuousSweep, assert_varies

    identical = [1234.5678] * 4          # what a 1-frame payload produces at every burst size
    with pytest.raises(VacuousSweep):
        assert_varies("max_burst_frames", identical)
    # A real spread must NOT raise, or the guard would reject every honest table.
    assert_varies("max_burst_frames", [800.0, 1008.0, 1108.0, 1015.0])


# --------------------------------------------------------------------------- #
# The cost model must describe what the PHY actually transmits
# --------------------------------------------------------------------------- #

def test_cost_model_burst_structure_matches_what_the_phy_transmits():
    """Guard against the model and the implementation drifting apart.

    They did, and it went unnoticed until an unrelated question surfaced it: ``burst_s``
    charged one acquisition preamble per *burst* while the station called ``transmit()``
    per *frame*, so every published goodput figure was ~13% optimistic at the rung it was
    measured on and ~32% at the top rung. Two codebases described the same system and
    nothing checked they agreed.

    Comparing *ratios* rather than absolute seconds makes this framing-independent: the
    ladder rung and any particular waveform need not share a framing for the question
    "how much does bursting save?" to have one answer.

    **The emitter here is ``RungLink``, not ``OTALink``, since 2026-09-22.** Pointing it at
    ``OTALink`` is what let the keying bracket go uncharged for months: ``OTALink`` emits no
    brackets, so model and emitter agreed while the object the station actually keys through
    put 0.41 s of extra channel occupancy on the air per key-down
    (``docs/reference/prd_pedestal_2026-09-21.md`` §2 C3 — "the test was pointed at the wrong
    emitter, the same drift class it was written to prevent, one layer out"). Now that
    ``CostModel`` charges the bracket by default (D1), the comparison is against the layer
    that emits it.
    """
    from arq.phy import RungLink

    pt = next(p for p in DEFAULT_LADDER if p.name == "turbo-good-16qam-r34-5554bps")
    idx = DEFAULT_LADDER.index(pt)
    link = RungLink(idx)
    cost = CostModel(k=link.k)
    rng = np.random.default_rng(0)

    for n in (1, 2, 4, 8, 16):
        msgs = [rng.integers(0, 2, link.k) for _ in range(n)]
        burst = link.transmit_burst(msgs).size
        alone = sum(link.transmit_burst([m]).size for m in msgs)
        measured = burst / alone
        modelled = cost.burst_s(idx, n) / (n * cost.transmission_s(idx))
        assert modelled == pytest.approx(measured, abs=0.03), (
            f"n={n}: the cost model says bursting saves {1 - modelled:.1%} but the PHY "
            f"actually saves {1 - measured:.1%}")


def test_cost_model_charges_exactly_one_preamble_and_one_bracket_per_burst():
    """The structural claim: n frames cost n blocks, ONE preamble and ONE keying bracket.

    The bracket joined this list at the D1 gate (2026-09-22) and it is the same structural
    fact as the preamble — paid once when the transmitter keys, not once per frame — which
    is why bursting saves ``(n-1)`` of each.
    """
    cost = CostModel()
    idx = next(i for i, p in enumerate(DEFAULT_LADDER) if p.name == "turbo-16qam-lift4x-2678bps")
    block = cost.k / DEFAULT_LADDER[idx].info_bps
    fixed = cost.preamble_s + cost.keydown_silence_s
    for n in (1, 4, 16):
        assert cost.burst_s(idx, n) == pytest.approx(fixed + n * block)
    # ...and the saving over n separate transmissions is exactly (n-1) fixed key-down costs.
    for n in (2, 8):
        saved = n * cost.transmission_s(idx) - cost.burst_s(idx, n)
        assert saved == pytest.approx((n - 1) * fixed)


def test_rung_agnostic_cost_matches_ladder_indexed():
    """The two ways to price a burst are one model, so they must never disagree.

    ``burst_s(rate_idx, n)`` prices a rung the ladder contains; ``burst_bps_s(info_bps, n)``
    prices any candidate rung, which is what a rate-selection study needs — it has to cost
    rungs the controller cannot currently select in order to ask whether it should. They
    are the same arithmetic and this pins them together, so the study cannot quietly end up
    measuring a different link from the one that ships.
    """
    cost = CostModel()
    for idx, pt in enumerate(DEFAULT_LADDER):
        if pt.mode != "turbo":
            continue
        for n in (1, 4, 16, 64):
            assert cost.burst_s(idx, n) == pytest.approx(cost.burst_bps_s(pt.info_bps, n))


def test_goodput_falls_to_zero_with_frame_errors_and_is_linear_in_delivery():
    """Expected delivered goodput = slot rate x (1 - FER). The steady-state selective-repeat claim.

    Selective repeat means a failed frame occupies a slot in a later burst rather than
    stalling the frames behind it, so every slot delivers with probability ``1 - fer`` and
    goodput is linear in that. Charging retransmissions full airtime makes this a lower
    bound (no Chase combining), which is the conservative direction for a criterion that
    prefers rungs that fail sometimes.
    """
    cost = CostModel()
    bps = DEFAULT_LADDER[0].info_bps
    clean = cost.goodput_bps(bps, 16, 0.0)
    assert cost.goodput_bps(bps, 16, 1.0) == 0.0
    for fer in (0.1, 0.25, 0.5, 0.75):
        assert cost.goodput_bps(bps, 16, fer) == pytest.approx(clean * (1 - fer))

def test_doubling_the_rate_at_half_delivery_does_not_pay():
    """Rate x delivery is *not* the criterion — the fixed per-turn cost breaks the tie.

    The tempting intuition is that a rung twice as fast which loses half its frames ties a
    clean rung at half the speed. It does, but only in the limit where a turn costs nothing
    but blocks. Charge the two preambles and two turnarounds a real turn pays and the fast
    rung is *penalised*, because the same fixed seconds are a larger fraction of its shorter
    cycle. So the goodput criterion needs FER strictly better than the naive break-even, and
    how much better depends on burst size — which is why this campaign sweeps burst size
    rather than asserting a rule of thumb at one operating point.
    """
    bps = DEFAULT_LADDER[0].info_bps
    # "Free" means NO fixed per-key-down cost, so the keying bracket has to be zeroed here
    # too since D1 made it a charged default — the name states the intent and the
    # constructor now has to say all of it.
    free = CostModel(preamble_s=0.0, turnaround_s=0.0, keydown_silence_s=0.0)
    for n in (1, 16, 64):
        assert free.goodput_bps(2 * bps, n, 0.5) == pytest.approx(free.goodput_bps(bps, n, 0.0))

    real = CostModel(turnaround_s=0.5)
    for n in (1, 16, 64):
        assert real.goodput_bps(2 * bps, n, 0.5) < real.goodput_bps(bps, n, 0.0)
    # The penalty shrinks as the burst amortizes the fixed cost, so the break-even FER for a
    # 2x rung improves with burst size — approaching the naive 0.5, never reaching it. Stated
    # as a ratio, not a difference: both goodputs grow with burst size, so the *absolute*
    # deficit rises before it falls (peaking near n = 16) and only the ratio is monotone.
    ratio = [real.goodput_bps(2 * bps, n, 0.5) / real.goodput_bps(bps, n, 0.0)
             for n in (1, 4, 16, 64, 256)]
    assert ratio == sorted(ratio)
    assert ratio[0] < 0.6 and 0.95 < ratio[-1] < 1.0


def test_burst_cycle_charges_the_ack_and_both_turnarounds():
    """A turn costs the data burst, the ACK burst, and two direction changes — no more."""
    cost = CostModel(turnaround_s=0.5)
    bps = DEFAULT_LADDER[0].info_bps
    for n in (1, 8, 16):
        assert cost.cycle_s(bps, n) == pytest.approx(
            cost.burst_bps_s(bps, n) + cost.burst_bps_s(bps, 1) + 2 * cost.turnaround_s)
    # Bigger bursts amortize the fixed per-turn cost, which is why burst size matters at all.
    per_frame = [cost.cycle_s(bps, n) / n for n in (1, 4, 16, 64)]
    assert per_frame == sorted(per_frame, reverse=True)


def test_block_size_override_prices_the_block_the_rung_actually_sends():
    """The rate-3/4 codes carry k = 1458, not the model's default 972."""
    cost = CostModel()
    bps = DEFAULT_LADDER[0].info_bps
    assert cost.block_s(bps, k=1458) == pytest.approx(1458 / bps)
    assert cost.block_s(bps) == pytest.approx(cost.k / bps)
    # A bigger block is more payload per preamble, so it lifts goodput at equal FER.
    assert cost.goodput_bps(bps, 16, 0.0, k=1458) > cost.goodput_bps(bps, 16, 0.0)
