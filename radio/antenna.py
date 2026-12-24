"""Which band is the antenna on the rig built for? Refuse to tune or key any other.

**Why this module exists.** On 2026-09-27 a session moved the IC-7300 from 15 m to 10 m on its
own and keyed a 4 s tone and two 13 s FT8 CQs into a single-band 15 m whip. The owner measured
just under 3:1 at the whip; the rig's internal tuner absorbed it and its CAT SWR read 1.00, so
nothing the software could see objected. Every check in :mod:`radio.band_plan` passed — the
dials were legal — because the band plan knows what the *law* allows, not what the *antenna*
can take. This is the second fact, and it lives in the station's configuration because only
the operator knows which antenna is connected (``docs/reference/bench_inventory.md``).

**The rule (owner gate 2026-09-28).** ``FRACTOR_ANTENNA_BAND`` (``.env`` or the environment)
names the connected antenna:

* **unset or empty** — refuse to key, and refuse to tune the rig to any dial. A station that
  cannot say what it is connected to does not transmit.
* **one band** (``15m``, ``40m`` …) — only dials inside that band. Single-band whips and the
  variable 10/6 m antenna are both one band at a time: the variable antenna is reconfigured by
  hand per band, so it is declared as the band it is currently set for.
* ``multiband`` — a random wire or similar through a tuner. Any band, but the **first key-down
  on every band is preceded by an ATU tune** through CAT (Hamlib ``G TUNE``); a tune that fails
  or that the rig cannot perform refuses the key-down.
* ``dummy`` — a dummy load (the bench's normal state). Any band, no tune. Declaring ``dummy``
  with an antenna connected defeats the interlock exactly as declaring the wrong band would;
  it is a statement the operator makes, like the callsign.

Anything else is refused as unrecognised rather than guessed at.

This sits beside :func:`radio.band_plan.check_transmit`, not inside it: ``check_transmit`` is
also the pure legality check the channel planner and the waveform code run with no radio, and
an environment-dependent refusal there would make legality depend on which antenna happens to
be connected. Every path that tunes or keys a rig calls both, on the dial the rig reads back
(``scripts/tests/test_antenna_interlock.py`` asserts the keying paths do).
"""
from __future__ import annotations

import os

__all__ = ["ANTENNA_ENV", "MULTIBAND", "DUMMY", "BANDS", "band_of", "antenna_setting",
           "check_antenna", "AntennaGuard"]

ANTENNA_ENV = "FRACTOR_ANTENNA_BAND"
MULTIBAND = "multiband"
DUMMY = "dummy"

#: Amateur HF + 6 m band edges, Hz (ITU Region 3 allocations; wider than any segment in
#: ``band_plan.JA_SEGMENTS``, which stays the legality check). A dial is on a band if it is
#: inside these edges.
BANDS: dict[str, tuple[float, float]] = {
    "160m": (1_800_000.0, 2_000_000.0),
    "80m": (3_500_000.0, 4_000_000.0),
    "40m": (7_000_000.0, 7_300_000.0),
    "30m": (10_100_000.0, 10_150_000.0),
    "20m": (14_000_000.0, 14_350_000.0),
    "17m": (18_068_000.0, 18_168_000.0),
    "15m": (21_000_000.0, 21_450_000.0),
    "12m": (24_890_000.0, 24_990_000.0),
    "10m": (28_000_000.0, 29_700_000.0),
    "6m": (50_000_000.0, 54_000_000.0),
}


def band_of(dial_hz: float) -> str | None:
    """The band a dial is on, or ``None`` outside every band in :data:`BANDS`."""
    for name, (lo, hi) in BANDS.items():
        if lo <= float(dial_hz) < hi:
            return name
    return None


def antenna_setting(value: str | None = None) -> str:
    """The declared antenna, normalised (``""`` when unset). ``value`` overrides the env."""
    raw = os.environ.get(ANTENNA_ENV, "") if value is None else value
    return raw.strip().lower()


def check_antenna(dial_hz: float, setting: str | None = None) -> list[str]:
    """Reasons the connected antenna must not be tuned to or keyed on ``dial_hz``.

    Empty means it may. ``multiband`` passes here; its tune-on-band-change requirement is
    :class:`AntennaGuard`'s, because it needs the rig.
    """
    s = antenna_setting(setting)
    band = band_of(dial_hz)
    where = f"{float(dial_hz) / 1e6:.6f} MHz ({band or 'outside every band'})"
    if not s:
        return [f"{ANTENNA_ENV} is not set, so this station does not know which antenna is "
                f"connected; refusing to tune or key {where}. Set it in .env to the band "
                f"the connected antenna is built or set for (e.g. 15m), to '{MULTIBAND}' for "
                f"a tuned random wire, or to '{DUMMY}' for a dummy load"]
    if s in (MULTIBAND, DUMMY):
        return [] if band is not None else [f"{where} is on no amateur band"]
    if s not in BANDS:
        return [f"{ANTENNA_ENV}={s!r} is not a band this station knows "
                f"({', '.join(BANDS)}, {MULTIBAND}, {DUMMY}); refusing to key"]
    if band != s:
        return [f"the connected antenna is declared for {s} ({ANTENNA_ENV}) and {where} is "
                f"not on it. A band change needs the antenna changed first and "
                f"{ANTENNA_ENV} updated; the rig's SWR reads after its internal tuner and "
                f"cannot see a mismatched antenna"]
    return []


class AntennaGuard:
    """Per-process interlock state: the check, plus ``multiband``'s tune on band change.

    Call :meth:`before_tune` with the dial you are about to command (before ``set_frequency``:
    a rig must not even be retuned to a band its antenna is not for), and :meth:`before_key`
    with the dial the rig **reads back**, before the first key-down there. Both raise
    ``RuntimeError`` rather than return a refusal, so a caller cannot ignore one.

    For ``multiband`` the first :meth:`before_key` on each band runs the rig's ATU tune (the
    tune itself emits a carrier on the read-back dial, which the caller has already cleared
    through the band plan). No band is taken as tuned at start: this process cannot know what
    the tuner last matched.
    """

    def __init__(self, setting: str | None = None):
        self._setting = setting
        self.tuned_band: str | None = None
        self.tunes = 0

    @property
    def setting(self) -> str:
        return antenna_setting(self._setting)

    def before_tune(self, dial_hz: float) -> None:
        problems = check_antenna(dial_hz, self._setting)
        if problems:
            raise RuntimeError("antenna interlock: " + "; ".join(problems))

    def before_key(self, rig, dial_hz: float) -> None:
        self.before_tune(dial_hz)
        if self.setting != MULTIBAND:
            return
        band = band_of(dial_hz)
        if band == self.tuned_band:
            return
        tune = getattr(rig, "tune", None)
        if tune is None:
            raise RuntimeError(f"antenna interlock: {ANTENNA_ENV}={MULTIBAND} requires an ATU "
                               f"tune on every band change and this rig interface cannot tune; "
                               f"refusing to key {band}")
        try:
            tune()
        except Exception as e:                                   # noqa: BLE001
            raise RuntimeError(f"antenna interlock: the ATU tune on {band} failed ({e}); "
                               f"refusing to key") from e
        self.tuned_band = band
        self.tunes += 1
