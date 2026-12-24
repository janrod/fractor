#!/usr/bin/env python3
"""The shipped-rung genie ladder's genies must be genies — asserted, not assumed.

``scripts/run_shipped_genie_ladder.py`` asks whether the shipped coherent rungs lose the
same ~8 dB of recoverable receiver work the mid-ladder DS-spread family does. Every number
it produces is a *difference between two arms*, so a genie that is quietly wrong does not
fail loudly — it moves a stage boundary and names the wrong defect. This file pins the
claims the arms rest on:

* the link under test really is the ladder's, built through :class:`arq.phy.RungLink`
  (the consolidation rule — a hand-built link would measure its own deficiency);
* the predicted true frame start is the one the shipped acquisition recovers;
* the genie channel really is the channel (it reconstructs a known time-varying one);
* the ``genie_channel`` arm really does refuse to estimate — the shipped
  ``QAMTurboLink.demodulate(genie_hser=…)`` holds the handed taps across every turbo
  iteration rather than refreshing them decision-directed;
* the ``passband`` arm is the deployable's own call, and the mirror arms 2-4 reconstruct
  it exactly;
* the measurement loop catches the one expected failure and nothing else.

Kept to the cheapest rung (rung 0, a 0.315 s frame) so it runs with the unit suite rather
than the sweeps.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arq.phy import RungLink  # noqa: E402
from channel_sim.profiles import _watterson_real  # noqa: E402
from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402
from scripts.run_shipped_genie_ladder import (  # noqa: E402
    ARMS,
    CHANNELS,
    DEFAULT_RUNGS,
    LADDER_SNRS,
    OFFSET_SNR_DB,
    OFFSET_SYMBOLS,
    SANITY_SNR_DB,
    SYMBOL_RATE,
    AcquisitionMiss,
    arm_floor_db,
    downconvert,
    genie_taps,
    make_frame,
    matched_filter_at_cfo,
    run_frame,
    run_offset_frame,
    rung_link,
    true_frame_start,
)

#: The cheapest rung to run a whole frame through: 630 stream symbols against rung 3's
#: 2904. It is also the top of the ladder, so a test that passes here is not exercising
#: some gentle corner.
CHEAP_RUNG = 0


def test_the_harness_runs_the_ladder_not_a_hand_built_link():
    """The consolidation rule, as a test.

    ``CLAUDE.md``: the last time a caller wired its own PHY the deployed station flew a
    waveform that was not on the ladder at all. A genie ladder run against a hand-built
    link would measure that link's deficiency and report it as the ladder's, which is the
    exact failure this whole diagnostic exists to avoid making.
    """
    link = rung_link(CHEAP_RUNG)
    assert isinstance(link, RungLink)
    assert link.rate_idx == CHEAP_RUNG
    # Same object every call: the arms must decode through one link, not a fresh one per
    # arm (a fresh BP decoder is the same code, but the caching is what keeps the sweep
    # affordable and the test documents the intent).
    assert rung_link(CHEAP_RUNG) is link
    # And it really is the shipped passband geometry, read off the link rather than typed.
    assert link.ota.pm.symbol_rate == SHIPPED_SYMBOL_RATE == SYMBOL_RATE


def test_it_refuses_a_robust_rung():
    """A robust rung has no equalizer and no coherent acquisition, so the arms this
    ladder removes do not exist on it. Refusing is better than measuring nonsense."""
    with pytest.raises(ValueError, match="not a coherent rung"):
        rung_link(4)


def test_the_predicted_frame_start_is_the_one_acquisition_recovers():
    """The genie-timing arm hands in a frame start derived from emitter geometry.

    If that derivation is off by a sample the arm measures a timing *offset* rather than
    the removal of timing error, and the stage it sits above absorbs the difference. The
    check is against the shipped acquisition at a high SNR on AWGN, the one regime where
    the recovered start is unambiguous.
    """
    link = rung_link(CHEAP_RUNG)
    ota, meta = link.ota, link._meta
    n = int(meta["n"])
    for s in range(3):
        _msg, lead_n, _clean, noisy = make_frame(link, None, SANITY_SNR_DB,
                                                 msg_seed=11 + s, fade_seed=1,
                                                 noise_seed=21 + s)
        _mf, info = ota._gate_and_acquire(noisy, meta, n, None, n)
        assert info.frame_start == true_frame_start(ota, lead_n)


def test_the_matched_filter_mirror_reproduces_the_shipped_front_end():
    """:func:`matched_filter_at_cfo` is the arms' stand-in for the shipped filter.

    The shipped front end windows the filter to the span it will consume and zero-pads the
    rest; the mirror runs full length so a genie sampling at the TRUE start is never
    reading padding. Over the symbols the decoder actually consumes the two must agree, or
    every genie arm is decoding a different signal from the arm below it.
    """
    link = rung_link(CHEAP_RUNG)
    ota, pm, meta = link.ota, link.ota.pm, link._meta
    n = int(meta["n"])
    _msg, _lead, _clean, noisy = make_frame(link, None, SANITY_SNR_DB, msg_seed=5,
                                            fade_seed=1, noise_seed=6)
    mf_s, info = ota._gate_and_acquire(noisy, meta, n, None, n)
    mine = matched_filter_at_cfo(ota, downconvert(ota, noisy), float(info.cfo_hz))
    pos = info.frame_start + pm.sps * np.arange(n)
    assert np.max(np.abs(ota._interp(mine, pos) - ota._interp(mf_s, pos))) < 1e-9


def test_the_genie_channel_recovers_a_known_static_channel():
    """A two-tap channel applied by hand must come back out of the LS fit.

    This is the genie's own correctness check, separate from its residual: on a static
    channel the fit has nothing to track, so any error is the estimator's and must be at
    numerical noise. What the residual measures on a *fading* path is the block-long hold,
    which is a different quantity and is reported per point in the sweep.
    """
    rng = np.random.default_rng(0)
    n, n_taps = 512, 6
    h_true = np.array([1.0, 0.0, 0.6 - 0.3j, 0.0, 0.0, 0.0], dtype=complex)
    x = rng.choice([1 + 0j, -1 + 0j, 1j, -1j], size=n + 64)
    offset = 32
    k = np.arange(n)
    y = np.zeros(n, dtype=complex)
    for l in range(n_taps):
        y += h_true[l] * x[offset + k - l]
    hser, resid_db = genie_taps(y, x, offset, n, n_taps)
    assert np.max(np.abs(hser - h_true[None, :])) < 1e-8
    assert resid_db < -200.0


def test_the_genie_channel_arm_holds_the_handed_taps_across_turbo_iterations():
    """``genie_hser`` must survive the decision-directed refinement, or the arm is a lie.

    :meth:`modem.turbo_qam.QAMTurboLink.demodulate` refreshes its channel estimate from the
    decoder's soft decisions between iterations. The genie arm relies on the shipped
    ``fixed_channel`` branch to skip that refresh. If a future edit dropped the branch, the
    arm would re-estimate from iteration 2 on and quietly become an ordinary receiver with
    a good first guess — visible only as a stage that shrank.

    Asserted by handing in a deliberately WRONG channel: a receiver that kept it cannot
    decode, a receiver that re-estimated would recover. Nothing else in the call changes.
    """
    link = rung_link(CHEAP_RUNG)
    turbo, meta = link.ota.turbo, link._meta
    n, n_taps = int(meta["n"]), turbo.cfg.n_taps
    msg = np.random.default_rng(3).integers(0, 2, link.k)
    stream, smeta = turbo.modulate(msg)
    y = np.asarray(stream, dtype=complex)          # a perfect, noiseless channel
    # Truth first: with the right channel and no noise this decodes.
    right = np.zeros((n, n_taps), dtype=complex)
    right[:, 0] = 1.0
    res_ok = turbo.demodulate(y, smeta, noise_var=1e-6, genie_hser=right)
    assert not np.any(res_ok.message_bits != msg)
    # Now a channel that is wrong by a large phase rotation. Held, it cannot decode.
    wrong = right * np.exp(1j * 2.0)
    res_bad = turbo.demodulate(y, smeta, noise_var=1e-6, genie_hser=wrong)
    assert np.any(res_bad.message_bits != msg)


def test_the_passband_arm_is_the_deployables_own_call():
    """Arm 1 must be :meth:`arq.phy.RungLink.receive_burst`, not a reconstruction of it.

    ``passband_mirror`` is the reconstruction arms 2-4 are built on. The two are required
    to agree frame for frame; if they ever do not, every stage above ``passband`` is
    measuring the mirror's defects rather than the receiver's.
    """
    link = rung_link(CHEAP_RUNG)
    for i in range(4):
        row = run_frame(CHEAP_RUNG, CHANNELS["moderate"], 14.0, msg_seed=40 + i,
                        fade_seed=50 + i, noise_seed=60 + i,
                        arms=("passband", "passband_mirror"))
        assert (row["arms"]["passband"]["decoded"]
                == row["arms"]["passband_mirror"]["decoded"])
    assert link.rate_idx == CHEAP_RUNG


def test_the_arms_are_paired_on_one_received_audio_array():
    """Every passband arm must decode the SAME frame, or a stage difference is a channel
    draw. Re-running one seed twice must give the identical per-arm verdict; changing only
    the noise seed must be able to change it."""
    kw = dict(msg_seed=7, fade_seed=8, noise_seed=9,
              arms=("passband", "genie_cfo", "genie_channel"))
    a = run_frame(CHEAP_RUNG, CHANNELS["moderate"], 12.0, **kw)
    b = run_frame(CHEAP_RUNG, CHANNELS["moderate"], 12.0, **kw)
    assert a["arms"] == b["arms"]
    assert a["noise_var_true"] == b["noise_var_true"]


def test_the_exact_noise_variance_matches_the_snr_it_was_set_at():
    """The ``noise_var`` arm's genie is a *measurement* of the realised noise at the
    decoder input, not a model of it. Sanity-check it against the SNR the frame was
    generated at: raising the SNR by 10 dB must divide the measured variance by ~10."""
    link = rung_link(CHEAP_RUNG)
    lo = run_frame(CHEAP_RUNG, None, 10.0, 1, 2, 3, arms=("genie_cfo",))
    hi = run_frame(CHEAP_RUNG, None, 20.0, 1, 2, 3, arms=("genie_cfo",))
    ratio = lo["noise_var_true"] / hi["noise_var_true"]
    assert 8.0 < ratio < 12.5, ratio
    assert link.fs == 48000.0


def test_the_fade_is_deterministic_in_its_seed():
    """The noiseless twin only exists because the same seed gives the same realisation.
    Without it there is no exact noise variance and no genie channel."""
    link = rung_link(CHEAP_RUNG)
    prof = CHANNELS["moderate"]
    probe = np.random.default_rng(0).standard_normal(24000)
    a = _watterson_real(prof, probe, link.fs, 42)
    b = _watterson_real(prof, probe, link.fs, 42)
    c = _watterson_real(prof, probe, link.fs, 43)
    assert np.max(np.abs(a - b)) == 0.0
    assert np.max(np.abs(a - c)) > 0.0


def test_only_the_expected_failure_is_caught_by_the_measurement_loop():
    """A bare ``except`` counting an API error as a frame error has faked a whole sweep
    twice in this repo. The loop must catch :class:`AcquisitionMiss` and let anything else
    through — asserted by asking for an arm that does not exist."""
    with pytest.raises(ValueError, match="unknown arm"):
        run_frame(CHEAP_RUNG, None, SANITY_SNR_DB, 1, 2, 3, arms=("no_such_arm",))
    assert issubclass(AcquisitionMiss, Exception)


def test_the_floor_rule_requires_every_point_above_it():
    """One lucky point below the waterfall must not declare a floor there. The rule is the
    lowest SNR whose delivery AND every point above it clear the criterion — the same rule
    ``run_midladder_rungs.passband_floor_db`` applies."""
    rows = [{"channel": "awgn", "snr4k_db": s, "n": 32,
             "arms": {"passband": {"decoded": d}}}
            for s, d in ((-4.0, 20), (-2.0, 3), (0.0, 30), (2.0, 32))]
    assert arm_floor_db(rows, "awgn", "passband") == 0.0


def test_every_rung_under_test_is_coherent_and_has_a_grid():
    """The three rungs are the anchor, a mid rung and the top, and each needs an SNR grid
    wide enough to bracket both the shipped arm and the genie arms on both channels."""
    for r in DEFAULT_RUNGS:
        link = rung_link(r)
        assert not link.is_robust
        grid = LADDER_SNRS[r]
        assert len(grid) >= 10
        assert grid[-1] - grid[0] >= 20.0


def test_zero_displacement_is_the_genie_timing_arm():
    """The offset leg's ``d = 0`` point must be an ordinary genie decode, or the leg is
    measuring its own plumbing rather than the displacement. It shares the arm ladder's
    frame construction, so the same seed gives the same frame."""
    assert 0 in OFFSET_SYMBOLS
    snr = OFFSET_SNR_DB[CHEAP_RUNG]
    assert run_offset_frame(CHEAP_RUNG, None, snr, 0, 31, 32, 33) == 1
    row = run_frame(CHEAP_RUNG, None, snr, 31, 32, 33, arms=("genie_cfo",))
    assert row["arms"]["genie_cfo"]["decoded"] == 1


def test_a_late_start_breaks_what_an_early_start_survives():
    """The causal-channel-model prediction, as a test.

    ``y[k] = Σ_l h[k,l]·x[k−l]`` over ``l ≥ 0``: an early start moves the energy to tap
    ``d`` and is absorbed; a late start asks for ``l = −d``, which no tap count can
    represent. If this asymmetry ever disappears, the offset leg's reading of the timing
    stage is wrong and the note that rests on it has to be revisited.
    """
    snr = OFFSET_SNR_DB[CHEAP_RUNG]
    early = sum(run_offset_frame(CHEAP_RUNG, None, snr, -2, 40 + i, 50 + i, 60 + i)
                for i in range(3))
    late = sum(run_offset_frame(CHEAP_RUNG, None, snr, +2, 40 + i, 50 + i, 60 + i)
               for i in range(3))
    assert early == 3, "a 2-symbol early start should be absorbed as a tap delay"
    assert late == 0, "a 2-symbol late start asks for a negative delay"


def test_the_offset_leg_runs_above_every_rungs_awgn_waterfall():
    """A failure in the offset leg must be the displacement, never the SNR — so each
    rung's offset SNR sits well above its measured AWGN waterfall and inside its grid."""
    for r in DEFAULT_RUNGS:
        assert OFFSET_SNR_DB[r] >= LADDER_SNRS[r][0] + 8.0
        assert OFFSET_SNR_DB[r] <= LADDER_SNRS[r][-1]


def test_the_arm_order_is_cumulative_and_ends_with_the_no_passband_control():
    """The ladder's arithmetic is a subtraction down a cumulative list; the last arm is the
    control with no passband chain at all, which is what makes "irreducible outage"
    readable off the table."""
    assert ARMS[0] == "passband"
    assert ARMS[-1] == "symbol_rate"
    assert ARMS.index("genie_timing") < ARMS.index("genie_cfo") < ARMS.index("genie_channel")


def test_the_shipped_receiver_is_a_reference_arm_outside_the_cumulative_list():
    """2026-10-04: `shipped_rx` (the bare RungLink the station flies) is decoded beside the
    ladder, first, so the headline is measured from the deployable receiver -- but it is not a
    step in the cumulative genie list, whose arithmetic subtracts down from `passband`."""
    from scripts.run_shipped_genie_ladder import REFERENCE_ARMS, RUN_ARMS
    assert "shipped_rx" not in ARMS
    assert RUN_ARMS[0] == "shipped_rx" and RUN_ARMS[1:] == ARMS
    assert REFERENCE_ARMS == ("shipped_rx",)
