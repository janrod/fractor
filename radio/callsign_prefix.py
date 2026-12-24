"""Whose band plan does a callsign answer to? Its ITU call-sign series, for the jurisdictions this station knows.

The operator UI warns when the dial suits this station's band plan but not the called station's (owner 2026-12-06):
the called station replies on the same dial, under its own administration's rules. The administration is the ITU
international call-sign series the callsign's prefix falls in (ITU Radio Regulations Appendix 42, the Table of
Allocation of International Call Sign Series); WSJT-X and the loggers resolve a call to a DXCC entity through AD1C's
`cty.dat` instead, but a DXCC entity is an award territory, and the rules that apply on the air are the
administration's, which the ITU series names directly.

Only the administrations with a band plan in `radio.band_plan` / `radio.jurisdictions` are listed (Japan, the USA,
Canada, Australia, Germany): for any other the answer is "unknown", and the UI says it cannot check, rather than
guess. Each series below is the whole ITU allocation for that administration, three-character series written as
ranges of their first two characters.

A portable designator decides the location: ``VE3/W1ABC`` operates under Canada, ``W1ABC/VE3`` too; the operating
suffixes (``/P``, ``/M``, ``/QRP``, ...) and a call-area digit (``/7``) keep the home administration. ``/MM`` and
``/AM`` (maritime and aeronautical mobile) answer to no national plan here, so they are unknown.
"""
from __future__ import annotations

import re

__all__ = ["ITU_SERIES", "COUNTRY_NAMES", "CALL_ADJECTIVES", "jurisdiction_of", "location_prefix"]

#: Administration code (as in `radio.jurisdictions`, plus ``JA``) -> its ITU series, as (first, last) two-character
#: ranges inclusive; a one-letter entry covers every series starting with that letter.
ITU_SERIES: dict[str, tuple[tuple[str, str], ...]] = {
    "JA": (("JA", "JS"), ("7J", "7N"), ("8J", "8N")),
    "US": (("K", "K"), ("N", "N"), ("W", "W"), ("AA", "AL")),
    "CA": (("CF", "CK"), ("CY", "CZ"), ("VA", "VG"), ("VO", "VO"), ("VX", "VY"), ("XJ", "XO")),
    "AU": (("AX", "AX"), ("VH", "VN"), ("VZ", "VZ")),
    "DE": (("DA", "DR"), ("Y2", "Y9")),
}

COUNTRY_NAMES = {"JA": "Japan", "US": "the USA", "CA": "Canada", "AU": "Australia", "DE": "Germany"}
#: How a call from each administration is named in prose ("a US call").
CALL_ADJECTIVES = {"JA": "a Japanese", "US": "a US", "CA": "a Canadian", "AU": "an Australian", "DE": "a German"}

#: Suffixes that describe how the station operates, not where (they keep the home administration).
_OPERATING_SUFFIXES = {"P", "M", "QRP", "QRPP", "A", "R", "LH", "J"}
_NO_NATIONAL_PLAN = {"MM", "AM"}


def location_prefix(call: str) -> str | None:
    """The part of a callsign that names where it operates: the home call, or a portable prefix; ``None`` at sea or
    in the air (``/MM``, ``/AM``)."""
    parts = [p for p in (call or "").strip().upper().split("/") if p]
    if not parts:
        return None
    if any(p in _NO_NATIONAL_PLAN for p in parts[1:]):
        return None
    parts = [p for k, p in enumerate(parts) if k == 0 or (p not in _OPERATING_SUFFIXES and not p.isdigit())]
    if len(parts) == 1:
        return parts[0]
    # a portable designator: the shorter part is the location's prefix (VE3/W1ABC, W1ABC/VE3, JA/KH0XYZ)
    return min(parts, key=len)


def _series_match(prefix: str, first: str, last: str) -> bool:
    n = len(first)
    head = prefix[:n]
    return len(head) == n and first <= head <= last


def jurisdiction_of(call: str) -> str | None:
    """The administration code whose band plan a callsign operates under (``JA``, ``US``, ``CA``, ``AU``, ``DE``), or
    ``None`` when it is another administration's, at sea or in the air, or not a callsign."""
    where = location_prefix(call)
    if not where or not re.match(r"^[A-Z0-9]{1,}$", where):
        return None
    for code, series in ITU_SERIES.items():
        if any(_series_match(where, a, b) for a, b in series):
            return code
    return None
