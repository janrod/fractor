"""Region-parameterized band plans: where each jurisdiction lets this station send data, and how wide.

O-jur, option C (owner GO 2026-10-17: "survey, go for C, this is all public info"). Every table below
was read from the regulator's own text; the readings, the sources and the gaps are in
`docs/reference/jurisdiction_survey_2026-10-17.md`. Japan is not here: its rules are
:data:`radio.band_plan.JA_SEGMENTS`, and ``jurisdiction="JA"`` keeps that path exactly as it was.

What a table holds, per jurisdiction and licence class: the segments where a ~2.5 kHz J2D data emission
is permitted, each with the width limit that applies there, in the regulator's own measurement
convention. Only data-permitted segments are listed, so a dial outside them is refused, the same
failure `radio.band_plan` chose for Japan ("research it and add it rather than loosening the check").

**Conventions, and why the check is conservative.** The regulators measure the same signal differently
(survey §2): the FCC by a power ratio (outside ≥ 26 dB below inside), Canada by a spectral mask 26 dB
below the peak, Australia by the ITU necessary bandwidth, Germany and Japan by 99% power. A caller passes
the 99% figure (`occupied_bw_hz`), so for every convention but 99% the check multiplies it by
:data:`MASK26_OVER_OBW99`, the measured ratio of the widest of our figures (the −26 dB mask) to the 99%
one, rounded up. On the coherent family that is 2648 / 2342 Hz; on the robust FSK rungs the mask is
narrower than the 99% width, so the factor only over-states them. Over-stating refuses more, never less.

**Deliberately out:** the 60 m discrete channels (the USA's and Canada's four; a 2.8 kHz channel the
station's 3 kHz emission span cannot fit, so they would refuse anyway; the 5351.5-5366.5 kHz band is in),
power limits (a rig-side setting this module cannot see), and unattended operation (§97.221; the alpha
is attended). This is a safety interlock, not a licence interpretation: the licensee's own reading of
their licence governs, and a jurisdiction or class not listed here refuses.
"""
from __future__ import annotations

from dataclasses import dataclass

from radio.band_plan import Segment

__all__ = ["Jurisdiction", "JURISDICTIONS", "MASK26_OVER_OBW99", "width_in_convention"]

#: The −26 dB mask width over the 99% width of the shipped coherent waveform, rounded up: 2648 / 2342
#: from the geometry (`jurisdiction_survey_2026-10-17.md` §1), 1.131.
MASK26_OVER_OBW99 = 1.15


def width_in_convention(occupied_bw_hz: float, convention: str) -> float:
    """The emission width to compare with a limit in ``convention``, from the caller's 99% figure."""
    if convention == "obw99":
        return float(occupied_bw_hz)
    if convention in ("mask26", "ratio26", "necessary"):
        return float(occupied_bw_hz) * MASK26_OVER_OBW99
    raise ValueError(f"unknown bandwidth convention {convention!r}")


@dataclass(frozen=True)
class Jurisdiction:
    code: str
    name: str
    convention: str
    """How the regulator measures width: ``obw99``, ``mask26``, ``ratio26`` or ``necessary``."""
    classes: dict
    """Licence class -> the data-permitted :class:`~radio.band_plan.Segment` tuple for that class."""
    source: str


def _seg(lo_mhz: float, hi_mhz: float, name: str, limit_hz: float | None) -> Segment:
    return Segment(round(lo_mhz * 1e6), round(hi_mhz * 1e6), name, limit_hz, True)


# --- USA: 47 CFR §97.301 (privileges by class), §97.305(c) (RTTY/data segments), §97.307(f)(3)
# (2.8 kHz on HF), (f)(5) (20 kHz on 6 m), (f)(9) (Novice/Technician CW only on 80/40/15 m). ---------
_US_HF_DATA = 2800.0
_US_6M = _seg(50.100, 54.000, "US 6 m RTTY/data", 20_000.0)
#: §97.303(h)(3), §97.307(f)(14): data allowed, 2.8 kHz; the band, not the four discrete channels.
_US_60M = _seg(5.3515, 5.3665, "US 60 m band (not the discrete channels)", 2800.0)
_US_GENERAL = (
    _seg(3.525, 3.600, "US 80 m data (General/Advanced)", _US_HF_DATA),
    _seg(7.025, 7.125, "US 40 m data (General/Advanced)", _US_HF_DATA),
    _seg(10.100, 10.150, "US 30 m data", _US_HF_DATA),
    _seg(14.025, 14.150, "US 20 m data (General/Advanced)", _US_HF_DATA),
    _seg(18.068, 18.110, "US 17 m data", _US_HF_DATA),
    _seg(21.025, 21.200, "US 15 m data (General/Advanced)", _US_HF_DATA),
    _seg(24.890, 24.930, "US 12 m data", _US_HF_DATA),
    _seg(28.000, 28.300, "US 10 m data", _US_HF_DATA),
    _US_60M, _US_6M,
)
_US_EXTRA = (
    _seg(3.500, 3.600, "US 80 m data (Extra)", _US_HF_DATA),
    _seg(7.000, 7.125, "US 40 m data (Extra)", _US_HF_DATA),
    _seg(10.100, 10.150, "US 30 m data", _US_HF_DATA),
    _seg(14.000, 14.150, "US 20 m data (Extra)", _US_HF_DATA),
    _seg(18.068, 18.110, "US 17 m data", _US_HF_DATA),
    _seg(21.000, 21.200, "US 15 m data (Extra)", _US_HF_DATA),
    _seg(24.890, 24.930, "US 12 m data", _US_HF_DATA),
    _seg(28.000, 28.300, "US 10 m data", _US_HF_DATA),
    _US_60M, _US_6M,
)
_US_TECH = (_seg(28.000, 28.300, "US 10 m data (Technician)", _US_HF_DATA), _US_6M)
_US_NOVICE = (_seg(28.000, 28.300, "US 10 m data (Novice)", _US_HF_DATA),)

# --- Canada: RBR-4 Issue 3 (July 2022) Schedule I. No mode sub-bands; HF needs Basic with Honours,
# Basic with Morse, or Advanced; Basic alone is 50 MHz and up. 30 m's 1 kHz refuses this emission. ----
_CA_HF = (
    _seg(1.800, 2.000, "CA 160 m", 6000.0),
    _seg(3.500, 4.000, "CA 80 m", 6000.0),
    _seg(5.3515, 5.3665, "CA 60 m band (C21, not the channels)", 2800.0),
    _seg(7.000, 7.300, "CA 40 m", 6000.0),
    _seg(10.100, 10.150, "CA 30 m (1 kHz)", 1000.0),
    _seg(14.000, 14.350, "CA 20 m", 6000.0),
    _seg(18.068, 18.168, "CA 17 m", 6000.0),
    _seg(21.000, 21.450, "CA 15 m", 6000.0),
    _seg(24.890, 24.990, "CA 12 m", 6000.0),
    _seg(28.000, 29.700, "CA 10 m", 20_000.0),
    _seg(50.000, 54.000, "CA 6 m", 30_000.0),
)
_CA_BASIC = (_seg(50.000, 54.000, "CA 6 m", 30_000.0),)

# --- Australia: Radiocommunications (Amateur Stations) Class Licence 2023, Schedule 2. No mode
# sub-bands; an 8 kHz necessary-bandwidth cap on some segments and a PSD rule above 8 kHz elsewhere,
# taken here as 8 kHz everywhere on HF (stricter). 6 m: 100 kHz on 50-52 MHz. -------------------------
_AU = 8000.0
_AU_FOUNDATION = (
    _seg(3.500, 3.700, "AU 80 m", _AU), _seg(7.000, 7.300, "AU 40 m", _AU),
    _seg(21.000, 21.450, "AU 15 m", _AU), _seg(28.000, 29.700, "AU 10 m", 16_000.0),
)
_AU_STANDARD = _AU_FOUNDATION + (
    _seg(14.000, 14.350, "AU 20 m", _AU), _seg(50.000, 54.000, "AU 6 m", 100_000.0),
)
_AU_ADVANCED = (
    _seg(1.800, 1.875, "AU 160 m", _AU), _seg(3.500, 3.700, "AU 80 m", _AU),
    _seg(3.776, 3.800, "AU 80 m (DX)", _AU), _seg(7.000, 7.300, "AU 40 m", _AU),
    _seg(10.100, 10.150, "AU 30 m", _AU), _seg(14.000, 14.350, "AU 20 m", _AU),
    _seg(18.068, 18.168, "AU 17 m", _AU), _seg(21.000, 21.450, "AU 15 m", _AU),
    _seg(24.890, 24.990, "AU 12 m", _AU), _seg(28.000, 29.700, "AU 10 m", 16_000.0),
    _seg(50.000, 54.000, "AU 6 m", 100_000.0),
)

# --- Germany: AFuV Anlage 1 (BGBl. 2024 I Nr. 175). No mode sub-bands; occupied (99%) bandwidth
# 2.7 kHz on 160-12 m and 60 m, 800 Hz on 30 m, 7 kHz on 10 m below 29 MHz, 12 kHz on 6 m. ----------
_DE = 2700.0
_DE_A = (
    _seg(1.810, 2.000, "DE 160 m", _DE), _seg(3.500, 3.800, "DE 80 m", _DE),
    _seg(5.3515, 5.3665, "DE 60 m", _DE), _seg(7.000, 7.200, "DE 40 m", _DE), _seg(10.100, 10.150, "DE 30 m (800 Hz)", 800.0),
    _seg(14.000, 14.350, "DE 20 m", _DE), _seg(18.068, 18.168, "DE 17 m", _DE),
    _seg(21.000, 21.450, "DE 15 m", _DE), _seg(24.890, 24.990, "DE 12 m", _DE),
    _seg(28.000, 29.000, "DE 10 m", 7000.0), _seg(29.000, 29.700, "DE 10 m (FM)", 40_000.0),
    _seg(50.000, 52.000, "DE 6 m", 12_000.0),
)
_DE_E = (
    _seg(1.810, 2.000, "DE 160 m", _DE), _seg(3.500, 3.800, "DE 80 m", _DE),
    _seg(21.000, 21.450, "DE 15 m", _DE),
    _seg(28.000, 29.000, "DE 10 m", 7000.0), _seg(29.000, 29.700, "DE 10 m (FM)", 40_000.0),
)
_DE_N = (_seg(28.000, 29.000, "DE 10 m", 7000.0), _seg(29.000, 29.700, "DE 10 m (FM)", 40_000.0))

JURISDICTIONS: dict[str, Jurisdiction] = {
    "US": Jurisdiction("US", "United States (FCC Part 97)", "ratio26",
                       {"extra": _US_EXTRA, "advanced": _US_GENERAL, "general": _US_GENERAL,
                        "technician": _US_TECH, "novice": _US_NOVICE},
                       "47 CFR §§97.3, 97.301, 97.305, 97.307 (eCFR, 2026-10-01)"),
    "CA": Jurisdiction("CA", "Canada (ISED RBR-4)", "mask26",
                       {"basic": _CA_BASIC, "basic_honours": _CA_HF, "basic_morse": _CA_HF,
                        "advanced": _CA_HF},
                       "RBR-4 Issue 3, July 2022, §4 and Schedule I"),
    "AU": Jurisdiction("AU", "Australia (ACMA class licence)", "necessary",
                       {"foundation": _AU_FOUNDATION, "standard": _AU_STANDARD,
                        "advanced": _AU_ADVANCED},
                       "Radiocommunications (Amateur Stations) Class Licence 2023, Schedule 2"),
    "DE": Jurisdiction("DE", "Germany (AFuV)", "obw99",
                       {"a": _DE_A, "e": _DE_E, "n": _DE_N},
                       "AFuV Anlage 1, BGBl. 2024 I Nr. 175"),
}
