"""The AWGN column must bypass the channel, not use a degenerate Watterson profile.

Measured 2026-09-23. A single tap with ``doppler_spread_hz=0`` is documented as "static
(non-fading)" and is static -- but its gain is **one draw from the complex Gaussian, held
constant**, so each seed runs at a different SNR from the one requested. Over six seeds the
channel power ratio measured 0.0166, 0.397, 0.155, 5.35, 0.228 and 1.20: a spread of
**-17.8 to +7.3 dB**.

The mean over those seeds is ~1.0, which is the trap: a sanity check that averages over
seeds sees a correctly normalised channel and passes. These tests assert the per-seed
property instead, because that is the one that breaks the measurement.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO))

from channel_sim.profiles import ChannelProfile, WattersonTap  # noqa: E402
from channel_sim.watterson import WattersonChannel  # noqa: E402


def _campaign():
    spec = importlib.util.spec_from_file_location(
        "_camp", REPO / "scripts" / "run_goodput_selection_campaign.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_camp"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_awgn_column_is_a_bypass_and_not_a_profile():
    camp = _campaign()
    assert camp.channel_profile(camp.AWGN_PROFILE) is None


def test_the_fading_columns_still_resolve_to_real_profiles():
    camp = _campaign()
    for name in ("good", "moderate"):
        P = camp.channel_profile(name)
        assert P is not None and P.name == name


def test_a_zero_spread_tap_is_static_but_NOT_unit_gain():
    """The reason the bypass exists. Per seed, the gain is a Rayleigh draw."""
    awgn_like = ChannelProfile(
        name="zero_spread",
        taps=(WattersonTap(delay_s=0.0, gain_db=0.0,
                           doppler_spread_hz=0.0, doppler_shift_hz=0.0),),
        description="the wrong way to build an AWGN column",
    )
    x = np.exp(2j * np.pi * 0.1 * np.arange(20000))
    ratios = []
    for seed in range(6):
        y = WattersonChannel(awgn_like, fs=2000.0,
                             rng=np.random.default_rng(seed)).apply(x)
        # Static: the gain does not vary WITHIN a realisation.
        gain = y / x
        assert np.std(np.abs(gain)) < 1e-9, "a zero-spread tap should not fade in time"
        ratios.append(float(np.mean(np.abs(y) ** 2) / np.mean(np.abs(x) ** 2)))

    spread_db = 10 * np.log10(max(ratios) / min(ratios))
    assert spread_db > 10.0, (
        "if this fails the zero-spread tap has become unit-gain and the bypass could be "
        f"replaced by a profile; measured spread {spread_db:.1f} dB")
    # And the trap: averaging over seeds hides it.
    assert 0.5 < float(np.mean(ratios)) < 2.0, (
        "the seed-average looks correctly normalised, which is why this must be "
        "asserted per seed")


def test_bypassing_leaves_the_signal_exactly_alone():
    """What the AWGN column needs and a Watterson profile cannot give: gain exactly 1."""
    camp = _campaign()
    x = np.exp(2j * np.pi * 0.1 * np.arange(4096))
    P = camp.channel_profile(camp.AWGN_PROFILE)
    faded = x if P is None else WattersonChannel(P, fs=2000.0).apply(x)
    assert faded is x or np.allclose(faded, x)
