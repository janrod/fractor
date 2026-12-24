#!/usr/bin/env python3
"""The genie-receiver ladder's genies must be genies — asserted, not assumed.

``scripts/run_sync_loss_ladder.py`` answers "where do the 7 dB go between AWGN and
``ccir_moderate``" by removing one receiver stage at a time. Every number it produces is
a *difference between two arms*, so a genie that is quietly wrong does not fail loudly —
it moves a stage boundary and names the wrong defect. This file pins the three claims the
arms rest on:

* the predicted true frame start is the one the shipped acquisition recovers;
* the genie channel really is the channel (it reconstructs a known time-varying one);
* :class:`GenieChannelLink` really does refuse to estimate, at **both** of
  :class:`~modem.turbo_link.TurboLink`'s estimation entry points — a genie wired to only
  one of them would silently re-estimate between turbo iterations.

Kept to the cheapest rung (R=1, a 1.03 s frame) so it runs with the unit suite rather
than the sweeps.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from channel_sim.awgn import snr4k_noise_var, tx_power  # noqa: E402
from channel_sim.profiles import _watterson_real  # noqa: E402
from scripts.run_sync_loss_ladder import (  # noqa: E402
    ARMS,
    FIX_ARMS,
    AUDIO_FS,
    CHANNELS,
    CHIP_RATE,
    FINE_CFO,
    LEAD_SILENCE_S,
    OTA_M,
    TAIL_SILENCE_S,
    GenieChannelLink,
    arm_floor_db,
    build_ota,
    code,
    downconvert,
    genie_link,
    genie_taps,
    make_frame,
    matched_filter_at_cfo,
    run_frame,
    true_frame_start,
)
from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402

CHEAP_SPREAD = 1


def test_the_predicted_frame_start_is_the_one_acquisition_recovers():
    """The genie-timing arm hands in a frame start derived from emitter geometry.

    If that derivation were off by even one symbol the arm would be measuring a timing
    *error* rather than removing one. At +20 dB@4k on AWGN the shipped Schmidl-Cox plus
    PN fine-timing search is unambiguous, so it is the right thing to check against.
    """
    ota = build_ota(CHEAP_SPREAD, FINE_CFO, OTA_M)
    lead = np.zeros(int(LEAD_SILENCE_S * AUDIO_FS))
    tail = np.zeros(int(TAIL_SILENCE_S * AUDIO_FS))
    for seed in (0, 1, 2):
        msg = np.random.default_rng(seed).integers(0, 2, code().k)
        audio, meta = ota.transmit(msg)
        keyed = np.concatenate([lead, audio, tail])
        sigma2 = snr4k_noise_var(tx_power(keyed), 20.0, AUDIO_FS, band="real")
        noisy = keyed + np.sqrt(sigma2) * np.random.default_rng(
            100 + seed).standard_normal(keyed.size)
        bb = downconvert(ota, noisy)
        _mf, info = ota._complete_acquire(bb, ota._detect_bb(bb), int(meta["n"]))
        assert info.frame_start == true_frame_start(ota, lead.size)


def test_the_harness_matched_filter_is_the_shipped_one_where_it_is_read():
    """``matched_filter_at_cfo`` must reproduce ``_complete_acquire``'s output.

    Not everywhere: given ``need_symbols`` the shipped path filters only the span it was
    told would be consumed and zero-pads the rest. The two must agree **exactly** on the
    samples the decoder actually reads, which is what the genie arms resample.
    """
    ota = build_ota(CHEAP_SPREAD, FINE_CFO, OTA_M)
    msg, meta, n, lead_n, _clean, noisy = make_frame(
        ota, None, 20.0, msg_seed=3, fade_seed=4, noise_seed=5)
    bb = downconvert(ota, noisy)
    mf_s, info = ota._complete_acquire(bb, ota._detect_bb(bb), n)
    pos = info.frame_start + ota.pm.sps * np.arange(n)
    mine = matched_filter_at_cfo(ota, bb, float(info.cfo_hz))
    # Equal to ROUNDING, not bit-identical, since 2026-09-30: the shipped matched filter is an
    # overlap-add FFT (`modem.passband.rx_convolve`) and the shipped path filters a sub-span, so the
    # two sum in a different order (measured 1.2e-15 relative). A wrong filter, CFO or span alignment
    # shows up at >= 1e-6, so 1e-12 of the peak keeps this a strict identity check.
    a, b = ota._interp(mine, pos), ota._interp(mf_s, pos)
    assert np.max(np.abs(a - b)) <= 1e-12 * np.max(np.abs(b))


def _synthetic(n: int, n_taps: int, rotation_cycles: float):
    """A known 2-tap channel rotating ``rotation_cycles`` times across ``n`` symbols."""
    rng = np.random.default_rng(7)
    x = rng.choice([-1.0, 1.0], size=n + 64).astype(complex)
    k = np.arange(n)
    h = np.zeros((n, n_taps), dtype=complex)
    h[:, 0] = np.exp(2j * np.pi * rotation_cycles * k / n)
    h[:, 2] = 0.7 * np.exp(-2j * np.pi * 0.667 * rotation_cycles * k / n)
    y = np.zeros(n, dtype=complex)
    for l in range(n_taps):
        y += h[:, l] * x[64 + k - l]
    return x, y, h


def test_genie_taps_recover_a_static_channel_exactly():
    """With nothing moving, the fit is a noiseless over-determined linear solve and must
    return the channel to numerical precision. This isolates the least squares from the
    block-constant hold that the moving case is limited by."""
    n, n_taps = 4096, 6
    x, y, h_true = _synthetic(n, n_taps, rotation_cycles=0.0)
    hser, resid_db = genie_taps(y, x, 64, n, n_taps)
    assert resid_db < -200.0
    assert np.max(np.abs(hser - h_true)) < 1e-10


def test_genie_taps_recover_a_moving_channel_to_the_block_constant_limit():
    """A rotating channel is recovered to ~−48 dB of the received energy.

    The residual is the ``GENIE_BLOCK``-long **hold**, not estimation error — the fit
    sees no noise. That ceiling sits ~40 dB below the SNRs the ladder operates at
    (−16…0 dB@4k), so it cannot account for any arm-to-arm difference the sweep reports;
    the harness prints the realised value per point (``genie_resid_db``) so a reader can
    check that rather than take it on trust.
    """
    n, n_taps = 4096, 6
    x, y, h_true = _synthetic(n, n_taps, rotation_cycles=0.3)
    hser, resid_db = genie_taps(y, x, 64, n, n_taps)
    assert resid_db < -40.0
    assert np.max(np.abs(hser[:, 0] - h_true[:, 0])) < 3e-2
    assert np.max(np.abs(hser[:, 2] - h_true[:, 2])) < 3e-2


def test_the_genie_link_refuses_to_estimate_at_both_entry_points():
    """``_interp_channel`` seeds the turbo loop and ``_refine_channel`` runs between its
    iterations. A genie wired to only the first one silently re-estimates from iteration
    two onward, which is exactly the arm it is supposed to remove."""
    link = genie_link(CHEAP_SPREAD)
    assert isinstance(link, GenieChannelLink)
    sentinel = np.zeros((8, link.cfg.n_taps), dtype=complex)
    sentinel[:] = 1.0 + 2.0j
    link.genie_hser = sentinel
    assert link._interp_channel(None, None, None, 8) is sentinel
    assert link._refine_channel(None, None, 8) is sentinel


def test_every_declared_arm_is_implemented():
    """``ARMS`` and ``FIX_ARMS`` are what the sweep iterates and the report tabulates.
    An arm named in either and unhandled in ``run_frame`` would raise mid-sweep,
    hours in."""
    for arm in sorted(set(ARMS) | set(FIX_ARMS)):
        row = run_frame(CHEAP_SPREAD, None, 20.0, msg_seed=11, fade_seed=12,
                        noise_seed=13, arms=(arm,))
        assert row["arms"][arm]["decoded"] == 1, f"{arm} failed its known-good input"


def test_a_fading_frame_runs_every_arm_and_the_genie_channel_explains_it():
    """One ``ccir_moderate`` frame through the whole ladder at a high SNR.

    The residual is the genie channel's own error budget: if it were not far below the
    arm-to-arm differences the harness reports, an arm-5 failure could be the genie
    rather than the channel.
    """
    row = run_frame(CHEAP_SPREAD, CHANNELS["moderate"], 20.0, msg_seed=21,
                    fade_seed=22, noise_seed=23, arms=ARMS)
    assert row["arms"]["genie_channel"]["genie_resid_db"] < -25.0
    assert row["noise_var_true"] > 0.0


def test_a_floor_needs_every_point_above_it_too():
    """``arm_floor_db`` must not declare a floor on one lucky point below the waterfall —
    the rule ``run_midladder_rungs.passband_floor_db`` applies and the reason it does."""
    rows = [
        {"channel": "c", "snr4k_db": -10.0, "n": 32, "arms": {"a": {"decoded": 20}}},
        {"channel": "c", "snr4k_db": -8.0, "n": 32, "arms": {"a": {"decoded": 5}}},
        {"channel": "c", "snr4k_db": -6.0, "n": 32, "arms": {"a": {"decoded": 30}}},
        {"channel": "c", "snr4k_db": -4.0, "n": 32, "arms": {"a": {"decoded": 32}}},
    ]
    assert arm_floor_db(rows, "c", "a") == -6.0
    assert arm_floor_db(rows, "nonexistent", "a") is None


def test_the_harness_runs_at_the_shipped_chip_rate():
    """A symbol rate is the x-axis of every curve here, so it is imported, not restated
    (``scripts/tests/test_shipped_symbol_rate.py`` guards the set of harnesses; this
    guards the value this one actually builds its links at)."""
    assert CHIP_RATE == SHIPPED_SYMBOL_RATE
    assert build_ota(CHEAP_SPREAD, FINE_CFO, OTA_M).pm.symbol_rate == CHIP_RATE


@pytest.mark.parametrize("arm", ["nonsuch", ""])
def test_an_unknown_arm_raises_rather_than_scoring_zero(arm):
    """A typo in an arm name must not read as a frame error — that is the shape of the
    defect that has printed FER 1.000 across a whole sweep twice in this repo."""
    with pytest.raises(ValueError):
        run_frame(CHEAP_SPREAD, None, 20.0, msg_seed=1, fade_seed=1, noise_seed=1,
                  arms=(arm,))
