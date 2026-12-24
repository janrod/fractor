"""channel_sim — Phase 0 Watterson/CCIR HF channel test bench.

The permanent synthetic-channel harness every downstream phase is validated
against (docs/design.md §6, §7 Phase 0). Public API:

    WattersonChannel   time-varying multipath channel realising a profile
    WattersonTap       one ionospheric ray (delay / power / Doppler)
    ChannelProfile     a named multipath channel (set of taps)
    PROFILES           dict of the standard CCIR profiles + PACTOR-4 stress
    get_profile(name)  look up a profile by name
    add_awgn(...)      noise injection, "dB @ 4 kHz" calibrated
    tx_power(x)        the SNR reference power — measured BEFORE the channel
    snr4k_noise_var    the one band conversion (complex baseband / real audio)
    add_snr4k_noise    inject at SNR@4k from the pre-fade power -> (y, noise_var)
"""

from __future__ import annotations

from .awgn import (
    PACTOR4_REF_BW,
    add_awgn,
    add_snr4k_noise,
    measure_band_snr,
    measure_snr4k_real_from_powers,
    noise_power_for_snr,
    snr4k_noise_var,
    tx_power,
)
from .profiles import PROFILES, get_profile, two_path_profile
from .watterson import (
    ChannelProfile,
    WattersonChannel,
    WattersonTap,
    fractional_delay,
    gaussian_doppler_process,
)

__all__ = [
    "WattersonChannel",
    "WattersonTap",
    "ChannelProfile",
    "gaussian_doppler_process",
    "fractional_delay",
    "PROFILES",
    "get_profile",
    "two_path_profile",
    "add_awgn",
    "noise_power_for_snr",
    "measure_band_snr",
    "PACTOR4_REF_BW",
    "tx_power",
    "snr4k_noise_var",
    "add_snr4k_noise",
    "measure_snr4k_real_from_powers",
]
