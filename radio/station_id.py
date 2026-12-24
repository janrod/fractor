"""Station identification: a CW identifier, and the timer that says when it is due.

**Why this exists.** Backlog A8, `docs/reference/prd_station_identification.md`: the
sounding harness (`scripts/run_active_sounding.py`) keyed 63 sessions without putting a
callsign in the emission at all. Its payload is `rng.integers(0, 2, k)` seeded on
`(PAYLOAD_SEED, rung, index)`, and the receiver scores a decode by matching those exact
bits — so the callsign cannot go *inside* the data without invalidating every comparison
against the existing corpus. The owner gate of 2026-09-24 took **option A** for the
harness: a separate CW identifier keyed alongside the data, leaving the data waveform
bit-identical.

**Baseline copied.** A Morse identifier is the standing practice for digital and
unattended stations (repeaters, beacons), and ARDOP carries one beside its FSK ID frame.
ARDOP's interval is **600 s** (`docs/reference/prior_art_arq.md`, A8), which is the
constant here. Timing is the PARIS standard: one unit is ``1.2 / wpm`` seconds, a dash is
three units, the gap inside a character one, between characters three, between words seven.

**Not a ruling on the law.** This module makes the station *able* to identify on a
schedule. Whether that schedule, this text or this emission (a keyed audio tone through an
SSB transmitter) satisfies a given jurisdiction is the licensee's determination, recorded in
the PRD, not something code can establish. The interval is ARDOP's, not a legal figure.

Pure NumPy, no hardware: everything here is testable offline, and the keying — which must go
through the same PTT path and `radio.band_plan.check_transmit` on the read-back dial as the
data does — lives with the caller that owns the rig.
"""
from __future__ import annotations

import os
import re
import time
from typing import Callable

import numpy as np

__all__ = [
    "ID_INTERVAL_S", "CW_WPM", "CW_RISE_S", "PLACEHOLDER_CALLSIGNS", "MORSE",
    "NoCallsignError", "normalise_callsign", "resolve_callsign", "id_text",
    "morse_units", "cw_duration_s", "render_cw", "excise_cw_tone", "find_id", "id_template",
    "leading_id_end_s",
    "IdTimer",
]

#: ARDOP's periodic-ID interval. A ceiling on the time between the START of one
#: identification and the END of the last emission it covers — see :class:`IdTimer`.
ID_INTERVAL_S = 600.0

#: Keying speed. 20 WPM is the common machine-ID speed (repeater and beacon IDs sit at
#: 15-25); slow enough for an ear, short enough that "DE JA1CALL" costs ~4 s of airtime.
CW_WPM = 20.0

#: Raised-cosine edge, 10-90%-ish. Hard-keyed CW splatters (key clicks) far past its
#: nominal width; 5 ms edges hold the 99% occupied bandwidth near 100 Hz at 20 WPM
#: (measured in `radio/tests/test_station_id.py`) while leaving each element's 50%-points
#: exactly where PARIS timing puts them.
CW_RISE_S = 0.005

#: Callsigns that mean "not configured". `N0CALL` is what `.env.example` ships and what
#: `station_v0_03 --callsign` defaults to, so it must never be treated as an identity.
PLACEHOLDER_CALLSIGNS = frozenset({"N0CALL", "NOCALL", "MYCALL"})

#: International Morse for the characters a callsign and the ``DE`` prefix can need.
MORSE: dict[str, str] = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.",
    "G": "--.", "H": "....", "I": "..", "J": ".---", "K": "-.-", "L": ".-..",
    "M": "--", "N": "-.", "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.",
    "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
    "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.",
    "/": "-..-.",
}

_CALL_RE = re.compile(r"^[A-Z0-9/]{3,16}$")


class NoCallsignError(ValueError):
    """No usable callsign is configured, so nothing may be keyed."""


def normalise_callsign(raw: str | None) -> str:
    """Upper-case and validate; raise :class:`NoCallsignError` if it is not an identity.

    Refuses the empty string, the shipped placeholders, anything outside ``A-Z 0-9 /``
    (Morse cannot send it, so the station would key something other than its call), and a
    string with no digit or no letter — every amateur callsign has both.
    """
    call = (raw or "").strip().upper()
    if not call:
        raise NoCallsignError("no callsign is configured")
    if call in PLACEHOLDER_CALLSIGNS:
        raise NoCallsignError(f"{call} is a placeholder, not a callsign")
    if not _CALL_RE.match(call):
        raise NoCallsignError(f"{call!r} is not a sendable callsign (A-Z, 0-9 and / only)")
    if not (re.search(r"[A-Z]", call) and re.search(r"[0-9]", call)):
        raise NoCallsignError(f"{call!r} has no letter or no digit; not a callsign")
    return call


def resolve_callsign(explicit: str | None = None,
                     env_key: str = "FRACTOR_CALLSIGN") -> str:
    """Flag > environment > `.env`, validated. Raises :class:`NoCallsignError`.

    `.env` reaches this through `radio.station_env.load_dotenv`, which the caller has
    already run and which never overwrites a variable already set — so reading the
    environment here *is* the second and third tiers of the documented precedence.
    """
    return normalise_callsign(explicit if explicit else os.environ.get(env_key))


def id_text(callsign: str) -> str:
    """What the identifier sends: ``DE <CALL>``."""
    return f"DE {normalise_callsign(callsign)}"


def _elements(text: str) -> list[tuple[bool, int]]:
    """``(key_down, units)`` runs for ``text``, PARIS timing, no trailing gap."""
    runs: list[tuple[bool, int]] = []
    words = text.upper().split()
    for wi, word in enumerate(words):
        if wi:
            runs.append((False, 7))
        for ci, ch in enumerate(word):
            if ch not in MORSE:
                raise ValueError(f"no Morse for {ch!r}")
            if ci:
                runs.append((False, 3))
            for ei, el in enumerate(MORSE[ch]):
                if ei:
                    runs.append((False, 1))
                runs.append((True, 1 if el == "." else 3))
    return runs


def morse_units(text: str) -> int:
    """Length of ``text`` in PARIS units, first key-down to last key-up."""
    return sum(u for _, u in _elements(text))


def cw_duration_s(text: str, wpm: float = CW_WPM, rise_s: float = CW_RISE_S) -> float:
    """Airtime of :func:`render_cw` for ``text``, edges included."""
    return morse_units(text) * 1.2 / wpm + rise_s


def render_cw(text: str, fs: float, tone_hz: float, wpm: float = CW_WPM,
              rise_s: float = CW_RISE_S, peak: float = 1.0) -> np.ndarray:
    """Keyed-tone audio for ``text``, unit (or ``peak``) peak, ready to play through USB.

    The key envelope is the rectangular PARIS sequence convolved with a normalised Hann
    window of ``rise_s``: every edge becomes a raised cosine centred on the ideal
    transition, so each element's half-amplitude width is exactly its PARIS length and the
    spectrum carries no key clicks. The tone phase is continuous across elements.
    """
    unit = int(round(1.2 / wpm * fs))
    key = np.concatenate([np.full(u * unit, 1.0 if down else 0.0)
                          for down, u in _elements(text)])
    n_edge = max(int(round(rise_s * fs)), 1)
    win = np.hanning(n_edge + 2)[1:-1]
    env = np.convolve(key, win / win.sum(), mode="full")
    t = np.arange(env.size) / fs
    return peak * env * np.sin(2 * np.pi * tone_hz * t)


def excise_cw_tone(audio: np.ndarray, fs: float, text: str | None,
                   tone_hz: float = 1500.0, *, trim_leading_id: bool = False,
                   wpm: float = CW_WPM, guard_blocks: int = 1) -> np.ndarray:
    """Remove the peer's CW station ID ``text`` (e.g. ``"DE JA1CALL"``) from a receive window.

    **Why a receiver needs this** (`docs/bench_results/station_id_tolerance_2026-09-27.md`):
    a keyed tone is a constant envelope, which the coherent family's Schmidl-Cox acquisition
    reads as a perfect plateau. A rung-3 burst with a full-level CW ID anywhere in the same
    decode span — before it OR after it — decoded **0 times**; the same burst alone decodes.
    The deployable keys its CW ID in front of a burst, so the peer's decode must not see it.

    **Found by its keying pattern, not by its tone** (corrected 2026-09-28). The first version
    zeroed any stretch where 1500 Hz owned the band, then any group of such stretches that
    looked Morse-like. Both were wrong in the direction that matters: this project's frames
    are not scrambled, so a padded block codes to long runs of one BPSK symbol -- a carrier at
    exactly 1500 Hz. A rung-0 DATA frame at +25 dB@4k marked ~40 ms of itself, was zeroed,
    and the station dry run delivered 0/26 bytes; an 8-frame all-zero burst on every coherent
    rung marks 8-88 tonal stretches spaced like Morse. What no data frame reproduces is the
    ON/OFF pattern of ``DE <CALL>`` at :data:`CW_WPM`, so that pattern is the detector
    (`find_id`): a ±1 correlation of per-block tone marks against the rendered keying,
    accepted at :data:`ID_MATCH_MIN`. ``text=None`` (the peer's callsign not yet known)
    removes nothing. A match is zeroed, widened by ``guard_blocks`` for the key edges.

    ``trim_leading_id`` (what the deployable uses): when a match starts within
    :data:`LEAD_MAX_S` of the window's start -- the peer's ``[ID][gap][burst]`` -- return the
    audio from the ID's end instead of zeroing it. Zeroing alone left the burst ~6 s into the
    span and at +10 dB@4k on rung 3 lost 4 of 24 paired seeds. An ID later in the window is
    zeroed, never trimmed, so nothing that precedes it is cut away.

    No match returns ``audio`` itself -- the same object, so a window without the peer's ID is
    decoded byte-identically.
    """
    if not text:
        return audio
    x = np.asarray(audio)
    L, nb, spans = find_id(x, fs, text, tone_hz, wpm=wpm)
    if not spans:
        return audio
    out = np.array(x, dtype=float, copy=True)
    for a, b in spans:
        out[max(0, a - guard_blocks) * L:min(nb, b + guard_blocks) * L] = 0.0
    a, b = spans[0]
    if trim_leading_id and a * ID_BLOCK_S <= LEAD_MAX_S:
        return out[min(nb, b + guard_blocks) * L:]
    return out


#: A window must open on the ID, within this many seconds, for it to be trimmed.
LEAD_MAX_S = 3.0
#: Block length for the tone detector: a dit at 20 WPM is three blocks.
ID_BLOCK_S = 0.02
#: Minimum ±1 correlation between the block marks and the rendered keying, over the ID's span.
#: A clean ID reads ~0.95; an all-zero multi-frame coherent burst, the worst data case,
#: reads well below (pinned in `scripts/tests/test_station_cw_id.py`).
ID_MATCH_MIN = 0.7
#: The least of the ID a match may rest on when the ID runs off the end of the window: "DE J"
#: and more, at 20 WPM.
ID_MIN_OVERLAP_S = 2.0


def _tone_marks(x: np.ndarray, fs: float, tone_hz: float, threshold: float = 0.3,
                band_hz: tuple[float, float] = (200.0, 2800.0)) -> tuple[int, np.ndarray]:
    """``(block length, per-block bool)``: does the tone own the band in this 20 ms block?

    The power in the three FFT bins at ``tone_hz`` over the power in ``band_hz``. A key-down
    element puts nearly all of it there (-> 1); band noise reads ~3/130 ≈ 0.02."""
    L = int(round(ID_BLOCK_S * fs))
    nb = x.size // L if L > 0 else 0
    if nb == 0:
        return L, np.zeros(0, dtype=bool)
    spec = np.abs(np.fft.rfft(x[:nb * L].reshape(nb, L), axis=1)) ** 2
    df = fs / L
    kt = int(round(tone_hz / df))
    lo = max(1, int(np.ceil(band_hz[0] / df)))
    hi = min(spec.shape[1] - 1, int(np.floor(band_hz[1] / df)))
    band = spec[:, lo:hi + 1].sum(axis=1)
    tone = spec[:, max(lo, kt - 1):min(hi, kt + 1) + 1].sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return L, np.where(band > 0.0, tone / band, 0.0) > threshold


def id_template(text: str, wpm: float = CW_WPM) -> np.ndarray:
    """The ID's keying at block resolution: +1 key down, -1 key up, sampled at block centres."""
    unit = 1.2 / wpm
    edges, state = [0.0], []
    for down, u in _elements(text):
        edges.append(edges[-1] + u * unit)
        state.append(down)
    n = int(np.ceil(edges[-1] / ID_BLOCK_S))
    centres = (np.arange(n) + 0.5) * ID_BLOCK_S
    idx = np.clip(np.searchsorted(edges, centres, side="right") - 1, 0, len(state) - 1)
    return np.where(np.asarray(state)[idx], 1.0, -1.0)


def find_id(audio: np.ndarray, fs: float, text: str, tone_hz: float = 1500.0, *,
            wpm: float = CW_WPM,
            min_score: float = ID_MATCH_MIN) -> tuple[int, int, list[tuple[int, int]]]:
    """Where ``text`` was keyed in ``audio``: ``(block length, block count, [(start, end)])``.

    Matches are block spans whose ±1 mark pattern correlates with :func:`id_template` at
    ``min_score`` or better, greedily non-overlapping, best first, returned in time order."""
    x = np.asarray(audio)
    L, mark = _tone_marks(x, fs, tone_hz)
    t = id_template(text, wpm)
    nb = mark.size
    min_n = min(t.size, int(round(ID_MIN_OVERLAP_S / ID_BLOCK_S)))
    if nb < min_n:
        return L, nb, []
    # An ID still being keyed when the window is examined runs off the END of the buffer: the
    # streaming ceiling fires ~5.4 s into a rung-3 window while a 5.8 s ID that started 0.5 s
    # in is not over (measured 2026-09-28: 10/24 bursts lost at +3 dB@4k before this). So the
    # marks are padded with 0 ("not yet heard") and each lag is scored over the part of the
    # template the buffer holds, provided that is at least ID_MIN_OVERLAP_S.
    m = np.concatenate([np.where(mark, 1.0, -1.0), np.zeros(t.size - 1)])
    raw = np.correlate(m, t, mode="valid")[:nb]
    overlap = np.minimum(t.size, nb - np.arange(raw.size))
    score = np.where(overlap >= min_n, raw / np.maximum(overlap, 1), -np.inf)
    spans: list[tuple[int, int]] = []
    for i in np.argsort(-score):
        if score[i] < min_score:
            break
        if all(i + t.size <= a or i >= b for a, b in spans):
            spans.append((int(i), int(i) + t.size))
    return L, nb, sorted(spans)


def leading_id_end_s(audio: np.ndarray, fs: float, text: str | None,
                     tone_hz: float = 1500.0) -> float | None:
    """Did this window OPEN on the peer's ID ``text``? Its end in seconds, or None.

    The detector behind a receiver's decision to wait out a peer's CW ID (the streaming
    ceiling hook). Same pattern match as :func:`excise_cw_tone`, so a data burst whose padding
    codes to a carrier cannot extend a ceiling either."""
    if not text:
        return None
    _L, _nb, spans = find_id(np.asarray(audio), fs, text, tone_hz)
    if not spans or spans[0][0] * ID_BLOCK_S > LEAD_MAX_S:
        return None
    return spans[0][1] * ID_BLOCK_S


class IdTimer:
    """When is the next identification due? A ceiling, checked before each key-down.

    ``due(upcoming_s)`` is True if the station has never identified, or if keying the
    next ``upcoming_s`` seconds would end more than ``interval_s`` after the last ID
    *started* — so the caller identifies **before** an emission that would otherwise run
    past the deadline, rather than noticing afterwards. Measuring from the ID's start, not
    its end, is the conservative choice: every emission ends within the interval of the ID
    that covers it. Two IDs can start further apart than the interval only across silence,
    since the next is decided before the next emission.

    The clock is injected so the schedule is testable without waiting ten minutes.
    """

    def __init__(self, interval_s: float = ID_INTERVAL_S,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if interval_s <= 0:
            raise ValueError("interval_s must be positive")
        self.interval_s = float(interval_s)
        self._clock = clock
        self.last: float | None = None
        self.count = 0

    def due(self, upcoming_s: float = 0.0) -> bool:
        if upcoming_s > self.interval_s:
            raise ValueError(
                f"a {upcoming_s:.1f} s emission cannot be covered by a "
                f"{self.interval_s:.0f} s identification interval")
        if self.last is None:
            return True
        return self._clock() + upcoming_s - self.last >= self.interval_s

    def mark(self) -> float:
        """Record that an identification is starting now; returns the timestamp."""
        self.last = self._clock()
        self.count += 1
        return self.last

    def anchor(self) -> float:
        """Start the interval now WITHOUT counting an identification.

        For a caller whose opening transmission identifies by other means and which owes
        a CW ID only ``interval_s`` later. The deployable station is the one caller:
        its first key-down is a CONNECT or CONNECT_ACK whose frame-v4 payload carries the
        callsign, so its first CW ID falls due one interval after that key-down (and at
        session end). Leaves :attr:`count` untouched, so the count stays "IDs keyed".
        """
        self.last = self._clock()
        return self.last

