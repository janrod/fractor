"""Is somebody else on this frequency right now? — the listen-before-talk sensor (A8).

**Baseline copied** (CLAUDE.md, "proven, but better"). ARDOP's ``BusyDetect3()`` is an FFT
carrier detector with an EMA baseline, bandwidth-dependent thresholds and hysteresis, called
only while searching for a leader — so it gates connection initiation and never in-session
traffic. Mercury ships the same sensor as a standalone module (``modem/channel_busy.c``: EMA
noise floor, ``threshold_db`` / ``hysteresis_db`` / ``on_debounce_ms`` / ``hang_ms``) reported to
the host as ``BUSY ON/OFF``. Their own summary of their position — *"Mercury has ARDOP's sensor
but not its reflex"* — is why this module is deliberately small and knows nothing about the link
layer: :class:`arq.turn.TurnSession` holds the reflex behind a ``channel_busy`` callback
(``docs/reference/prior_art_arq.md``, "Channel courtesy").

**The improvement, and this repo paid for it in decodes.** The EMA floor must never absorb the
energy it exists to detect. :class:`arq.streaming_rx._CarrierTracker` documents the measured
cost of getting this wrong (invariant 2.8(b)): a band-floor EMA left running under a burst had
converged **onto** the burst by 8.0 s, after which no carrier could be re-detected and 3 of 8
frames were lost. Neither incumbent states that as an invariant. Here the floor is frozen for as
long as the detector reads busy, and thaws only after the hang expires — so a long neighbouring
transmission cannot talk this detector into believing the band is quiet.

Second difference: the band is **ours**, not a fixed dual-band split.
:meth:`~modem.passband.PassbandModem.occupied_band_hz` is the band this station would key into,
so the question asked is "would I be transmitting on top of somebody", not "is the audio
passband noisy". A carrier 1 kHz away that we would not sit on is not our business.

**Fail-open is the caller's job, not this module's.** ``TurnSession._channel_is_busy`` treats
anything but a clean ``True`` as clear, because a station that can never transmit is a worse
failure than one that occasionally doubles. This class raises on nonsense input rather than
silently returning ``False``, so a mis-wiring is visible in a test instead of being absorbed.

Evidence class: ``sim`` for the calibration in
``modem/tests/test_channel_busy.py``; nothing here has been run against a live band.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

__all__ = ["ChannelBusyDetector", "BusyReading", "busy_in_window"]

#: `_band_db` of exact digital silence (its power clamps at 1e-30).
_SILENCE_DB = -299.0


@dataclass(frozen=True)
class BusyReading:
    """One poll's answer, with the evidence that produced it.

    ``margin_db`` is the whole point of returning a record rather than a bool: a detector whose
    margin sits at 0.3 dB is one band-noise fluctuation from muting the station, and that is
    invisible from the verdict alone. This repo has shipped a detector whose sensitivity had
    never been computed (`calibrate-a-detector-against-the-incumbent`), and this field is the
    direct answer to it.
    """

    busy: bool
    band_db: float          # in-band power this poll, dB
    floor_db: float         # the EMA floor it was compared against, dB
    margin_db: float        # band_db - floor_db
    frozen: bool            # was the floor held this poll (busy or hanging)


@dataclass
class ChannelBusyDetector:
    """EMA-floor in-band power detector with hysteresis, debounce and hang.

    ``fs`` — audio sample rate. ``band_hz`` — the ``(low, high)`` band to watch, normally
    ``PassbandModem.occupied_band_hz()``.

    Feed it audio with :meth:`update`, in chunks of any length; it accumulates and polls every
    ``poll_s``. :attr:`busy` is the current verdict and is what a ``channel_busy`` callback
    should return.

    The four time/level constants are Mercury's, named the same way so the two can be compared:

    * ``threshold_db`` — in-band power above the floor that counts as energy.
    * ``hysteresis_db`` — how far back down it must come before the energy is over. Separate
      from the threshold so a signal sitting exactly on it does not chatter.
    * ``on_debounce_s`` — continuous above-threshold time before BUSY is declared. Stops an
      impulse (static crash, a relay click) from muting the station.
    * ``hang_s`` — continuous below-hysteresis time before BUSY is released. A modem's
      inter-frame gap is not the end of its transmission, which is the same reasoning as
      ``_CarrierTracker.hold_s`` and the reason ARQ neighbours are not interrupted mid-turn.
    """

    fs: float
    band_hz: tuple[float, float]
    poll_s: float = 0.10
    threshold_db: float = 4.0
    hysteresis_db: float = 2.0
    on_debounce_s: float = 0.30
    hang_s: float = 1.50
    #: EMA time constant for the noise floor. Long, because the floor is a property of the band
    #: and the day, not of the last second — and because it is frozen whenever anything is on
    #: the air, so it only ever integrates genuinely quiet time.
    floor_tau_s: float = 10.0
    #: Longest continuous BUSY before the floor is re-baselined and the verdict released.
    #: **A deviation from both incumbents, forced by measurement.** Freezing the floor under
    #: energy is right for a transmission and wrong for a floor that has STEPPED -- an AGC
    #: change, a switching supply, a neighbour's splatter that turns on and stays on. Measured:
    #: with no bound, a persistent +6 dB step holds BUSY for the whole 900 s run and never
    #: releases, muting the station indefinitely. That is the failure
    #: ``TurnSession._channel_is_busy`` already refuses in its own docstring -- *courtesy that
    #: can brick the station is not a feature*. 180 s is longer than any real transmission this
    #: detector should yield to (our own longest key-down is the ~94.8 s deep CONNECT; a PACTOR
    #: or VARA turn and an SSB over are both shorter), so a busy period that outlasts it is
    #: better explained by the floor having moved than by anybody still talking.
    max_busy_s: float = 180.0
    #: Polls of quiet needed before the very first verdict. Until the floor has seen this much
    #: silence the detector reports CLEAR, never busy: an unconverged floor is as likely to read
    #: a quiet band as busy as a busy one, and a false mute is the expensive error.
    warmup_s: float = 1.00

    # ---- state ---- #
    #: A poll this far below its window's median, or digital silence, is our own receiver muted by our own key-down,
    #: not the band, and is dropped: it neither seeds nor moves the floor nor counts as quiet. Defect fix 2026-11-13
    #: (stack-sim, `moderate` fading): a station's first window after its CONNECT held 2.6 s of audio received while it
    #: was keyed (exact zeros from the medium; a rig mutes its receiver the same way), the floor seeded at -300 dB,
    #: every later window read BUSY until the 180 s re-baseline, and the CONNECT retries were deferred until the session
    #: gave up. One update is one listen window (`_feed_busy_detector`), so its median is the band.
    mute_db: float = 25.0
    muted_polls: int = 0
    floor_db: float | None = None
    busy: bool = False
    _buf: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=float))
    _above_s: float = 0.0        # continuous time above threshold
    _below_s: float = 0.0        # continuous time below hysteresis, while busy
    _quiet_s: float = 0.0        # total quiet time the floor has integrated
    _busy_s: float = 0.0         # continuous time the current BUSY has held
    #: Count of ``max_busy_s`` expiries. A station reporting these is sitting next to something,
    #: not next to somebody, and the operator should see it.
    rebaselines: int = 0
    _last: BusyReading | None = None
    #: A cold detector's first ``warmup_s`` of polls, held until they seed the floor at their ``seed_pct`` percentile
    #: (4f, `prd_listen_before_call_2026-11-26.md` §3 item 3). Seeded from its first poll, a station that started while
    #: an occupant was keyed took the occupant for its floor and read the band clear under it; the percentile is the
    #: quiet between an occupant's bursts, as `busy_in_window`'s one-shot floor already is.
    seed_pct: float = 10.0
    _seed: list = field(default_factory=list)

    @property
    def warm(self) -> bool:
        """Has the floor integrated ``warmup_s`` of quiet, so a BUSY verdict can be trusted (and a CLEAR one too)?"""
        return self._quiet_s >= self.warmup_s

    def __post_init__(self) -> None:
        lo, hi = float(self.band_hz[0]), float(self.band_hz[1])
        if not (0.0 <= lo < hi <= 0.5 * float(self.fs)):
            raise ValueError(f"band_hz {self.band_hz} is not inside (0, fs/2) for fs={self.fs}")
        if self.hysteresis_db > self.threshold_db:
            raise ValueError("hysteresis_db above threshold_db would latch BUSY forever")
        self.band_hz = (lo, hi)

    # ------------------------------------------------------------------ #
    @property
    def poll_n(self) -> int:
        """Samples per poll. At least 64, so the FFT has usable resolution in-band."""
        return max(64, int(round(float(self.poll_s) * float(self.fs))))

    @property
    def reading(self) -> BusyReading | None:
        """The most recent poll, or ``None`` before the first one."""
        return self._last

    def callback(self):
        """A zero-argument ``bool`` callable for ``TurnConfig.channel_busy``."""
        return lambda: bool(self.busy)

    # ------------------------------------------------------------------ #
    def update(self, audio) -> bool:
        """Absorb audio; poll as often as it allows. Returns the current verdict."""
        a = np.asarray(audio, dtype=float).ravel()
        if a.size and not np.all(np.isfinite(a)):
            raise ValueError("channel-busy input contains non-finite samples")
        self._buf = np.concatenate((self._buf, a)) if self._buf.size else a
        n = self.poll_n
        polls = []
        while self._buf.size >= n:
            polls.append(self._buf[:n])
            self._buf = self._buf[n:]
        if polls:
            dbs = [self._band_db(x) for x in polls]
            med = float(np.median(dbs))
            for x, db in zip(polls, dbs):
                if db <= _SILENCE_DB or db < med - float(self.mute_db):
                    self.muted_polls += 1
                    continue
                if self.floor_db is None:
                    self._seed.append((x, db))
                    if sum(p.size for p, _ in self._seed) / float(self.fs) < float(self.warmup_s):
                        continue
                    # The first warm-up's polls seed the floor at their low percentile, then run through the
                    # ordinary rule against it, so a burst inside the warm-up still counts toward busy.
                    seed, self._seed = self._seed, []
                    self.floor_db = float(np.percentile([d for _, d in seed], float(self.seed_pct)))
                    for p, d in seed:
                        self._poll(p, d)
                    continue
                self._poll(x, db)
        return self.busy

    def reset(self) -> None:
        """Forget everything, floor included. For a band or frequency change."""
        self.floor_db = None
        self.busy = False
        self._seed = []
        self._buf = np.zeros(0, dtype=float)
        self._above_s = self._below_s = self._quiet_s = self._busy_s = 0.0
        self._last = None

    # ------------------------------------------------------------------ #
    def _band_db(self, x: np.ndarray) -> float:
        """In-band power of one poll, dB. A Hann window, so a strong out-of-band carrier's
        spectral leakage does not read as in-band energy — the failure mode that would make a
        neighbour two channels away mute this station."""
        w = np.hanning(x.size)
        spec = np.fft.rfft(x * w)
        freqs = np.fft.rfftfreq(x.size, d=1.0 / float(self.fs))
        sel = (freqs >= self.band_hz[0]) & (freqs <= self.band_hz[1])
        # Normalised by the window's power so the figure is comparable across poll sizes.
        p = float(np.sum(np.abs(spec[sel]) ** 2)) / max(float(np.sum(w ** 2)), 1e-30)
        return 10.0 * np.log10(max(p, 1e-30))

    def _poll(self, x: np.ndarray, db: float | None = None) -> None:
        if db is None:
            db = self._band_db(x)
        dt = x.size / float(self.fs)
        if self.floor_db is None:
            self.floor_db = db
        floor = float(self.floor_db)
        margin = db - floor
        warm = self._quiet_s >= self.warmup_s

        if self.busy:
            self._busy_s += dt
            # Hysteresis: it is over only once the level comes back BELOW the lower threshold.
            if margin < (self.threshold_db - self.hysteresis_db):
                self._below_s += dt
            else:
                self._below_s = 0.0
            if self._below_s >= self.hang_s:
                self.busy = False
                self._below_s = self._above_s = self._busy_s = 0.0
            elif self._busy_s >= self.max_busy_s:
                # The bound above. Re-baseline to what the band is actually doing and release:
                # after this long the better hypothesis is that the floor moved.
                self.busy = False
                self.floor_db = db
                self.rebaselines += 1
                self._below_s = self._above_s = self._busy_s = 0.0
                self._last = BusyReading(busy=False, band_db=db, floor_db=db,
                                         margin_db=0.0, frozen=False)
                return
        else:
            if margin >= self.threshold_db:
                self._above_s += dt
            else:
                self._above_s = 0.0
            # Never declare busy on a floor that has not yet seen enough quiet to be a floor.
            if warm and self._above_s >= self.on_debounce_s:
                self.busy = True
                self._below_s = 0.0

        # The floor integrates QUIET only (invariant 2.8(b) above): while busy, while hanging
        # down from busy, and while a candidate signal is building toward the debounce, the EMA
        # is held. Otherwise a neighbour's 45 s key-down becomes the new noise floor.
        frozen = self.busy or self._above_s > 0.0
        if not frozen:
            alpha = 1.0 - np.exp(-dt / max(float(self.floor_tau_s), 1e-6))
            self.floor_db = floor + alpha * (db - floor)
            self._quiet_s += dt
        self._last = BusyReading(busy=self.busy, band_db=db, floor_db=floor,
                                 margin_db=margin, frozen=frozen)


def busy_in_window(audio, fs: float, band_hz: tuple[float, float], *, floor_pct: float = 10.0,
                   **detector_kw) -> bool:
    """Whether one recorded window holds another station's energy, for a one-shot listen (the drive ramp).

    :class:`ChannelBusyDetector` seeds its floor from its first poll and moves it on a 10 s EMA: right for a station
    that listens all the time, wrong for one window that may open mid-burst (the floor would be the burst, and the
    next burst would read as noise). Here the floor is the window's ``floor_pct`` percentile poll -- the quiet
    between a peer's bursts -- and the detector's own threshold, debounce and hang then judge the window. A transmission
    with no quiet in the window (one continuous carrier longer than it) reads clear: a listen this short cannot tell
    a floor from a carrier, and the CONNECT-path detector, which listens continuously, is the one for that case.
    """
    x = np.asarray(audio, dtype=float).ravel()
    det = ChannelBusyDetector(fs=float(fs), band_hz=tuple(band_hz), **detector_kw)
    n = det.poll_n
    if x.size < 2 * n:
        return False
    dbs = [det._band_db(x[i:i + n]) for i in range(0, x.size - n + 1, n)]
    det.floor_db = float(np.percentile(dbs, floor_pct))
    det._quiet_s = det.warmup_s          # the percentile floor is already a measured quiet
    heard = False
    for i in range(0, x.size - n + 1, n):
        heard |= det.update(x[i:i + n])
    return bool(heard)
