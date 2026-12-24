"""Is this dial legal, and is it somewhere we may key? One place, checked every time.

**Why this module exists.** On 2026-09-21 an ad-hoc diagnostic script swept SWR
across bands by keying a tone at 14.050, 14.118, 14.300, 7.100 and 28.500 MHz.
Two of those were wrong and nothing stopped it:

* **14.050 MHz is the CW-exclusive segment** (14.000-14.070). A tone went out in it.
* **14.300 MHz is the Maritime Mobile Service Net**, an international emergency
  traffic frequency. A tone went out there too, and then the un-key failed and
  the transmitter stuck keyed on it.

The band-plan research existed. It was written up the same morning, and
`scripts/run_active_sounding.py` already refused out-of-spec emissions. The
failure was that the check lived *inside one script*, so a throwaway that talked
to the rig directly bypassed every bit of it. **Any path that can key must come
through here.**

Segments are the JARL band plan in force since 2023-09-25 (告示第80号;
`docs/reference/field_campaign_v03.md` §Stage 4a carries the research and its
sources). 狭帯域 means 占有周波数帯幅 <= 3 kHz (A3E を除く), which is the 99%
power bandwidth and not the -26 dB width.

**Coverage is HF plus 6 m.** 144 MHz and above are deliberately absent: this
station's waveform and its rigs are HF/50 MHz, and a segment table that guesses
at bands nobody has researched is worse than a refusal. A dial outside every
listed segment is refused, which is the intended failure — if a band is needed,
research it and add it here rather than loosening the check.

This is a **safety interlock, not a licence interpretation**. It is deliberately
stricter than the law in places — it refuses calling and emergency frequencies
that are perfectly legal to transmit on — because an unattended harness keying
into the DX calling frequency is a different thing from an operator choosing to.
"""
from __future__ import annotations

from dataclasses import dataclass

__all__ = ["Segment", "KEEP_OUT", "MODE_MAX_HZ", "JA_SEGMENTS", "STATION_OBW_HZ",
           "STATION_EMISSION_SPAN_HZ", "DialRange", "classify", "check_transmit", "usable_dial_ranges",
           "suggest_dial"]


#: 占有周波数帯幅 of this waveform — the **99% power** bandwidth, measured over 20 000
#: symbols of continuous modulation (`scripts/run_rolloff_sweep.py`), not the nominal
#: `symbol_rate*(1+beta)` and not the -26 dB width. One number, one home: this must stay
#: equal to `scripts.run_active_sounding.MEASURED_OBW_HZ`, and a test asserts it.
#: 2798.0 until the 2026-09-21 narrowing of the symbol rate to 2000 Bd. Moved here from the
#: station (2026-12-06) so the operator UI's frequency selector checks the same emission the
#: station keys without importing the station.
STATION_OBW_HZ = 2336.0

#: How far above the dial a USB data emission reaches. The band-plan check uses this
#: rather than the occupied bandwidth so that a dial just inside a band edge is refused.
STATION_EMISSION_SPAN_HZ = 3000.0


@dataclass(frozen=True)
class Segment:
    """One band-plan segment: `[lo_hz, hi_hz)` and what may be sent in it."""

    lo_hz: float
    hi_hz: float
    name: str
    max_obw_hz: float | None
    """`None` = 全電波型式, no occupied-bandwidth limit."""
    data_ok: bool
    """False for CW-exclusive segments."""


#: The HF segments this station can reach, JARL plan of 2023-09-25.
JA_SEGMENTS: tuple[Segment, ...] = (
    Segment(1_810_000, 1_825_000, "1.8 MHz CW 専用", 3000.0, False),
    Segment(1_825_000, 1_875_000, "1.8 MHz 狭帯域", 3000.0, True),
    Segment(3_500_000, 3_530_000, "3.5 MHz CW 専用", 3000.0, False),
    Segment(3_530_000, 3_580_000, "3.5 MHz 狭帯域の全電波型式", 3000.0, True),
    Segment(3_662_000, 3_687_000, "3.6 MHz 狭帯域の全電波型式", 3000.0, True),
    Segment(3_702_000, 3_716_000, "3.7 MHz 狭帯域", 3000.0, True),
    Segment(3_745_000, 3_770_000, "3.7 MHz 狭帯域", 3000.0, True),
    Segment(3_791_000, 3_805_000, "3.8 MHz 狭帯域", 3000.0, True),
    Segment(7_000_000, 7_030_000, "7 MHz CW 専用", 3000.0, False),
    Segment(7_030_000, 7_200_000, "7 MHz 狭帯域の全電波型式", 3000.0, True),
    Segment(10_100_000, 10_120_000, "10 MHz CW 専用", 2000.0, False),
    Segment(10_120_000, 10_150_000, "10 MHz 狭帯域の全電波型式 (OBW<=2k)", 2000.0, True),
    Segment(14_000_000, 14_070_000, "14 MHz CW 専用", 3000.0, False),
    Segment(14_070_000, 14_100_000, "14 MHz CW・狭帯域データ", 3000.0, True),
    Segment(14_100_000, 14_350_000, "14 MHz 狭帯域の全電波型式", 3000.0, True),
    Segment(18_068_000, 18_080_000, "18 MHz CW 専用", 3000.0, False),
    Segment(18_080_000, 18_168_000, "18 MHz 狭帯域の全電波型式", 3000.0, True),
    Segment(21_000_000, 21_070_000, "21 MHz CW 専用", 3000.0, False),
    Segment(21_070_000, 21_150_000, "21 MHz CW・狭帯域データ", 3000.0, True),
    Segment(21_150_000, 21_450_000, "21 MHz 狭帯域の全電波型式", 3000.0, True),
    Segment(24_890_000, 24_920_000, "24 MHz CW 専用", 3000.0, False),
    Segment(24_920_000, 24_930_000, "24 MHz CW・狭帯域データ", 3000.0, True),
    Segment(24_930_000, 24_990_000, "24 MHz 狭帯域の全電波型式", 3000.0, True),
    Segment(28_000_000, 28_070_000, "28 MHz CW 専用", 3000.0, False),
    Segment(28_070_000, 28_200_000, "28 MHz CW・狭帯域データ", 3000.0, True),
    Segment(28_200_000, 29_000_000, "28 MHz 狭帯域の全電波型式", 3000.0, True),
    Segment(29_000_000, 29_300_000, "29 MHz 全電波型式", None, True),
    # 50 MHz, added 2026-09-21 for the 6 m two-station field day. Without these the
    # station refused 6 m outright ("outside every amateur segment"), which would have
    # blocked the FTX-1F <-> IC-7300 exchange work the project depends on.
    # JARL plan in force 2023-09-25: 50.00-50.07 CW 専用 (EME を除く),
    # 50.07-51.00 狭帯域の全電波型式, 51.00-52.90 全電波型式,
    # 52.90-54.00 全電波型式 (実験・研究用).
    Segment(50_000_000, 50_070_000, "50 MHz CW 専用 (EME を除く)", 3000.0, False),
    Segment(50_070_000, 51_000_000, "50 MHz 狭帯域の全電波型式", 3000.0, True),
    Segment(51_000_000, 52_900_000, "51 MHz 全電波型式", None, True),
    Segment(52_900_000, 54_000_000, "52.9 MHz 全電波型式 (実験・研究用)", None, True),
)

#: Frequencies an automated harness must never key on, even where it is legal.
#: Each is `(lo_hz, hi_hz, why, reserved_for)` and the guard band is deliberately
#: wide: our emission runs dial..dial+3 kHz, and near-misses matter on these.
#:
#: ``reserved_for`` names the emission the range exists FOR, or ``None`` when the
#: range is unconditional. It exists because this table models **position and
#: width** and nothing else, so it could not distinguish Fractor's 2648 Hz
#: waveform landing on 14.074 -- which must never happen -- from a conforming
#: 50 Hz FT8 signal on 14.074, which is what that sub-band is for. The station
#: transmits FT8 deliberately to measure its own footprint (`scripts/ft8_probe.py`).
#:
#: **The exemption is narrow by construction.** `check_transmit` honours it only
#: when the caller declares the same mode AND the whole emission fits inside the
#: range, so declaring ``emission_mode="FT8"`` while keying 2648 Hz is still
#: refused -- 2648 Hz does not fit in 14.070-14.078. The only thing it permits is
#: an emission that is genuinely the mode the sub-band was set aside for.
#:
#: Ranges with ``reserved_for=None`` -- emergency traffic, DX calling, the NCDXF
#: beacon chain -- cannot be declared into at all. Owner gate, 2026-09-23.
#: The widest emission that may still call itself each reserved mode, in Hz.
#:
#: Without this the exemption in `check_transmit` is a bypass, and the falsifier
#: caught it: the FT8 guard band is 8 kHz wide, so Fractor's 2648 Hz waveform
#: **fits inside it** and "fits inside the reserved range" permitted exactly the
#: emission the range exists to exclude. Fitting the guard band is not the same
#: as being the mode.
#:
#: The bounds are generous against each mode's real occupancy -- FT8 is 8 tones
#: at 6.25 Hz (~50 Hz), FT4 at 20.833 Hz (~90 Hz), MSK144 is 1 kHz wide -- because
#: they exist to separate a narrow signal from a 2.6 kHz one, not to police a
#: conforming transmitter to the hertz.
MODE_MAX_HZ: dict[str, float] = {
    "FT8": 100.0,
    "FT4": 150.0,
    "MSK144": 1500.0,
}

KEEP_OUT: tuple[tuple[float, float, str, str | None], ...] = (
    (14_295_000, 14_305_000, "14.300 Maritime Mobile Service Net / emergency traffic", None),
    (14_195_000, 14_205_000, "14.200 DX calling", None),
    (14_070_000, 14_078_000, "14.074 FT8", "FT8"),
    (14_078_000, 14_084_000, "14.080 FT4", "FT4"),
    (14_098_000, 14_102_000, "14.100 NCDXF beacon chain", None),
    (7_072_000, 7_078_000, "7.074 FT8", "FT8"),
    (7_045_000, 7_051_000, "7.0475 FT4", "FT4"),
    (7_098_000, 7_105_000, "7.100 IARU R3 emergency centre-of-activity", None),
    (1_838_000, 1_842_000, "1.840 FT8", "FT8"),
    (3_570_000, 3_576_000, "3.573 FT8", "FT8"),
    (10_134_000, 10_138_000, "10.136 FT8", "FT8"),
    (10_138_000, 10_142_000, "10.140 FT4", "FT4"),
    (18_098_000, 18_102_000, "18.100 FT8", "FT8"),
    (18_102_000, 18_106_000, "18.104 FT4", "FT4"),
    (21_072_000, 21_078_000, "21.074 FT8", "FT8"),
    (24_913_000, 24_919_000, "24.915 FT8", "FT8"),
    (28_072_000, 28_078_000, "28.074 FT8", "FT8"),
    (28_178_000, 28_184_000, "28.180 FT4", "FT4"),
    (28_198_000, 28_202_000, "28.200 IBP beacons / emergency", None),
    (50_105_000, 50_115_000, "50.110 international DX calling", None),
    (50_255_000, 50_265_000, "50.260 MSK144 meteor scatter", "MSK144"),
    (50_310_000, 50_316_000, "50.313 FT8", "FT8"),
    (50_320_000, 50_326_000, "50.323 FT8 DXpedition", "FT8"),
)


def classify(dial_hz: float) -> Segment | None:
    """The segment a dial sits in, or `None` if it is outside every amateur band."""
    for seg in JA_SEGMENTS:
        if seg.lo_hz <= dial_hz < seg.hi_hz:
            return seg
    return None


#: The rules an undeclared station keys under (owner 2026-10-24, release checklist 7a, option A):
#: only where every plan this station knows permits it, each measured its own way. Japan's plan was
#: the silent default before, which let an undeclared US station key data in US phone segments
#: (14.150-14.350, 7.125-7.200 MHz).
COMMON = "COMMON"
#: In :data:`COMMON`, each non-Japan plan at its full licence class: below it the plans share no HF data
#: segment at all (Canada's Basic has none), so an undeclared station assumes a full licence, as a
#: declared jurisdiction without a class cannot.
COMMON_CLASSES = {"US": "extra", "CA": "advanced", "AU": "advanced", "DE": "a"}


def declared_jurisdiction() -> str | None:
    """``FRACTOR_JURISDICTION`` from the environment; ``None`` (= :data:`COMMON`) when unset or empty.

    Every keying tool passes this, so one setting declares all of them. It reads the environment
    only: each tool's ``main`` loads ``.env`` first (`radio.station_env.load_dotenv`), as the station
    does. Loading it here would be a side effect inside a safety check, and it once re-imported a
    developer's callsign into a test that had deliberately gone without one."""
    import os

    value = os.environ.get("FRACTOR_JURISDICTION", "").strip()
    return value or None


def check_transmit(dial_hz: float, occupied_bw_hz: float,
                   emission_span_hz: float | None = None,
                   emission_mode: str | None = None,
                   jurisdiction: str | None = None, licence_class: str | None = None) -> list[str]:
    """Reasons this station must not key here. Empty list means it may.

    ``jurisdiction`` picks the rules (O-jur, owner GO 2026-10-17). Unset (``None`` or empty) is
    :data:`COMMON`: every plan below must pass (owner 2026-10-24). ``"JA"`` is :data:`JA_SEGMENTS`.
    Any other code reads :mod:`radio.jurisdictions` for the data segments of ``licence_class``,
    with the width measured the way that regulator measures it. A jurisdiction or class not in
    the tables refuses.

    `occupied_bw_hz` is 占有周波数帯幅 — the **99% power** bandwidth.
    `emission_span_hz` is how far above the dial the emission reaches (a USB
    data signal occupies dial..dial+bandwidth); defaults to `occupied_bw_hz`.
    `emission_mode` names what is actually being transmitted — see check 5.

    Checks, in the order they bite:

    1. the dial is inside an amateur segment at all;
    2. the **whole emission**, not just the dial, stays inside that segment —
       a dial 1 kHz below a band edge puts most of the signal outside it;
    3. the segment permits data (not CW-exclusive);
    4. the occupied bandwidth fits the segment's limit;
    5. neither the dial nor the emission overlaps a `KEEP_OUT` range, **unless**
       that range is reserved for the mode being sent and the whole emission
       fits inside it.

    On check 5's exemption (owner gate, 2026-09-23). `KEEP_OUT` models position
    and width only, so before this it could not tell Fractor's 2648 Hz waveform
    landing on 14.074 from a conforming 50 Hz FT8 signal on 14.074 — and the
    station sends the latter deliberately, to measure its own footprint
    (`scripts/ft8_probe.py`). Both conditions are required and the second is what
    keeps the declaration from being a bypass: an emission wider than the
    watering hole cannot fit inside it, so ``emission_mode="FT8"`` with a 2648 Hz
    signal is refused exactly as before. Ranges carrying ``reserved_for=None`` —
    emergency traffic, DX calling, the beacon chains — admit no declaration at all.

    **A declared mode is a claim about the emission, and this function cannot
    verify it.** The caller must have established it independently; `ft8_probe`
    does so by requiring WSJT-X's own decoder to read its rendered audio back
    before the radio is opened.
    """
    span = emission_span_hz if emission_span_hz is not None else occupied_bw_hz
    top = dial_hz + span
    code = (jurisdiction or COMMON).strip().upper() or COMMON
    if code == COMMON:
        return _check_common(dial_hz, occupied_bw_hz, span, emission_mode)
    if code != "JA":
        return _check_elsewhere(dial_hz, occupied_bw_hz, span, top, emission_mode, code,
                                licence_class)
    problems: list[str] = []

    seg = classify(dial_hz)
    if seg is None:
        return [f"{dial_hz / 1e6:.6f} MHz is outside every amateur segment this "
                f"station may use"]
    if top > seg.hi_hz:
        problems.append(
            f"the emission reaches {top / 1e6:.6f} MHz, past the top of "
            f"{seg.name} ({seg.hi_hz / 1e6:.6f}) — the dial fits but the signal "
            f"does not")
    if not seg.data_ok:
        problems.append(f"{seg.name} is CW-exclusive; no data emission belongs there")
    if seg.max_obw_hz is not None and occupied_bw_hz > seg.max_obw_hz:
        problems.append(
            f"occupied bandwidth {occupied_bw_hz:.0f} Hz (99% power) exceeds "
            f"{seg.name}'s {seg.max_obw_hz:.0f} Hz limit")
    return problems + _keep_out_problems(dial_hz, top, span, emission_mode)


def _check_common(dial_hz: float, occupied_bw_hz: float, span: float,
                  emission_mode: str | None) -> list[str]:
    """:func:`check_transmit` under :data:`COMMON`: Japan's plan and each of :data:`COMMON_CLASSES`."""
    problems: list[str] = []
    rules = [("JA", None)] + list(COMMON_CLASSES.items())
    for code, cls in rules:
        for p in check_transmit(dial_hz, occupied_bw_hz, emission_span_hz=span,
                                emission_mode=emission_mode, jurisdiction=code, licence_class=cls):
            line = f"no jurisdiction declared, so every plan must allow it; {code}: {p}"
            if line not in problems:
                problems.append(line)
    return problems


def _keep_out_problems(dial_hz: float, top: float, span: float,
                       emission_mode: str | None) -> list[str]:
    """Check 5 of :func:`check_transmit`: the :data:`KEEP_OUT` ranges, in every jurisdiction."""
    problems: list[str] = []
    declared = (emission_mode or "").strip().upper()
    for lo, hi, why, reserved_for in KEEP_OUT:
        if not (dial_hz < hi and top > lo):
            continue
        if reserved_for is not None and declared == reserved_for.upper():
            widest = MODE_MAX_HZ.get(declared)
            if widest is not None and span > widest:
                problems.append(
                    f"the emission is declared {declared} but is {span:.0f} Hz "
                    f"wide, past the {widest:.0f} Hz a {declared} signal can be — "
                    f"declaring a mode does not make a wide emission narrow "
                    f"({why})")
            elif not (lo <= dial_hz and top <= hi):
                problems.append(
                    f"the emission is declared {declared} but spans "
                    f"{dial_hz / 1e6:.4f}-{top / 1e6:.4f} MHz, which does not fit "
                    f"inside {why} ({lo / 1e6:.4f}-{hi / 1e6:.4f} MHz) — a mode "
                    f"declaration does not widen the sub-band it is made for")
            elif widest is None:
                problems.append(
                    f"{why} is reserved for {reserved_for}, but this station has "
                    f"no width bound for that mode, so the claim cannot be checked")
            else:
                continue                # narrow enough to be the mode, and in its home
            continue
        problems.append(f"the emission overlaps {why} "
                        f"({lo / 1e6:.4f}-{hi / 1e6:.4f} MHz)")
    return problems


def _check_elsewhere(dial_hz: float, occupied_bw_hz: float, span: float, top: float,
                     emission_mode: str | None, code: str,
                     licence_class: str | None) -> list[str]:
    """:func:`check_transmit` for a jurisdiction other than Japan (`radio.jurisdictions`)."""
    from radio.jurisdictions import JURISDICTIONS, width_in_convention
    j = JURISDICTIONS.get(code)
    if j is None:
        return [f"jurisdiction {code!r} is not in this station's tables "
                f"(radio/jurisdictions.py knows {sorted(JURISDICTIONS) + ['JA']}); it refuses "
                f"rather than guess"]
    cls = (licence_class or "").strip().lower()
    segs = j.classes.get(cls)
    if segs is None:
        return [f"{j.name}: licence class {licence_class!r} is not one of {sorted(j.classes)}; "
                f"the station refuses rather than guess"]
    seg = next((s for s in segs if s.lo_hz <= dial_hz < s.hi_hz), None)
    if seg is None:
        return [f"{dial_hz / 1e6:.6f} MHz is outside every {j.code} data segment for the "
                f"{cls} class that this station knows"]
    problems: list[str] = []
    if top > seg.hi_hz:
        problems.append(
            f"the emission reaches {top / 1e6:.6f} MHz, past the top of {seg.name} "
            f"({seg.hi_hz / 1e6:.6f}) — the dial fits but the signal does not")
    width = width_in_convention(occupied_bw_hz, j.convention)
    if seg.max_obw_hz is not None and width > seg.max_obw_hz:
        problems.append(
            f"the emission is {width:.0f} Hz wide by {j.code}'s {j.convention} convention, past "
            f"{seg.name}'s {seg.max_obw_hz:.0f} Hz limit")
    return problems + _keep_out_problems(dial_hz, top, span, emission_mode)



# --- the dials an operator may pick (the UI's frequency selector, owner 2026-12-06) --------------- #

@dataclass(frozen=True)
class DialRange:
    """A run of dials, ``lo_hz`` to ``hi_hz`` inclusive on a :data:`DIAL_STEP_HZ` grid, where
    :func:`check_transmit` passes for the station's emission; ``band`` is `radio.antenna.band_of`'s name."""

    band: str
    lo_hz: int
    hi_hz: int


#: The selector's dial grid. A range is the set of grid dials that pass, so its ends are
#: within one step of the true edge and always inside it.
DIAL_STEP_HZ = 1000


def _candidate_segments() -> list[Segment]:
    from radio.jurisdictions import JURISDICTIONS  # noqa: PLC0415 -- it imports Segment from here
    segs = list(JA_SEGMENTS)
    for j in JURISDICTIONS.values():
        for cls_segs in j.classes.values():
            segs.extend(cls_segs)
    return segs


_RANGES_CACHE: dict[tuple, tuple[DialRange, ...]] = {}


def usable_dial_ranges(jurisdiction: str | None = None, licence_class: str | None = None,
                       occupied_bw_hz: float = STATION_OBW_HZ,
                       emission_span_hz: float = STATION_EMISSION_SPAN_HZ) -> tuple[DialRange, ...]:
    """Every dial range where this station may key under ``jurisdiction`` and ``licence_class``.

    Derived from :func:`check_transmit` itself, grid dial by grid dial, rather than from the
    segment tables, so the selector cannot offer a dial the keying interlock would refuse:
    the keep-out ranges, the emission's span past a segment top and each regulator's width
    convention all come out of the one check. Unset jurisdiction is :data:`COMMON`, as there.
    """
    key = ((jurisdiction or "").strip().upper(), (licence_class or "").strip().lower(),
           float(occupied_bw_hz), float(emission_span_hz))
    hit = _RANGES_CACHE.get(key)
    if hit is not None:
        return hit
    from radio.antenna import band_of  # noqa: PLC0415 -- band edges live with the antenna interlock
    step = DIAL_STEP_HZ
    ok: set[int] = set()
    for seg in _candidate_segments():
        dial = -(-int(seg.lo_hz) // step) * step
        while dial < seg.hi_hz:
            if dial not in ok and not check_transmit(dial, occupied_bw_hz, emission_span_hz=emission_span_hz,
                                                     jurisdiction=jurisdiction or None,
                                                     licence_class=licence_class or None):
                ok.add(dial)
            dial += step
    out: list[DialRange] = []
    run_lo = prev = None
    for d in sorted(ok) + [None]:
        if d is not None and prev is not None and d == prev + step and band_of(d) == band_of(prev):
            prev = d
            continue
        if run_lo is not None and band_of(run_lo) is not None:
            # a dial on no band the antenna interlock knows (the US 60 m channels' band) is not offered:
            # the interlock could not clear a tune there
            out.append(DialRange(band_of(run_lo), run_lo, prev))
        run_lo = prev = d
    _RANGES_CACHE[key] = tuple(out)
    return _RANGES_CACHE[key]


def suggest_dial(ranges: tuple[DialRange, ...] | list[DialRange], band: str) -> int | None:
    """A starting dial on ``band``: the middle of its widest usable range, on a 5 kHz grid where the range allows;
    ``None`` when the band has none."""
    mine = [r for r in ranges if r.band == band]
    if not mine:
        return None
    r = max(mine, key=lambda r: r.hi_hz - r.lo_hz)
    mid = (r.lo_hz + r.hi_hz) // 2
    return max(r.lo_hz, min(r.hi_hz, mid - mid % 5000))
