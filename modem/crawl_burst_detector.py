"""O2 -- the crawl-family burst detector: the split-baud preamble correlator run incrementally.

Why it exists (owner gate 12, 2026-09-28; ``docs/bench_results/crawl_receive_defects_2026-09-28.md``
section 5). The streaming receiver's leader detector is the anchor rung's coherent Schmidl-Cox and its
burst-end detector is broadband trailing energy. Neither sees a split-baud crawl burst at the SNRs the
crawl rungs are declared at: measured on the real receiver, 0 of 432 crawl windows at floor -1..+3 dB@4k
resolved on the carrier, so every crawl turn waited for its ceiling (12-36 s after the burst) and an idle
robust-capable responder resolved at its 168 s ceiling whatever arrived, which is what blocked robust
establishment at depth. Every incumbent finds a burst's START from its own waveform's acquisition and
its END from the frame's known length (``docs/reference/prior_art_arq.md`` "Nobody guesses at
turnaround timing"); the crawl family already carries an acquisition that detects three dB below each
payload floor (T7, ``scripts/run_acquire_vs_decode.py``). This module is that acquisition, made
incremental and calibrated as a detector.

**The statistic is the acquirer's own.** :class:`~modem.fsk_acquisition.FSKAcquirer` scores a candidate
preamble start by the FRACTION of tone-bank energy landing on the pattern's tones, maximised over a
+-60 Hz CFO grid, and guards the argmax against a window that holds the burst in only a few symbols
(``min_energy_spread``). This detector computes the identical per-start statistic on the identical
tone bank (the candidate link's ``acq._grid``) -- so what it detects is what the decode will acquire --
but as a running computation over a ring of per-window energies, so each poll costs the new windows
only, never a pass over the whole buffer.

**The threshold is calibrated against noise, per preamble length, at a fixed false-alarm rate.** The
statistic is an argmax over CFO and always returns something -- on noise the L48 pattern reads about
0.6 -- so reading a crossing as a burst repeats this repo's standing error that the receiver is the
gate, not the correlator (T7's design note). The thresholds in :data:`NOISE_THRESHOLDS` are the
quantile of the per-start statistic on noise alone that gives :data:`FALSE_ALARM_PER_S` crossings per
second of searched audio, measured by ``scripts/run_crawl_detector_calibration.py`` and pinned here with
their provenance. Never pooled across lengths: a longer pattern averages more symbols and sits tighter
around chance.

**Start, then refine.** The first crossing arms a PROVISIONAL detection (so a receiver can hold its
ceiling open at once); the start is then refined to the argmax of the statistic over the following L
symbols, because at high SNR the fraction saturates before the true start (the last few symbols of an
early window already carry the burst) and the true start is the peak, not the first crossing. The
refined start moves later or not at all, so a hold sized from the provisional start never releases
early.

**What it feeds.** A :class:`Detection` names the pattern length, the refined start in capture seconds,
the peak statistic, and the candidate links of that length with each one's on-air length from the
preamble start (preamble + payload + tail silence, the emitter's own sample counts). The receiver
turns start + length into the burst's end (``arq/streaming_rx.py``). It never chooses the decoded
span: the decode inputs stay what they were, only their timing moves (R5(b)).

Evidence class of every constant here: ``sim`` unless the constant's comment says otherwise.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

__all__ = [
    "CrawlBurstDetector",
    "CrawlCandidate",
    "Detection",
    "DETECTOR_FS",
    "FALSE_ALARM_PER_S",
    "NOISE_THRESHOLDS",
    "candidate_from_link",
    "noise_threshold",
    "offline_metrics",
]

#: The rate the detector runs at: the crawl family's own (every robust rung is 4 kHz).
DETECTOR_FS = 4000.0

#: Crossings per second of searched audio the per-length thresholds are calibrated to, on noise alone.
#: One in a hundred minutes per pattern length (2026-10-05; was one in ten). In a full -15 dB@4k
#: session at the old rate, 23 of 38 detections were false alarms in clean simulated noise -- about
#: the calibrated rate over ~1 h of listening, since windows run to two minutes -- and each bought up
#: to six whole-buffer robust decodes: 1.8x receive CPU, sessions 0/3 complete against 3/3 without
#: the detector (`gate12_session_2026-10-05.md`). The cost of a crossing is one scheduled whole-buffer decode
#: and, when it lands past the ceiling, a hold of at most one candidate frame; it never shortens a
#: window (``arq/streaming_rx.py``), so the rate trades CPU against reach, nothing else.
FALSE_ALARM_PER_S = 1.0 / 6000.0

#: Per-pattern-length thresholds on the per-start statistic, calibrated on white Gaussian noise at
#: 4 kHz by ``scripts/run_crawl_detector_calibration.py`` (``results/crawl_detector_calibration.json``).
#: Filled in by that run and pinned by ``modem/tests/test_crawl_burst_detector.py`` against the JSON.
#: ``None`` for a length means "not calibrated": the detector refuses to arm that group rather than
#: guess (a wrong threshold is a silent detector or a chattering one, both worse than none).
NOISE_THRESHOLDS: dict[int, float | None] = {
    # 2026-10-05, `noise --hours 40 --heldout-hours 10`: white Gaussian noise at 4 kHz, 13.7 M / 13.5 M
    # / 13.3 M starts, at FALSE_ALARM_PER_S = 1/6000. Held-out event rates: 0.80 / 0.91 / 0.31 per hour
    # on the direct 4 kHz path and 0.2 / 1.1 / 0.5 through the 48 kHz streaming path (target 0.6/h).
    # Was 0.7324 / 0.6219 / 0.5868 at 1/600 (2026-09-28).
    48: 0.7514,
    192: 0.6314,
    384: 0.5944,
}

#: The decimation lowpass for a capture faster than :data:`DETECTOR_FS`: taps per unit of ratio, so a
#: 48 kHz capture gets 97 taps and the first alias band of the preamble tones (3520-3760 Hz for the
#: 240-480 Hz tone band) sits in the Hamming stopband (~53 dB). Cutoff below the crawl Nyquist.
_DECIM_TAPS_PER_RATIO = 8
_DECIM_CUTOFF_HZ = 1700.0


@dataclass
class CrawlCandidate:
    """One link the window may decode a crawl burst on, as the detector sees it.

    ``pattern`` is the preamble tone track (its length groups candidates); ``on_air_s`` is how long the
    burst stays on the air from the preamble's first sample -- preamble + payload + tail silence, from
    the modulator's own sample counts -- which is what turns a detected start into an end.
    ``link`` is whatever the caller wants back (the receiver passes the ``RungLink``); the detector
    never calls it.
    """

    pattern: np.ndarray
    on_air_s: float
    link: object = None
    label: str = ""


def candidate_from_link(rl, label: str = "") -> CrawlCandidate:
    """A :class:`CrawlCandidate` from a robust ``RungLink`` (its ``ota`` is a ``SplitBaudLink``)."""
    ota = rl.ota
    on_air = ((int(ota.preamble_samples) + int(ota.payload_samples)) / float(rl.fs)
              + float(ota.cfg.tail_silence_s))
    return CrawlCandidate(pattern=np.asarray(ota.pattern, dtype=int), on_air_s=float(on_air),
                          link=rl, label=label or getattr(rl, "name", ""))


@dataclass
class Detection:
    """One detected crawl preamble.

    ``start_s`` -- the preamble's first sample, in capture seconds (buffer sample / capture rate).
    ``pattern_len`` -- which pattern group fired. ``metric`` -- the statistic at ``start_s``.
    ``cfo_hz`` -- the CFO grid bin at the peak (coarse; a decode re-acquires). ``candidates`` -- the
    group's :class:`CrawlCandidate` list, shortest on-air first. ``provisional`` -- the first crossing,
    before the start is refined; the same ``ident`` is re-issued refined, with a start no earlier.
    """

    ident: int
    pattern_len: int
    start_s: float
    metric: float
    cfo_hz: float
    candidates: list = field(default_factory=list)
    provisional: bool = False
    floor_ratio: float = float("nan")   # median per-symbol energy under the pattern / noise floor


class _Decimator:
    """Streaming integer-ratio FIR decimator to :data:`DETECTOR_FS` (identity at ratio 1)."""

    def __init__(self, fs_in: float, fs_out: float = DETECTOR_FS):
        ratio = float(fs_in) / float(fs_out)
        if abs(ratio - round(ratio)) > 1e-9 or ratio < 1.0:
            raise ValueError(f"the crawl detector needs an integer capture/detector rate ratio, got "
                             f"{fs_in:g}/{fs_out:g}")
        self.ratio = int(round(ratio))
        self.fs_in, self.fs_out = float(fs_in), float(fs_out)
        self._phase = 0                  # input samples consumed since the last output sample
        if self.ratio == 1:
            self.taps = None
            self.group_delay_out = 0.0
            return
        from scipy.signal import firwin, lfilter_zi
        n = _DECIM_TAPS_PER_RATIO * self.ratio + 1
        self.taps = firwin(n, _DECIM_CUTOFF_HZ, fs=self.fs_in)
        self._zi = lfilter_zi(self.taps, [1.0]) * 0.0
        # A feature at input time t appears in the filtered stream at t + (n-1)/2 input samples.
        self.group_delay_out = ((n - 1) / 2.0) / self.ratio

    def feed(self, x: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=float)
        if x.size == 0:
            return x
        if self.taps is None:
            return x
        from scipy.signal import lfilter
        y, self._zi = lfilter(self.taps, [1.0], x, zi=self._zi)
        # Keep every ratio-th sample, the phase carried across chunks.
        first = (-self._phase) % self.ratio
        out = y[first::self.ratio]
        self._phase = (self._phase + x.size) % self.ratio
        return out


class _Group:
    """One pattern length: its correlator state and detection state."""

    def __init__(self, pattern: np.ndarray, wps: int, candidates: list, threshold: float | None,
                 min_energy_spread: float):
        self.pattern = np.asarray(pattern, dtype=int)
        self.L = int(self.pattern.size)
        self.offs = (np.arange(self.L) * wps).astype(int)
        self.span = int(self.offs[-1]) + 1              # windows a start needs to be complete
        self.candidates = sorted(candidates, key=lambda c: c.on_air_s)
        self.threshold = threshold
        self.min_energy_spread = float(min_energy_spread)
        self.floor_rejects = 0
        self.refine_windows = self.L * wps               # one preamble length of starts
        # detection state
        self.armed_at: int | None = None                 # start index of the first crossing
        self.best: tuple[float, int, int] | None = None  # (metric, start, cfo idx) since arming
        self.ident: int | None = None
        # instrument
        self.crossings = 0
        self.guard_rejects = 0


class CrawlBurstDetector:
    """Incremental split-baud preamble detector over a capture stream (module docstring).

    Parameters
    ----------
    candidates:
        The :class:`CrawlCandidate` list of every link the window may decode a crawl burst on. All
        must share one preamble geometry (tone bank, symbol length, hop); they are grouped by pattern
        length. The receiver builds this list from ``AdaptiveLink.robust_rx_candidate_links``.
    capture_fs:
        The capture rate the audio handed to :meth:`feed` is at (48 kHz on the mixed ladder).
    acq:
        The :class:`~modem.fsk_acquisition.FSKAcquirer` whose tone bank, hop and edge-lock guard the
        statistic is computed with -- the first candidate's, since they are all the same.
    thresholds:
        Per-length thresholds; default :data:`NOISE_THRESHOLDS`. A length with ``None`` is not armed.
    trace:
        Keep every completed start's statistic per group (``metrics[L]``) -- for calibration and for
        the tests that pin the streaming path to :func:`offline_metrics`. Off in production.
    """

    #: Seconds of capture whose median per-symbol energy is the noise floor (see ``noise_floor``).
    FLOOR_S = 1.0
    #: Reject a start whose median per-symbol energy under the pattern is below this multiple of the
    #: noise floor. 0 disables the guard (measurement mode).
    FLOOR_GAIN = 0.0

    def __init__(self, candidates: list, capture_fs: float, acq, *,
                 thresholds: dict[int, float | None] | None = None, trace: bool = False):
        if not candidates:
            raise ValueError("no crawl candidates: nothing to detect")
        self.fs_in = float(capture_fs)
        self.dec = _Decimator(self.fs_in, DETECTOR_FS)
        self.acq = acq
        self.sps = int(acq.sps)
        self.hop = int(acq.hop)
        self.wps = self.sps // self.hop
        if self.wps * self.hop != self.sps:
            raise ValueError("the detector needs a drift-free preamble grid (sps a multiple of hop)")
        self.grid = np.asarray(acq._grid)                # (m, n_cfo, sps) complex
        self.m, self.n_cfo = int(self.grid.shape[0]), int(self.grid.shape[1])
        self.cfos = np.asarray(acq.cfos, dtype=float)
        thr = NOISE_THRESHOLDS if thresholds is None else thresholds
        by_len: dict[int, list] = {}
        for c in candidates:
            by_len.setdefault(int(c.pattern.size), []).append(c)
        self.groups: list[_Group] = []
        for L, cs in sorted(by_len.items()):
            pat = cs[0].pattern
            for c in cs[1:]:
                if not np.array_equal(c.pattern, pat):
                    raise ValueError(f"two L{L} candidates carry different preamble patterns")
            self.groups.append(_Group(pat, self.wps, cs, thr.get(L), float(acq.min_energy_spread)))
        self.span = max(g.span for g in self.groups)
        # The ring must hold every window the OLDEST start a batch completes still needs, so its
        # slack over the longest span bounds the batch; `feed` splits a larger feed into batches of
        # at most `_BATCH_WINDOWS` (a 0.1 s poll at 4 kHz is ~10 windows).
        self.ring_n = self.span + self._BATCH_WINDOWS
        # per-window energies at every (tone, cfo), plus the totals the fraction divides by
        self._ep = np.zeros((self.ring_n, self.m, self.n_cfo))
        self._eall = np.zeros((self.ring_n, self.n_cfo))
        self._emean = np.zeros(self.ring_n)
        self._pending = np.zeros(0)                       # decimated samples not yet in a window
        self._n_windows = 0                               # windows computed so far
        # Noise-floor guard (2026-10-05). The fraction statistic is ENERGY-weighted, so a start that
        # lies mostly over noise with a few symbols over a strong burst is scored by those few loud
        # symbols and crosses the threshold by chance -- in a -15 dB@4k session half the detections
        # reported a start ~one preamble length before the burst. The spread guard (median/mean
        # < min_energy_spread) is calibrated for strong signals and passes these at -15 dB. A true,
        # aligned preamble has signal in most of its symbols, so the MEDIAN per-symbol energy under
        # the pattern sits above the noise floor; a mostly-noise start, or pure noise, sits on it.
        # The floor is the median per-symbol energy over the first FLOOR_S of the capture (a listen
        # window opens on the reply gap, which no peer can have keyed into).
        self._floor_windows = max(8, int(round(self.FLOOR_S * self.starts_per_s)))
        self._floor_vals: list = []
        self.noise_floor: float | None = None
        self._next_ident = 0
        self.trace = bool(trace)
        self.metrics: dict[int, list] = {g.L: [] for g in self.groups} if trace else {}
        self.detections: list[Detection] = []
        self.windows_fed = 0

    # ---- geometry ------------------------------------------------------- #
    @property
    def starts_per_s(self) -> float:
        return DETECTOR_FS / self.hop

    def start_to_capture_s(self, w0: int) -> float:
        """Capture-elapsed seconds of the preamble start at window ``w0`` (decimation delay removed)."""
        return (w0 * self.hop - self.dec.group_delay_out) / DETECTOR_FS

    def armed_lengths(self) -> tuple[int, ...]:
        return tuple(g.L for g in self.groups if g.threshold is not None)

    # ---- the stream --------------------------------------------------- #
    #: Windows scored per batch (and the ring's slack over the longest pattern span).
    _BATCH_WINDOWS = 64

    def feed(self, audio_in: np.ndarray) -> list[Detection]:
        """Consume new capture audio; return the detections it completes (provisional or refined)."""
        x = self.dec.feed(np.asarray(audio_in, dtype=float))
        if x.size:
            self._pending = np.concatenate([self._pending, x]) if self._pending.size else x
        out: list[Detection] = []
        while True:
            n_new = 0
            if self._pending.size >= self.sps:
                n_new = (self._pending.size - self.sps) // self.hop + 1
            if n_new <= 0:
                return out
            out.extend(self._feed_windows(min(n_new, self._BATCH_WINDOWS)))

    def _feed_windows(self, n_new: int) -> list[Detection]:
        idx = np.arange(n_new)[:, None] * self.hop + np.arange(self.sps)[None, :]
        segs = self._pending[idx]                                    # (n_new, sps) real
        consumed = n_new * self.hop
        self._pending = self._pending[consumed:]
        mf = np.einsum("ws,ics->wic", segs, self.grid)               # (n_new, m, n_cfo)
        E = np.abs(mf) ** 2
        w = self._n_windows + np.arange(n_new)
        slots = w % self.ring_n
        self._ep[slots] = E
        self._eall[slots] = E.sum(axis=1)
        self._emean[slots] = self._eall[slots].mean(axis=1)
        self._n_windows += n_new
        if self.noise_floor is None:
            self._floor_vals.extend(self._emean[slots].tolist())
            if len(self._floor_vals) >= self._floor_windows:
                self.noise_floor = float(np.median(self._floor_vals[: self._floor_windows]))
                self._floor_vals = []
        self.windows_fed += n_new
        out: list[Detection] = []
        for g in self.groups:
            out.extend(self._score_group(g, w))
        self.detections.extend(out)
        return out

    def _score_group(self, g: _Group, new_w: np.ndarray) -> list[Detection]:
        """Score every start this batch of windows completes for group ``g``; run its detector."""
        # A start w0 is complete once window w0 + offs[-1] exists.
        last = int(new_w[-1])
        first = int(new_w[0])
        w0_hi = last - g.span + 1                                    # inclusive, newest complete start
        w0_lo = max(0, first - g.span + 1)
        if w0_hi < w0_lo:
            return []
        w0s = np.arange(w0_lo, w0_hi + 1)
        gather = (w0s[:, None] + g.offs[None, :]) % self.ring_n       # (n, L)
        ep = self._ep[gather, g.pattern[None, :], :]                  # (n, L, n_cfo)
        num = ep.sum(axis=1)
        den = self._eall[gather].sum(axis=1)                         # (n, n_cfo)
        corr = num / (den + 1e-12)
        if g.min_energy_spread > 0.0:
            per_sym = self._emean[gather]                            # (n, L)
            spread = np.median(per_sym, axis=1) / (per_sym.mean(axis=1) + 1e-30)
            bad = spread < g.min_energy_spread
            if bad.any():
                g.guard_rejects += int(bad.sum())
                corr = np.where(bad[:, None], 0.0, corr)
        ratio = np.full(w0s.size, np.nan)
        if self.noise_floor is not None and self.noise_floor > 0.0:
            ratio = np.median(self._emean[gather], axis=1) / self.noise_floor
            if self.FLOOR_GAIN > 0.0:
                weak = ratio < self.FLOOR_GAIN
                if weak.any():
                    g.floor_rejects += int(weak.sum())
                    corr = np.where(weak[:, None], 0.0, corr)
        ci = np.argmax(corr, axis=1)
        met = corr[np.arange(w0s.size), ci]
        if self.trace:
            self.metrics[g.L].extend(met.tolist())
        if g.threshold is None:
            return []
        out: list[Detection] = []
        for k in range(w0s.size):
            w0, mval = int(w0s[k]), float(met[k])
            if g.armed_at is None:
                if mval >= g.threshold:
                    g.crossings += 1
                    g.armed_at = w0
                    g.best = (mval, w0, int(ci[k]), float(ratio[k]))
                    g.ident = self._next_ident
                    self._next_ident += 1
                    out.append(self._detection(g, provisional=True))
                continue
            if mval > g.best[0]:
                g.best = (mval, w0, int(ci[k]), float(ratio[k]))
            if w0 - g.armed_at >= g.refine_windows:
                out.append(self._detection(g, provisional=False))
                g.armed_at, g.best, g.ident = None, None, None
        return out

    def _detection(self, g: _Group, provisional: bool) -> Detection:
        mval, w0, ci, fr = g.best
        return Detection(ident=int(g.ident), pattern_len=g.L, start_s=self.start_to_capture_s(w0),
                         metric=float(mval), cfo_hz=float(self.cfos[ci]),
                         candidates=list(g.candidates), provisional=provisional, floor_ratio=fr)

    def flush(self) -> list[Detection]:
        """Finish any armed group with the best start seen so far (end of a finite record)."""
        out = []
        for g in self.groups:
            if g.armed_at is not None:
                out.append(self._detection(g, provisional=False))
                g.armed_at, g.best, g.ident = None, None, None
        self.detections.extend(out)
        return out


# ---- the offline twin: the same statistic over a whole 4 kHz record, for calibration -------- #
def offline_metrics(audio4k: np.ndarray, acq, pattern: np.ndarray,
                    chunk: int = 4096) -> tuple[np.ndarray, np.ndarray]:
    """The per-start statistic (max over CFO) and its CFO index over a whole 4 kHz record.

    Same tone bank, same fraction, same edge-lock guard as :class:`CrawlBurstDetector`; computed in
    chunks of windows, the pattern sum by FFT correlation per timing phase. ``test_crawl_burst_detector``
    pins the two paths to each other; this one is for calibration sweeps over hours of noise.
    """
    x = np.asarray(audio4k, dtype=float)
    sps, hop = int(acq.sps), int(acq.hop)
    wps = sps // hop
    grid = np.asarray(acq._grid)
    m, n_cfo = grid.shape[0], grid.shape[1]
    pattern = np.asarray(pattern, dtype=int)
    L = pattern.size
    offs = np.arange(L) * wps
    n_w = (x.size - sps) // hop + 1
    if n_w <= offs[-1]:
        return np.zeros(0), np.zeros(0, dtype=int)
    E = np.empty((n_w, m, n_cfo))
    for a in range(0, n_w, chunk):
        b = min(n_w, a + chunk)
        idx = (np.arange(a, b)[:, None] * hop + np.arange(sps)[None, :])
        E[a:b] = np.abs(np.einsum("ws,ics->wic", x[idx], grid)) ** 2
    eall = E.sum(axis=1)                                             # (n_w, n_cfo)
    emean = eall.mean(axis=1)
    n0 = n_w - offs[-1]                                              # complete starts
    num = np.zeros((n0, n_cfo))
    den = np.zeros((n0, n_cfo))
    # offs[k] = k*wps: per timing phase p, start w0 = p + wps*j sums E[p + wps*(j+k), pattern[k]].
    ind = [(pattern == i).astype(float) for i in range(m)]
    for p in range(wps):
        seq = E[p::wps]                                              # (nj, m, n_cfo)
        seqall = eall[p::wps]
        nj = seq.shape[0]
        n_out = nj - L + 1
        if n_out <= 0:
            continue
        acc = np.zeros((n_out, n_cfo))
        for i in range(m):
            acc += _corr_valid(seq[:, i, :], ind[i])
        accd = _corr_valid(seqall, np.ones(L))
        w0 = p + wps * np.arange(n_out)
        keep = w0 < n0
        num[w0[keep]] = acc[keep]
        den[w0[keep]] = accd[keep]
    corr = num / (den + 1e-12)
    if acq.min_energy_spread > 0.0:
        for a in range(0, n0, chunk):
            b = min(n0, a + chunk)
            per_sym = emean[(np.arange(a, b)[:, None] + offs[None, :])]
            spread = np.median(per_sym, axis=1) / (per_sym.mean(axis=1) + 1e-30)
            corr[a:b][spread < acq.min_energy_spread] = 0.0
    ci = np.argmax(corr, axis=1)
    return corr[np.arange(n0), ci], ci


def _corr_valid(seq: np.ndarray, taps: np.ndarray) -> np.ndarray:
    """``out[j] = sum_k seq[j+k] * taps[k]`` for every j with the whole window inside ``seq``,
    per column of ``seq`` (FFT along axis 0)."""
    n, L = seq.shape[0], taps.size
    n_out = n - L + 1
    nfft = 1 << int(np.ceil(np.log2(n + L)))
    S = np.fft.rfft(seq, n=nfft, axis=0)
    T = np.fft.rfft(taps[::-1], n=nfft)
    y = np.fft.irfft(S * T[:, None], n=nfft, axis=0)
    return y[L - 1:L - 1 + n_out]


def noise_threshold(metrics: np.ndarray, starts_per_s: float,
                    false_alarm_per_s: float = FALSE_ALARM_PER_S) -> float:
    """The per-start threshold giving ``false_alarm_per_s`` crossings on the noise ``metrics``.

    ``p = false_alarm_per_s / starts_per_s`` is the per-start exceedance; adjacent starts overlap
    (a run of crossings is one detection event), so the realised EVENT rate is at or below the target,
    which the calibration run measures and reports beside this."""
    m = np.asarray(metrics, dtype=float)
    p = float(false_alarm_per_s) / float(starts_per_s)
    return float(np.quantile(m, 1.0 - p))
