"""The deployable's receive window, as a model the session simulators can replay (instrument).

**Why this exists.** ``arq.wallclock_sim``'s robust scheduler -- the one :mod:`arq.protosim` runs
every scenario through -- closes a listen window at the end of the peer burst it will hear, and
hears any burst that *starts* before the window's ceiling. That is the behaviour of a receiver
that always knows when a burst ends. The deployable does not: ``StreamingReceiver`` stops on a
carrier drop only when its energy tracker SAW the carrier, and otherwise at its ceiling
(``max(action.listen_s, commanded_listen_floor_s)``); a burst still on the air at the ceiling is
cut. A crawl carrier below about +7 dB@4k (48 kHz capture) is invisible to that tracker, so every
crawl window in the operating range resolves at its ceiling, 12-36 s after the burst
(``docs/bench_results/crawl_window_ceiling_2026-09-27.md``, ``passband-sim``). Every C1/S2/A7/
hold verdict on crawl rungs was measured on the ideal receiver.

:class:`TrackerWindowModel` is that receiver's behaviour, calibrated against the real
``RxTurn.receive_streaming`` in ``passband-sim`` by ``scripts/run_crawl_receive_fidelity.py``
(``docs/bench_results/crawl_receive_fidelity_2026-09-28.md``). Three terms, each a measurement:

1. **Stop time.** A peer burst that starts inside the window is SEEN by the tracker with
   probability :meth:`p_carrier` (per rung family, by SNR; 0 below the tracker's threshold). A seen
   burst that decodes resolves the window at its end plus the measured drop latency, even past the
   ceiling (the tracker holds the ceiling open while the carrier is up). A seen burst that does not
   decode leaves the window open to the ceiling -- the speculative decode found no handoff -- or
   to the burst's end plus one ``gone_s`` if that is later. Anything else: the ceiling.
2. **Truncation.** The capture is ``[t_open, close)``. A burst still on the air at the close is
   decoded only if the cut is within the rung's measured tail tolerance.
3. **Localization** (windows with a COHERENT decode plan that try the robust control candidates:
   an idle robust-capable responder, a CONNECTING initiator). ``_onset_is_blind`` reads the decode
   plan, which is coherent there, so the coherent CFAR onset still anchors the decoded span. If the
   earliest CFAR crossing lands inside a crawl control burst the span misses its preamble and the
   burst is lost. Crossings are modelled as a Poisson process at the measured rate.

What it is NOT: a model of the receiver before 2026-09-27 (those two defects are fixed on main and
this models main), of the tracker on a real radio's AGC, or of CPU cost. Evidence class of every
number it produces: ``sim`` (model), its constants ``passband-sim`` (``ccir_moderate`` + 8 Hz).

**Variants (2026-09-28, ``crawl_receive_defects_2026-09-28.md``).** Two more receiver defects
were fixed that day -- D1, a robust CONTROL window kept the coherent onset (the localization
term above), and D3, a crawl decode from a partial frame resolved the window while the peer was
still keying (the negative offsets above). ``"tracker"`` models main after those fixes and
before the detector below; ``"tracker-pre"`` keeps both defects (it reproduces the tables
published that morning); ``"tracker-o1"`` prices a scheduled speculative decode at ``reply_at`` +
one ``rx_rung`` frame (in session only, never built), and ``"tracker-o2"`` is the PREDICTION made
for the crawl burst detector before it was built (a flat 6 dB reach below every floor, no failed-
detection term), kept so the calibrated model can be read against it.

**The detector model, ``"tracker-det"`` (O2, owner gate 12; opt-in since 2026-10-05, ``crawl_burst_detector_2026-09-28.md``).**
The receiver now runs the split-baud preamble correlator as a burst detector on every window that
may decode a crawl burst (``StreamingReceiver._build_crawl_detector``). Two terms replace O2's guess:
a crawl burst is DETECTED with the probability :data:`DETECT_CAL` gives for its preamble length at
its SNR@4k (measured through the 48 kHz path on ``ccir_moderate`` + 8 Hz), and resolves at its end
plus :data:`POST_HOLD_OFFSET_S`; a detected burst whose decode fails releases the window at that
same end (the receiver decodes at the computed end and, hearing nothing, lets the ceiling rule
back in), not one ``gone_s`` later. A burst the detector misses falls to the carrier draw as before.

PARKED: an instrument, like :mod:`arq.protosim`; nothing on the station's import closure calls it.
"""

from __future__ import annotations

import math

import numpy as np

__all__ = ["RX_WINDOW_MODELS", "RX_WINDOW_SCOPES", "TrackerWindowModel", "CARRIER_CAL",
           "TAIL_TOL_S", "CFAR_CROSSING_RATE_PER_S", "is_crawl_rung", "POST_HOLD_OFFSET_S",
           "ACQ_MARGIN_DB", "DETECT_CAL", "preamble_len_of"]

#: ``"ideal"`` = the scheduler as it was (every published number); ``"tracker"`` = this model of
#: the deployable as it ships: the D1-D3 receiver fixes and the crawl burst detector on every window
#: (`StreamingReceiver(crawl_detector=True)`, default since G12-r, 2026-10-10; BACKLOG T-rw, 2026-10-16;
#: until then ``"tracker"`` meant the detector off, its 2026-10-05 default); ``"tracker-det"`` = the
#: same, kept as a name for the scripts that pass it; ``"tracker-nodet"`` = the detector off (the
#: receiver of `crawl_receive_defects_2026-09-28.md`); ``"tracker-pre"`` = before the 2026-09-28
#: fixes; ``"tracker-o1"`` / ``"tracker-o2"`` = the two latency options as priced BEFORE the detector
#: was built (module docstring).
RX_WINDOW_MODELS = ("ideal", "tracker", "tracker-det", "tracker-nodet", "tracker-pre", "tracker-o1",
                    "tracker-o2")
#: The model variant each name selects.
_VARIANT_OF = {"tracker": "fixed", "tracker-det": "fixed", "tracker-nodet": "nodet",
               "tracker-pre": "pre", "tracker-o1": "o1", "tracker-o2": "o2"}
#: Which windows the tracker model governs: ``"crawl"`` -- windows whose decode plan holds a robust
#: rung, or that try the robust control candidates. Coherent windows keep the ideal model: the
#: same tracker threshold applies to a coherent carrier, but no coherent calibration exists, so a
#: coherent scope would be a guess (``crawl_receive_fidelity_2026-09-28.md`` "Limits").
RX_WINDOW_SCOPES = ("crawl",)

#: Capture rate the calibration was measured at (the station's mixed-ladder card rate).
CAL_FS = 48000.0

#: P(the tracker resolves the window on the carrier) by rung and SNR@4k at 48 kHz capture, from
#: ``results/crawl_receive_fidelity_grid.json`` (``passband-sim``, ``ccir_moderate`` + 8 Hz, the
#: fixed receiver, 24 seeds at floor-1/+1/+3 and 16 at +2/+5/+8/+11). Piecewise linear in SNR,
#: held flat beyond the ends. Every floor +/- 1 dB point read 0 of 24, and so did every rung at
#: +1 dB@4k or below; rungs 5/6 were not measured between their floor + 3 and +2 dB, and are
#: held at 0 up to +1 dB as every other rung measured there (a model step, stated).
CARRIER_CAL: dict[int, tuple[tuple[float, float], ...]] = {
    4: ((2.0, 0.0), (5.0, 0.125), (8.0, 0.875), (11.0, 1.0)),
    5: ((1.0, 0.0), (2.0, 0.062), (5.0, 0.5), (8.0, 0.938), (11.0, 1.0)),
    6: ((1.0, 0.0), (2.0, 0.188), (5.0, 0.688), (8.0, 1.0)),
    7: ((2.0, 0.0), (5.0, 0.375), (8.0, 0.938), (11.0, 1.0)),
    8: ((2.0, 0.0), (5.0, 0.5), (8.0, 0.75), (11.0, 1.0)),
    9: ((2.0, 0.0), (5.0, 0.562), (8.0, 0.875), (11.0, 1.0)),
}
#: Median (stop - burst end) of the carrier-resolved windows, s, by rung and SNR, same source
#: (points with >= 2 carrier-resolved seeds). NEGATIVE: under fading the tracker declares a drop
#: inside a deep dip, the speculative decode already holds enough of the frame, and it decodes --
#: every carrier-resolved window in the grid decoded -- so the window resolves, and the station
#: replies, while the peer is still keying (rung 6 at +8 dB@4k: 29 s early). Interpolated in SNR.
CARRIER_OFFSET_S: dict[int, tuple[tuple[float, float], ...]] = {
    4: ((5.0, -1.71), (8.0, -2.96), (11.0, -2.87)),
    5: ((5.0, -12.98), (8.0, -14.58), (11.0, -14.63)),
    6: ((2.0, -19.89), (5.0, -28.71), (8.0, -29.11), (11.0, -30.93)),
    7: ((5.0, -6.42), (8.0, -7.42), (11.0, -7.92)),
    8: ((5.0, 0.10), (8.0, -0.79), (11.0, -0.85)),
    9: ((5.0, -2.45), (8.0, -3.79), (11.0, -4.22)),
}
#: The key-down the offsets above were measured on (s, one full data frame per rung). An emission
#: of another length on the same rung -- the short control frame rides rung 7's geometry at
#: 4.16 s -- is scaled by its length: a MODEL step, stated, since only full frames were measured.
#: Rung 5's 27.084 s is its pre-2026-10-11 geometry (re-pointed to a 17.724 s frame): its offsets
#: were measured there and are scaled to the new length like any other emission (a MODEL step).
CAL_FRAME_S: dict[int, float] = {4: 14.604, 5: 27.084, 6: 45.804, 7: 25.56, 8: 13.26,
                                 9: 18.16}
#: How far a burst may run past the capture stop and still decode, by rung (s), from the edge
#: sweep (``results/crawl_receive_fidelity_edge.json``, floor + 3 dB, 12 seeds per cut, genie
#: 12/12 throughout): the largest cut at which the fixed receiver still decoded 12/12. Rungs 5
#: and 19 decoded 12/12 at the largest cut tried (5.0 s), so theirs are lower bounds. A second
#: sweep across margin (``..._edge_margin.json``, floor + 3/6/9 dB, cuts of 10/25/40/55/70% of the
#: key-down, 8 seeds) found the tolerance a FRACTION of the frame that barely moves with margin
#: under fading: 10% decoded 8/8 everywhere, 25% 4-8/8, 40% and beyond 0/8 on rungs 4/7/8.
#: Rung 6 was not swept and takes rung 5's fraction (0.185 x 45.8 s). Scaled by length for a
#: shorter emission on the same rung.
TAIL_TOL_S: dict[int, float] = {4: 2.0, 5: 5.0, 6: 8.5, 7: 5.0, 8: 1.0, 9: 2.0}
#: The coherent CFAR's first-crossing rate on noise / sub-noise crawl content, per second of
#: searched audio, from the control-window sweep (``results/crawl_receive_fidelity_control.json``,
#: rung-6 robust CONNECT at -15 dB@4k). IDLE: maximum-likelihood fit of P(lost) = exp(-rate x
#: offset) over 72 windows at offsets 1/5/10/20/40/70 s (lost 11/6/3/0/0/0 of 12; the fit gives
#: 0.86/0.47/0.22/0.05), rate 0.152 /s, 95% interval 0.099-0.23. IN SESSION (a CONNECTING
#: initiator): no confident crossing in any of 48 windows (-15 and -12 dB), so 0.
CFAR_CROSSING_RATE_PER_S: dict[str, float] = {"idle": 0.152, "session": 0.0}
#: (stop - burst end) for a carrier-resolved window on the FIXED receiver (D3: the resolution is
#: held until the decoded frame's audio has ended, then released on the next poll): the median of
#: the ``fixed`` arm over the D3 A/B grid (``results/crawl_receive_defects_grid_ab.json``,
#: ``passband-sim``; the tail guard 0.25 s plus one poll). Replaces every negative offset in
#: :data:`CARRIER_OFFSET_S` for the ``fixed``/``o1``/``o2`` variants; ``pre`` keeps them.
POST_HOLD_OFFSET_S = 0.30
#: O2's detector reach, as a margin below each crawl rung's declared floor: P(acquire) = 1 there.
#: From T7 (``scripts/run_acquire_vs_decode.py``): rung 4 acquires 1.00 at -17 dB@4k, 6 dB below
#: its floor, with separation 0.21 -- the preamble is not what limits the crawl family (P11: below
#: the floor it is the payload that fails). Every crawl rung carries the same L192 preamble.
ACQ_MARGIN_DB = 6.0
#: The BUILT detector's reach: P(detect) by preamble length and SNR@4k, from
#: ``results/crawl_detector_calibration.json`` ``reach`` (``scripts/run_crawl_detector_calibration.py``,
#: ``passband-sim``: the rung's own DATA burst on ``ccir_moderate`` + 8 Hz through the 48 kHz
#: decimated path, 24 seeds per point, a detection = a refined start within 1 s of the true
#: preamble start). Piecewise linear in SNR, held flat beyond the ends. Keyed by preamble LENGTH,
#: not rung, because the preamble is what is detected: L48 flies on rung 4 and the short control
#: frame, L192 on rungs 5/7/8/9 and the lean control, L384 on rung 6 and the deep CONNECT.
#: The lowest point of each row is a MODEL STEP, stated: P = 0 three dB below the lowest measured
#: point (the measured curve falls ~0.1-0.15 per dB there and its tail was not swept). Measured
#: 2026-09-28 (`crawl_burst_detector_2026-09-28.md` section 3); the running maximum over SNR.
DETECT_CAL: dict[int, tuple[tuple[float, float], ...]] = {
    48: ((-20.0, 0.0), (-17.0, 0.750), (-15.0, 0.833), (-14.0, 0.917), (-13.0, 1.0)),
    192: ((-20.0, 0.0), (-17.0, 1.0)),
    384: ((-29.0, 0.0), (-26.0, 0.583), (-24.0, 0.875), (-23.0, 1.0)),
}
#: The preamble length each crawl rung's DATA frame carries (``modem.split_baud.ROBUST_CRAWL_RUNGS``).
PREAMBLE_LEN_OF_RUNG: dict[int, int] = {4: 48, 5: 192, 6: 384, 7: 192, 8: 192, 9: 192}
#: An emission on rung 7 shorter than this is the short control frame (L48, 4.16 s), not a
#: rung-7 DATA frame (L192, 25.56 s).
_SHORT_CONTROL_MAX_S = 10.0

_RESOLVE_MARGIN_S = 0.35     # arq.wallclock_sim._STREAM_RESOLVE_MARGIN_S, restated to avoid a cycle
_ONSET_GUARD_S = 1.0         # arq.streaming_rx.DEFAULT_ONSET_GUARD_S, restated to avoid a cycle
_PTT_JITTER_S = 0.3          # the peer keys up to this late after the turnaround (the harnesses)


def is_crawl_rung(rung: int | None) -> bool:
    """A split-baud robust rung (the crawl family: 16-21, the robust control geometries)."""
    if rung is None:
        return False
    from .rate_control import DEFAULT_LADDER
    try:
        return DEFAULT_LADDER[int(rung)].name.startswith("robust")
    except (IndexError, KeyError, ValueError):
        return False


def preamble_len_of(rung: int | None, duration_s: float | None = None) -> int | None:
    """The preamble length a crawl emission carries, from its rung (and, on rung 7, its length)."""
    if rung is None or int(rung) not in PREAMBLE_LEN_OF_RUNG:
        return None
    if int(rung) == 7 and duration_s is not None and float(duration_s) < _SHORT_CONTROL_MAX_S:
        return 48
    return PREAMBLE_LEN_OF_RUNG[int(rung)]


def _floor_db(rung: int | None) -> float | None:
    """The rung's declared floor (dB@4k), or ``None``."""
    from .rate_control import DEFAULT_LADDER
    try:
        return float(DEFAULT_LADDER[int(rung)].snr_floor_db)
    except (IndexError, KeyError, ValueError, TypeError):
        return None


class TrackerWindowModel:
    """The deployable ``StreamingReceiver``'s window behaviour; see the module docstring.

    Every random decision is a pure function of ``(seed, listener, emission index, tag)`` so a
    run is reproducible and the draws do not consume the channel's own generator (the frame
    outcomes stay paired against the ideal model).
    """

    def __init__(self, seed: int = 0, scope: str = "crawl", variant: str = "fixed"):
        if scope not in RX_WINDOW_SCOPES:
            raise ValueError(f"scope must be one of {RX_WINDOW_SCOPES}, got {scope!r}")
        if variant not in _VARIANT_OF.values():
            raise ValueError(f"variant must be one of {sorted(set(_VARIANT_OF.values()))}, "
                             f"got {variant!r}")
        self.seed = int(seed)
        self.scope = scope
        self.variant = variant
        self._cache: dict = {}
        self.counts = {"windows": 0, "ceiling": 0, "carrier": 0, "late": 0,
                       "truncated": 0, "localization_lost": 0, "scheduled": 0, "detected": 0,
                       "held": 0, "detect_missed": 0}

    @classmethod
    def from_name(cls, name: str, seed: int = 0, scope: str = "crawl") -> "TrackerWindowModel":
        """The model a ``rx_window_model`` name selects (``"tracker"``, ``"tracker-pre"``, ...)."""
        if name not in _VARIANT_OF:
            raise ValueError(f"not a tracker model name: {name!r} (one of {list(_VARIANT_OF)})")
        return cls(seed, scope, _VARIANT_OF[name])

    # -- which windows ------------------------------------------------------------------ #
    @staticmethod
    def plan_is_robust(link, sess) -> bool:
        """``StreamingReceiver._onset_is_blind``'s own test: a robust rung in the decode plan."""
        try:
            plan = link.rx_pass_plan(expect_control=sess.expects_control)
            return any(link.link(r).plan.mode == "robust" for r in plan)
        except (AttributeError, IndexError, KeyError):
            return False

    @staticmethod
    def tries_robust_control(link, sess) -> bool:
        """``AdaptiveLink.receive``'s gate for the robust control candidates -- the link's own
        predicate (:meth:`AdaptiveLink.robust_rx_scan`), the one the receiver reads too."""
        try:
            return bool(link.robust_rx_scan(bool(sess.is_idle), bool(sess.expects_control)))
        except AttributeError:
            return False

    def window_kind(self, link, sess) -> str | None:
        """``"crawl"`` (blind onset, whole-buffer decode), ``"crawl-loc"`` (coherent plan that
        also tries crawl control: the onset CAN cut a crawl burst -- the ``pre`` variant only;
        D1 made such a window onset-blind), or ``None`` (the ideal model keeps this window)."""
        if self.plan_is_robust(link, sess):
            return "crawl"
        if self.tries_robust_control(link, sess):
            return "crawl-loc" if self.variant == "pre" else "crawl"
        return None

    # -- the three terms ----------------------------------------------------------------- #
    @staticmethod
    def ceiling_s(link, sess, action) -> float:
        """The ceiling ``StreamingReceiver.capture_burst`` runs to (the commanded floor included)."""
        from .streaming_rx import commanded_listen_floor_s
        return max(0.0, float(action.listen_s), float(commanded_listen_floor_s(link, sess)))

    @staticmethod
    def _cal_key(rung: int | None) -> int:
        if rung is not None and int(rung) in CARRIER_CAL:
            return int(rung)
        return 4 if is_crawl_rung(rung) else 3        # rung 4's crawl calibration; the anchor has none

    @staticmethod
    def p_detect(rung: int | None, snr4k_db: float | None, duration_s: float | None = None) -> float:
        """P(the crawl burst detector fires on this burst) -- by preamble length, at SNR@4k, from
        :data:`DETECT_CAL`. Independent of the capture rate: the detector runs on the crawl
        family's own 4 kHz stream at every capture rate, and its statistic is normalised."""
        L = preamble_len_of(rung, duration_s)
        pts = DETECT_CAL.get(L) if L is not None else None
        if not pts:
            return 0.0
        if snr4k_db is None:
            return 1.0
        return float(np.interp(float(snr4k_db), [p[0] for p in pts], [p[1] for p in pts]))

    def p_carrier(self, rung: int | None, snr4k_db: float | None, fs: float) -> float:
        """P(the tracker sees this burst's carrier) at ``snr4k_db`` on a ``fs`` capture.

        The tracker compares broadband RMS, so what it sees is the in-capture SNR
        ``snr_lin x 4000/(fs/2)``; a capture at another rate is mapped to the 48 kHz-equivalent
        SNR it presents (a 4 kHz capture sees the same burst 10.8 dB stronger). A model step,
        stated: the calibration was measured at 48 kHz only.
        """
        if snr4k_db is None:
            return 1.0                                    # no modelled noise: always seen
        pts = CARRIER_CAL.get(self._cal_key(rung))
        if not pts:
            return 0.0
        eq = float(snr4k_db) + 10.0 * math.log10((CAL_FS / 2.0) / (float(fs) / 2.0))
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return float(np.interp(eq, xs, ys))

    def resolve_offset_s(self, rung: int | None, snr4k_db: float | None = None,
                         fs: float = CAL_FS) -> float:
        """(close - burst end) for a carrier-resolved window, the measured median at this SNR.

        Negative for every crawl rung above +5 dB@4k on the ``pre`` receiver (see
        :data:`CARRIER_OFFSET_S`): the window resolved before the burst ended, and the model kept
        it -- a reply keyed into the peer's still-running burst was part of what was measured.
        The fixed receiver (D3) holds that resolution until the decoded frame's audio has ended, so
        every other variant floors the offset at :data:`POST_HOLD_OFFSET_S`. A rung with no
        calibration resolves at the scheduler's resolve margin."""
        pts = CARRIER_OFFSET_S.get(self._cal_key(rung))
        if not pts or snr4k_db is None:
            return _RESOLVE_MARGIN_S
        eq = float(snr4k_db) + 10.0 * math.log10((CAL_FS / 2.0) / (float(fs) / 2.0))
        off = float(np.interp(eq, [p[0] for p in pts], [p[1] for p in pts]))
        return off if self.variant == "pre" else max(off, POST_HOLD_OFFSET_S)

    def resolve_at(self, rung: int | None, snr4k_db: float | None, fs: float, t_start: float,
                   t_end: float, how: str = "carrier", sched_end: float | None = None) -> float:
        """When a window closes on this emission (virtual time), given HOW it was seen
        (:meth:`seen_by`): ``"carrier"`` at the measured offset from the burst end; ``"detector"``
        (O2) at the burst end plus the resolve margin, the detector having supplied the start and
        the decode the length; ``"schedule"`` (O1) at the scheduled decode, ``sched_end`` =
        ``reply_at`` + one ``rx_rung`` frame, or the burst's own end if that is later (a longer
        frame than expected decodes from the part in hand and is then held, D3)."""
        if how == "detector":
            return max(t_start, t_end + _RESOLVE_MARGIN_S)
        if how == "schedule":
            at = t_end if sched_end is None else max(t_end, float(sched_end))
            return max(t_start, at + _RESOLVE_MARGIN_S)
        off = self.resolve_offset_s(rung, snr4k_db, fs)
        cal = CAL_FRAME_S.get(self._cal_key(rung))
        if off < 0.0 and cal:
            off *= min(1.0, (t_end - t_start) / cal)
        return max(t_start, t_end + off)

    @staticmethod
    def tail_tolerance_s(rung: int | None, duration_s: float | None = None) -> float:
        if rung is None or int(rung) not in TAIL_TOL_S:
            return 0.0
        tol = float(TAIL_TOL_S[int(rung)])
        cal = CAL_FRAME_S.get(int(rung))
        if duration_s is not None and cal:
            tol *= min(1.0, float(duration_s) / cal)
        return tol

    @staticmethod
    def p_localization_lost(t_before_s: float, t_after_s: float, idle: bool = True) -> float:
        """P(the earliest CFAR crossing lands inside the burst): none in the ``t_before_s`` of
        searched audio before it, at least one in the ``t_after_s`` after its start."""
        lam = float(CFAR_CROSSING_RATE_PER_S["idle" if idle else "session"])
        return math.exp(-lam * max(0.0, t_before_s)) * (1.0 - math.exp(-lam * max(0.0, t_after_s)))

    # -- deterministic draws ------------------------------------------------------------- #
    def draw(self, *tag) -> float:
        key = tuple(tag)
        got = self._cache.get(key)
        if got is None:
            # Integers only: ``hash`` of a str is salted per process and would unpair runs.
            h = [self.seed & 0xFFFFFFFF] + [int(t) & 0xFFFFFFFF for t in key]
            got = self._cache[key] = float(np.random.default_rng(h).random())
        return got

    def seen(self, listener_idx: int, em_idx: int, rung, snr4k_db, fs) -> bool:
        """Did the energy tracker see this burst's carrier? (the calibrated draw)"""
        return self.draw(listener_idx, em_idx, 1) < self.p_carrier(rung, snr4k_db, fs)

    def seen_by(self, listener_idx: int, em_idx: int, rung, snr4k_db, fs, *,
                in_prior: bool = False, idle: bool = True,
                duration_s: float | None = None) -> str | None:
        """How, if at all, this window learns the burst is there: ``"detector"`` (the shipped
        receiver's crawl burst detector, the calibrated draw against :meth:`p_detect`; on the
        ``o2`` variant, the pre-build guess of a flat reach), ``"schedule"`` (O1: in session, the
        burst started inside the onset prior ``reply_at +/- guard`` + PTT jitter, so the scheduled
        decode lands on it), ``"carrier"`` (the energy tracker's draw, every variant), or
        ``None`` (the ceiling)."""
        if self.variant == "fixed" and is_crawl_rung(rung):
            if self.draw(listener_idx, em_idx, 3) < self.p_detect(rung, snr4k_db, duration_s):
                return "detector"
        if self.variant == "o2" and is_crawl_rung(rung):
            floor = _floor_db(rung)
            if snr4k_db is None or floor is None or float(snr4k_db) >= floor - ACQ_MARGIN_DB:
                return "detector"
        if self.variant == "o1" and in_prior and not idle and is_crawl_rung(rung):
            return "schedule"
        return "carrier" if self.seen(listener_idx, em_idx, rung, snr4k_db, fs) else None

    @staticmethod
    def in_onset_prior(t_start: float, t_open: float, turnaround_s: float) -> bool:
        """Does a burst starting at ``t_start`` fall inside the in-session onset prior
        (``StreamingReceiver._prior_window``: from ``reply_at - guard``, and the scheduled decode
        of O1 tolerates the peer keying up to the PTT jitter late)?"""
        lo = t_open + float(turnaround_s) - _ONSET_GUARD_S
        hi = t_open + float(turnaround_s) + _ONSET_GUARD_S + _PTT_JITTER_S
        return lo - 1e-9 <= float(t_start) <= hi + 1e-9

    def loc_lost(self, listener_idx: int, em_idx: int, t_before_s: float,
                 t_after_s: float, idle: bool = True) -> bool:
        return self.draw(listener_idx, em_idx, 2) < self.p_localization_lost(t_before_s,
                                                                              t_after_s, idle)
