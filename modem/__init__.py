"""modem — baseline single-carrier modem work.

Phase 0 validation stubs (exercise the channel bench, docs/design.md §7 Phase 0.4):

    BPSKModem            RRC-shaped BPSK modulator/demodulator (validation stub)
    root_raised_cosine   unit-energy RRC pulse
    LMSDFE               minimal LMS decision-feedback equalizer (demo stub)

Phase 1 baseline (serial-tone modem, docs/design.md §4.2, §7 Phase 1):

    RLSDFE               RLS-adapted decision-feedback equalizer (the baseline
                         core; converted to soft-output in Phase 2)
    SerialToneModem      framed serial-tone BPSK (preamble + midambles + RLS-DFE)
    FrameConfig          training-frame geometry

Scope: this is a MIL-STD-188-110/STANAG-4285-*style* baseline, not a bit-exact
implementation, and timing/CFO acquisition + soft-output/turbo (Phase 2) are not
built. See docs/archive/phase1_progress.md.
"""

from __future__ import annotations

from .lms_dfe import DFEResult, LMSDFE
from .passband import PassbandModem
from .reference_bpsk import BPSKModem, root_raised_cosine
from .rls_dfe import RLSDFE, RLSResult
from .serial_tone import DecodeResult, FrameConfig, SerialToneModem
from .channel_est import estimate_channel_ls
from .turbo_eq import (
    MMSETurboEqualizer,
    TurboResult,
    equalize_time_varying,
    turbo_equalize_decode,
)
from .robust_mode import (
    despread_llr,
    ebn0_from_snr4khz_db,
    snr4khz_from_ebn0_db,
    spread,
    spread_factor_for_snr4khz,
)
from .turbo_link import TurboLink, TurboLinkConfig, TurboLinkResult
from .acquisition import (
    AcquisitionResult,
    apply_cfo,
    estimate_cfo_timing,
    make_repeated_preamble,
)
from .snr import estimate_snr4k_db
from .otalink import OTALink, OTALinkConfig, OTARxInfo
from .fsk_floor import NoncoherentFSK

__all__ = [
    "BPSKModem",
    "root_raised_cosine",
    "LMSDFE",
    "DFEResult",
    "RLSDFE",
    "RLSResult",
    "SerialToneModem",
    "FrameConfig",
    "DecodeResult",
    "MMSETurboEqualizer",
    "TurboResult",
    "turbo_equalize_decode",
    "equalize_time_varying",
    "estimate_channel_ls",
    "TurboLink",
    "TurboLinkConfig",
    "TurboLinkResult",
    "spread",
    "despread_llr",
    "snr4khz_from_ebn0_db",
    "ebn0_from_snr4khz_db",
    "spread_factor_for_snr4khz",
    "PassbandModem",
    "AcquisitionResult",
    "make_repeated_preamble",
    "estimate_cfo_timing",
    "apply_cfo",
    "OTALink",
    "OTALinkConfig",
    "OTARxInfo",
    "estimate_snr4k_db",
    "NoncoherentFSK",
]
