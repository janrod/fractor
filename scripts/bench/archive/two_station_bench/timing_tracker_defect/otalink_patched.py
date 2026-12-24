"""FROZEN FORK -- do not measure against this file. See modem/otalink.py.

This is a copy of ``modem/otalink.py`` taken during the timing-tracker-defect
investigation, kept so that investigation's numbers stay reproducible. It is NOT the
shipped receiver and has not tracked it: the original has since grown from 1097 to
1446 lines and the two now differ by ~620 diff lines, including the matched-filter
guard (``_MF_GUARD_SYMBOLS``) and the SNR-report gap machinery this copy predates.

Anything measured here describes a receiver Fractor no longer has. That is the trap
CLAUDE.md P5 already records for this directory's other reproduction scripts -- a
2400 Bd ``TurboLink`` paired with a ``PassbandModem`` that now means 2000 -- at the
scale of a whole receiver. Re-run it only to reproduce the historical result; for any
current question import ``modem.otalink`` instead.

The original module docstring follows.

Full over-the-air link: one path from bits to real audio and back.

This is the bridge item (docs/archive/acquisition_progress.md §Next.1): compose the
already-validated pieces into a single end-to-end chain that a real pair of
radios could actually run, and fold the acquisition preamble into the frame.

    TX:  message
         -> TurboLink.modulate            (LDPC + interleave + spread + framing,
                                            symbol/chip stream, docs/turbo_link)
         -> [repeated acquisition preamble | turbo stream]   (one symbol stream)
         -> PassbandModem.to_audio        (RRC + upconvert -> real SSB audio,
                                            the WAV the FTX-1F transmits)

    channel (external): SSB filters + HF multipath + Doppler + a carrier-
                        frequency offset from two independent radios' dials/TCXOs
                        + real AWGN. All of it is *real audio*.

    RX:  PassbandModem downconvert + matched filter   (complex baseband)
         -> estimate_cfo_timing            (Schmidl-Cox on the repeated preamble:
                                            coarse frame timing + CFO, Hz)
         -> de-rotate by -CFO              (kills the constellation spin that
                                            would otherwise wreck the coherent
                                            turbo equalizer)
         -> fine symbol timing             (correlate the *unique* turbo PN
                                            preamble -> sample-exact frame start,
                                            free of the repeated preamble's
                                            Ls-symbol periodic ambiguity)
         -> decimate to symbol rate
         -> TurboLink.demodulate           (turbo equalize + LDPC decode)

Why two timing steps. The repeated preamble gives a CFO-immune *coarse* timing
(a broad correlation plateau) and the CFO itself, but its self-similarity makes
it ambiguous to ±Ls symbols and its plateau peak sits several symbols off the
true frame start. The turbo frame already begins with a long *non-repeating* PN
preamble; correlating against that (after CFO removal) pins the frame start to a
single sample. Nothing new is transmitted for fine timing — it reuses a preamble
the frame already had.

What the equalizer absorbs for free. The radios' SSB crystal filters, the audio
path colouring, and the HF multipath all appear at the RX as one linear channel
in *symbols* after matched-filter decimation; the turbo link's channel estimator
already estimates and equalizes exactly that. So this module adds I/O, a mixer,
and synchronization — not a new equalizer.

Sample-clock drift. Two independent sound cards run a few ppm apart, so the RX
symbol-sampling instant creeps across a long frame (hundreds of ppm ⇒ more than
a full symbol of drift by the end — enough to break the link on its own). The
receiver estimates this with a *pilot-aided linear timing tracker* (``track_
timing``): it walks the frame's known runs (preamble + pilots) left to right,
each local timing search seeded by the running estimate so the between-run drift
stays under half a symbol (unambiguous), then least-squares-fits the timing ramp
and resamples the data at the drifted instants. A single clock *ratio* is the
right model — ppm is effectively constant over one frame. Random sub-symbol
jitter (a Gardner loop's domain) is beyond this linear model and not separately
tracked.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.signal import hilbert

from .acquisition import estimate_cfo_timing, make_repeated_preamble
from .passband import PassbandModem
from .snr import PACTOR4_REF_BW, estimate_snr4k_db
from .turbo_link import TurboLink, TurboLinkResult

__all__ = ["OTALinkConfig", "OTALink", "OTARxInfo"]


def _subtract_tones(bb: np.ndarray, max_tones: int = 4,
                    min_over_median_db: float = 10.0) -> tuple[np.ndarray, int]:
    """Remove steady carriers from a window by exact tone subtraction.

    A steady carrier is self-similar at every lag, so it floors the whole Schmidl-Cox
    trace and pins the CFAR ratio to ~1 — measured 0/20 CONNECT detections under a
    carrier even 10 dB *below* the signal. Bin-nulling (``excise_narrowband``) is not
    enough here: over a multi-second window the un-tapered carrier leaks far past the
    nulled bins, and the detector is far more tone-sensitive than the equalizer that
    module serves. So: find the strongest spectral line, refine its frequency by
    parabolic interpolation, project out the complex exponential exactly, repeat.
    Leakage-free by construction; on a tone-free window the strongest "line" is one
    frequency of broadband noise/PN whose projected energy is negligible, and the
    ``min_over_median_db`` guard skips subtraction entirely.
    """
    y = np.asarray(bb, dtype=complex).copy()
    n = y.size
    t = np.arange(n)
    removed = 0
    for _ in range(int(max_tones)):
        spec = np.fft.fft(y)
        p = np.abs(spec)
        k = int(np.argmax(p))
        med = float(np.median(p))
        if med <= 0.0 or 20.0 * np.log10(p[k] / med) < min_over_median_db:
            break
        # Frequency refinement by direct projection maximisation: a parabola on the
        # raw (un-windowed) sinc peak is biased, and the biased residual after
        # subtraction still floors the metric at high carrier levels. Two zoom
        # stages over ±0.6 bin land within ~1e-3 bin — residual < −60 dB.
        f0 = k / n
        span = 0.6 / n
        for _zoom in range(2):
            cand = f0 + np.linspace(-span, span, 13)
            proj = [abs(np.vdot(np.exp(2j * np.pi * fc * t), y)) for fc in cand]
            f0 = float(cand[int(np.argmax(proj))])
            span /= 6.0
        osc = np.exp(2j * np.pi * f0 * t)
        amp = np.vdot(osc, y) / n                                # exact LS projection
        y -= amp * osc
        removed += 1
    return y, removed


@dataclass(frozen=True)
class OTALinkConfig:
    """Acquisition-preamble geometry (in symbols/chips at the modem rate).

    ``ls`` (sub-sequence length) and ``m`` (repeat count) set the Schmidl-Cox
    trade-off: the unambiguous CFO range is ``fs/(2*ls)`` and more repeats
    average down the timing/CFO noise. Ls=16, M=16 at 2400 baud gives **±75 Hz**
    (``OTARxInfo.cfo_capture_hz``) — which is **less than the dial offset this
    project models**: ``channel_sim.profiles.dial_offset_hz`` documents and
    enforces ±150 Hz for two SSB radios' dial + TCXO error, so the earlier claim
    that ±75 Hz is "ample (tens of Hz)" understated the impairment by 2x. Outside
    the capture range the estimate *wraps* — a true +120 Hz reads −32.9 Hz with an
    unchanged metric (0.982) and CFAR ratio (249), i.e. silently and confidently
    wrong. ``cfo_wrap_candidates`` resolves that receiver-side; the geometry
    itself is not widened because ``ls`` is a wire parameter (both ends must
    agree), so changing it retires every archived station and bench capture.
    ``preamble_seed`` seeds the repeated PN sequence.
    """

    ls: int = 16
    m: int = 16
    preamble_seed: int = 0xACE1
    # Prewhitening front end for co-channel-carrier (QRM) robustness. A steady in-band
    # carrier is self-similar at every lag, so it raises a tall Schmidl-Cox plateau the
    # timing detector's argmax picks over the preamble; acquisition — not the equalizer —
    # is the carrier bottleneck (the detector is far more tone-sensitive; §_subtract_tones).
    # Frequency-domain whitening flattens the interferer's spectral spike before acquisition
    # *and* decode — the optimal front end for a known preamble in colored (carrier+noise)
    # interference, and, unlike exact tone subtraction, it handles a REAL spectrally-spread
    # drifting carrier and one sitting on the signal centre. Measured on a real transceiver
    # carrier: raw acquisition holds to −3 dB SIR (already past the sim's 0 dB excision
    # baseline); whitening extends it to ≤ −15 dB SIR, with no clean-channel or deep-SNR
    # regression (docs/bench_results/qrm_bench_ftx1f.md). Off by default pending the fading/HF
    # question (whitening also flattens channel selectivity the equalizer estimates); the
    # owner sets the engage policy (always-on vs tone-triggered).
    whiten_qrm: bool = False
    whiten_smooth_hz: float = 50.0  # PSD-smoothing width: >> carrier width, << signal BW
    # Pilot-aided linear sample-clock / timing-drift tracking (two sound cards
    # differ by a few ppm). Estimates a per-symbol timing ramp from the known
    # runs and resamples the data at the drifted instants. Harmless at zero drift
    # (fits ~0 slope), so it is on by default.
    track_timing: bool = True
    # Minimum t-statistic (|slope| / its LS standard error over the frame's known runs)
    # for the tracker's slope to be applied; below it only the mean offset is kept. See
    # :meth:`OTALink._track_timing`. 0 restores the ungated fit.
    track_slope_t_min: float = 4.0
    # Fine residual-CFO refinement from the known (preamble+pilot) symbols.
    # Schmidl-Cox pins CFO only to ~0.1-0.5 Hz; a spread turbo frame is R symbols
    # longer, so even a few-tenths-Hz residual accumulates enough phase across the
    # frame to break the coherent equalizer (measured: a 0.15 Hz residual kills a
    # spread-8 decode that closes at 0.01 Hz). The known symbols span the whole
    # frame -> a long baseline that resolves the residual far finer than the short
    # acquisition preamble can. On by default; harmless (~0 Hz) with no residual.
    fine_cfo: bool = True
    fine_cfo_range_hz: float = 0.6  # +/- fine residual search span
    fine_cfo_points: int = 121  # grid points (0.01 Hz step at the default range)
    # Wide coarse pre-stage for the residual-CFO search. The 0.6 Hz fine span
    # above assumes Schmidl-Cox pins the coarse CFO to ~0.1-0.5 Hz. Over a real
    # RF link that assumption breaks: the coarse estimate on a noisy preamble
    # (and, on the HackRF bench, an out-of-band coarse pilot read across a
    # sample-clock offset) leaves a *several*-Hz residual -- measured ~+5.3 Hz on
    # a 915 MHz HackRF->HackRF capture -- far wider than the fine grid can clean
    # up, so the residual accumulates phase across the frame and breaks the
    # coherent decode (measured: FER 0.30 -> 0.03 at +30 dB SNR@4k once the
    # residual is captured; docs/bench_results). A cheap wide coarse grid first
    # brings the residual inside the fine span, then the fine stage resolves it to
    # <0.1 Hz. At zero residual the coarse stage returns exactly 0.0 and the fine
    # stage is bit-identical to the single-stage search, so the validated
    # symbol-rate results are unchanged. Set the range to 0 to disable the stage.
    fine_cfo_coarse_range_hz: float = 12.0  # +/- wide pre-search span (0 disables)
    fine_cfo_coarse_points: int = 241  # 0.1 Hz step at the default range
    # Wrap-candidate resolution for the coarse CFO. Schmidl-Cox reads the CFO from one
    # autocorrelation lag, so it is unambiguous only within +-fs/(2*ls*sps) = +-75 Hz at
    # the deployed geometry, while `channel_sim.profiles.dial_offset_hz` models +-150 Hz.
    # Beyond it the estimate aliases by k*fs/(ls*sps) = k*150 Hz and the frame does not
    # decode, with no diagnostic: metric ~0.98 and cfar_ratio ~250 on every wrong row.
    # This is the number of wrap steps k searched EITHER SIDE of the coarse estimate; the
    # frame's own non-repeating PN preamble is the likelihood (its fine-timing correlation
    # peak), so nothing new is transmitted and the change is receiver-only -- it
    # interoperates with every archived station and every recorded capture.
    # 0 = today's single-hypothesis behaviour, exactly. Measured (rung 3, SNR@4k 20 dB):
    # correct on 6/6 dial offsets in +-150 Hz at a 4.9x argmax margin, still 2.81x at
    # SNR@4k -3 dB, below rung 3's own waterfall.
    #
    # Cost, paid once per ACQUISITION (once per key-down, not per frame) -- and it is a
    # ratio that does NOT travel between machines, so both measurements are recorded with
    # their platform. The scan is dominated by `_fine_timing`'s per-sample Python loop
    # while the decode it is measured against is dominated by NumPy/BLAS, so the two do
    # not scale together. On the project's cloud container: 0.32-0.40x of one single-frame
    # `receive_burst` (that box: 199/138/126 ms for rungs 3/1/0), ~2% of a 16-frame rung-0
    # burst. On an Apple-silicon dev box: 0.55x/0.93x/0.88x at rungs 3/1/0 (74.8/39.5/44.9
    # ms baselines) and 10.0% of a 16-frame rung-0 burst, 5.8% at rung 3. Absolute cost is
    # 37-42 ms in both; it is the denominator that moved. Real-time feasibility is a Pi/C
    # question either way and cannot be answered from a Python timing (CLAUDE.md).
    cfo_wrap_candidates: int = 1


@dataclass
class OTARxInfo:
    """What the receiver recovered about synchronization, for diagnostics."""

    cfo_hz: float
    coarse_timing: int
    frame_start: int  # matched-filter sample index of turbo-stream symbol 0
    # Schmidl-Cox correlation peak, ≈[0, 1]. It exceeds 1 where the leading sub-block
    # carries more energy than the second (a burst edge or an impulse) — measured
    # 1.1391 — because R is the sliding energy of the second block only. The bound is
    # not load-bearing: the detection statistic is `cfar_ratio` = metric/metric_median,
    # which is scale-free.
    metric: float
    clock_ppm: float = 0.0  # estimated TX/RX sample-clock offset (ppm)
    snr4k_db: float = float("nan")  # estimated SNR @ 4 kHz (NaN if no gap)
    metric_median: float = 0.0  # CFAR noise reference (trace median, peak excluded)
    gated: bool = False  # True: the detection gate fired; nothing was demodulated
    # Half-width of the Schmidl-Cox CFO capture range, ``audio_fs / (2*ls*sps)`` Hz — the
    # bound outside which ``cfo_hz`` is an alias rather than the offset (75.0 Hz at the
    # deployed geometry, against the +-150 Hz `channel_sim.profiles.dial_offset_hz` models).
    # Reported so a caller or a log can see the bound instead of re-deriving it.
    cfo_capture_hz: float = float("nan")
    # True when the wrap-candidate scan ran AND agreed with k = 0, i.e. the coarse estimate
    # needed no unwrapping. False when the scan selected a non-zero k (a wrap was found and
    # corrected -- ``cfo_hz`` is then the unwrapped value) and False when the scan did not
    # run at all (``cfo_wrap_candidates = 0``). It is therefore an "unambiguous as read"
    # flag, not a "a wrap was fixed" flag; the two False cases are deliberately not
    # separated because no caller in this repo distinguishes them.
    cfo_wrap_resolved: bool = False
    # Per-decoded-frame channel snapshots for the live Doppler estimate: a list of
    # ``(snaps (K, n_taps), dt_s)`` from :meth:`QAMTurboLink.channel_snapshots`, one entry per
    # frame that carried a usable pilot run. The link layer feeds these to a rolling
    # :class:`modem.doppler.DopplerTracker` so on-air rung selection can measure the fading rate
    # instead of relying on an operator-declared Doppler. Empty for the floor/robust families.
    channel_snaps: list = field(default_factory=list)

    @property
    def cfar_ratio(self) -> float:
        """Peak over trimmed-median — the detection statistic (one definition; see
        AcquisitionResult.cfar_ratio)."""
        return self.metric / max(self.metric_median, 1e-12)


class OTALink:
    """A :class:`TurboLink` wrapped for transmission as real passband audio.

    Owns the turbo link (coding + framing + turbo equalizer) and the passband
    modem (RRC + up/downconversion), and adds the acquisition preamble and the
    receive-side synchronization that a two-radio link needs.
    """

    def __init__(
        self,
        turbo: TurboLink,
        passband: PassbandModem | None = None,
        config: OTALinkConfig | None = None,
    ):
        self.turbo = turbo
        self.pm = passband or PassbandModem()
        self.cfg = config or OTALinkConfig()
        self._preamble = make_repeated_preamble(
            self.cfg.ls, self.cfg.m, self.cfg.preamble_seed
        ).astype(complex)

    @property
    def preamble_symbols(self) -> int:
        """Length of the prepended repeated acquisition preamble, in symbols."""
        return self.cfg.ls * self.cfg.m

    # ------------------------------------------------------------------ #
    def transmit(self, message: np.ndarray) -> tuple[np.ndarray, dict]:
        """message -> (real passband audio, turbo frame metadata).

        The metadata is the same object :meth:`TurboLink.demodulate` consumes;
        it is returned so a caller (or a test harness) can decode after the
        channel. On a real link the receiver knows the frame geometry from the
        protocol, so it reconstructs this itself — here we pass it through.
        """
        stream, meta = self.turbo.modulate(message)
        full = np.concatenate([self._preamble, np.asarray(stream, dtype=complex)])
        audio = self.pm.to_audio(full)
        return audio, meta

    # ------------------------------------------------------------------ #
    def transmit_burst(self, messages) -> tuple[np.ndarray, dict]:
        """Several frames behind ONE acquisition preamble, for a single key-down.

        The preamble is a fixed cost — 256 symbols, 0.107 s — so paying it per frame hurts
        most exactly where the block is shortest, i.e. at the fast rungs the speed claim
        depends on. At the top selectable rung a block is 0.224 s, so a per-frame preamble
        burns **32% of every frame**; amortising it over a burst is worth ~1.32x there
        (``docs/archive/project_tracker.md``, the speed roadmap).

        All frames share one geometry, so one ``meta`` describes them all.
        """
        streams, meta = [], None
        for m in messages:
            stream, meta = self.turbo.modulate(np.asarray(m, dtype=int))
            streams.append(np.asarray(stream, dtype=complex))
        if meta is None:
            raise ValueError("transmit_burst needs at least one message")
        full = np.concatenate([self._preamble] + streams)
        return self.pm.to_audio(full), meta

    def _gate_and_acquire(self, audio: np.ndarray, meta: dict, n_stream: int,
                          gate_k: float | None):
        """Shared burst front end: detect, gate (with tone-subtraction rescue), acquire.

        The one implementation both burst paths (:meth:`receive_burst`,
        :meth:`receive_burst_fs`) run before their per-frame decode loop. Extracting it kills
        a drift class the 2026-08-29 review flagged and had already bitten: the two paths
        carried the gate/escalation/CFO/SNR block by copy-paste, and the fs (T/2) copy had
        silently fallen out of parity — it never called :meth:`_slot_extent_skip`, so it
        turbo-decoded every empty tail slot at T/2's ~1.44x cost and fed their noise
        ``channel_llr`` to Chase (review §10 cleanup / Tier-2 "T/2 path … silently lacks
        ``_slot_extent_skip``"). One helper means one gate decision for both paths.

        Returns ``(mf, info)`` on a passed window (``mf`` matched-filter output ready for the
        per-frame loop, ``info`` with ``cfo_hz``/``frame_start``/``snr4k_db`` filled), or
        ``(None, info)`` with ``info.gated=True`` when the CFAR gate fires after escalation —
        the caller then returns ``([None]*n_frames, info)`` without demodulating anything
        (docs/reference/prd_acquisition_gate.md).
        """
        bb, acq = self._detect(audio)
        if self._gate_fires(acq, gate_k):
            # Escalation before declaring silence: a steady carrier floors the whole
            # Schmidl-Cox trace (ratio ≈ 1 — measured 0/20 CONNECT detections under a
            # carrier even 10 dB below the signal), so a fired gate may mean "tone", not
            # "empty". Subtract spectral lines and re-detect; if a preamble emerges, keep
            # the tone-free baseband for the decode too (the carrier breaks the equalizer
            # as well — the excision principle). Clean windows never pay this: the plain
            # detect either passed already or found no line above the guard. Measured:
            # 20/20 CONNECT detections restored at C/S −10…+10 dB; C/S ≥ +20 (SIR −20,
            # undecodable regardless) remains gated — a documented boundary, not a loss.
            bb_clean, n_tones = _subtract_tones(bb)
            if n_tones:
                acq2 = self._detect_bb(bb_clean)
                if not self._gate_fires(acq2, gate_k):
                    bb, acq = bb_clean, acq2
                    # Downstream stages (_refine_cfo, _estimate_snr) re-read `audio`, so
                    # reconstruct the tone-free passband too — otherwise the equalizer
                    # decodes the carrier the escalation just removed and the reported
                    # SNR is measured on the interferer (review: finder A3).
                    t_r = np.arange(bb.size)
                    audio = np.real(bb * np.exp(
                        2j * np.pi * self.pm.carrier_hz * t_r / self.pm.audio_fs))
                else:
                    acq = acq2
            if self._gate_fires(acq, gate_k):
                info = OTARxInfo(cfo_hz=acq.cfo_hz, coarse_timing=acq.timing,
                                 frame_start=-1, metric=acq.metric,
                                 metric_median=acq.metric_median, gated=True,
                                 cfo_capture_hz=self._cfo_capture_hz())
                return None, info
        mf, info = self._complete_acquire(bb, acq)
        if self.cfg.fine_cfo:
            mf, info.cfo_hz = self._refine_cfo(audio, mf, meta, info)
        info.snr4k_db = self._estimate_snr(audio, info.coarse_timing, n_stream)
        return mf, info

    def receive_burst(self, audio: np.ndarray, meta: dict, n_frames: int,
                      noise_var: float | None = None, gate_k: float | None = None):
        """Decode ``n_frames`` frames from ONE acquisition.

        Synchronise once on the leading preamble, then walk the burst frame by frame. Timing
        is re-tracked per frame against that frame's own known symbols, anchored at its own
        start, so clock drift accumulating across a long key-down is followed rather than
        assumed away — the thing that decides whether one acquisition can actually serve a
        whole burst.

        ``gate_k`` (None = off) arms the CFAR acquisition gate: if the Schmidl-Cox peak is
        below ``gate_k`` × the metric-trace median, the window is declared empty and no
        demodulation runs — ``([None]*n_frames, info)`` with ``info.gated=True`` comes back
        after only the detect pass (docs/reference/prd_acquisition_gate.md).

        Returns ``(results, info)`` with one result per frame; a frame that runs past the end
        of the recording comes back as ``None`` rather than raising, since a truncated
        recording is a normal thing for a receiver to encounter.
        """
        sps = self.pm.sps
        audio = np.asarray(audio, dtype=float)
        if self.cfg.whiten_qrm:
            audio = self._whiten(audio)
        n_stream = int(meta["n"])
        mf, info = self._gate_and_acquire(audio, meta, n_stream, gate_k)
        if mf is None:
            return [None] * int(n_frames), info
        k = np.arange(n_stream)
        skip = self._slot_extent_skip(mf, info.frame_start, n_stream, int(n_frames))
        results = []
        ppm_adopted: list[float] = []
        for i in range(int(n_frames)):
            if skip[i]:
                results.append(None)
                continue
            base = info.frame_start + i * n_stream * sps
            pos = base + sps * k
            if self.cfg.track_timing:
                a, b = self._track_timing(mf, base, meta)
                tracked = pos + (a + b * k)
                if self._timing_score(mf, tracked, meta) > self._timing_score(mf, pos, meta):
                    pos = tracked
                    # Sample-clock offset from the adopted per-symbol slope, matching
                    # `receive` exactly. This was never written on the burst path, so
                    # `info.clock_ppm` read 0.0 for every burst while the docs claimed
                    # otherwise. A burst carries several frames, and the per-burst figure
                    # is the honest one, so the mean over adopted frames is reported
                    # rather than the last frame's noisier slope.
                    ppm_adopted.append(b / sps * 1e6)
            if pos[-1] >= mf.size - 1:
                results.append(None)
                continue
            y = self._interp(mf, pos)
            results.append(self.turbo.demodulate(
                y, meta, noise_var=self._noise_var_for(y, info, noise_var)))
            # Live-Doppler feed (this frame's channel taps at each pilot cluster, spaced dt_s
            # apart) for the rolling DopplerTracker. Coherent family only — a floor/robust link
            # has no channel_snapshots and is skipped; the tracker drops any NaN rows. dt_s =
            # dt_symbols / baud, baud = audio_fs / samples-per-symbol.
            #
            # Gated on the slot's own decode. `channel_snapshots` fits LS against the KNOWN
            # pilots, so it returns a finite number even for a slot that holds nothing but
            # noise — it fits the noise. Measured: a 6-frame burst truncated after 3 frames
            # fed all 6 slots and reported 0.6038 Hz against the all-present 0.0298 Hz, a
            # 20x over-estimate, on an ordinary selective-repeat outcome. The frame CRC is
            # not visible at this layer (OTALink does not know the frame format), so the
            # LDPC syndrome is the strongest signal available — which is why the
            # sum-product `success` guard (fec/bp_decoder.py) had to land first: until it
            # did, `converged` could be True on an all-NaN posterior.
            last = results[-1]
            if last is None or not getattr(last, "converged", False):
                continue
            snap_fn = getattr(self.turbo, "channel_snapshots", None)
            if snap_fn is not None:
                try:
                    s, dt_sym = snap_fn(y, meta)
                    if s.shape[0] >= 2 and dt_sym > 0:
                        info.channel_snaps.append((s, dt_sym * sps / self.pm.audio_fs))
                except Exception:
                    pass
        if ppm_adopted:
            info.clock_ppm = float(np.mean(ppm_adopted))
        return results, info

    def _noise_var_for(self, y: np.ndarray, info: OTARxInfo,
                       noise_var: float | None) -> float | None:
        """Per-frame noise variance for the equalizer, from the SNR already measured.

        The receive path measures the working SNR off the recording's own keying gap
        (:meth:`_estimate_snr`) and then hands the equalizer no noise variance at all, so
        the turbo links fall back to ``mean|y|² × FALLBACK_NOISE_FRACTION`` — a hardwired
        10 dB symbol-rate SNR, which is not an estimator. Measured against the derived
        value on rung 0 / ``ccir_good`` it is −6.9 dB out at SNR@4k 0 dB and **+14.2 dB out
        at 24 dB**. The r1/2 LDPC absorbs an LLR scale error of that size (2.10(a)/(b)
        measured FER-identical at rungs 0/v4-1/v4-2 × 8/12/16/20 dB); the purpose-built
        high-rate QC-LDPC rungs will not, which is why the correction lands now rather
        than with the code that needs it.

        Conversion. ``snr4k_db`` counts the noise in the 4 kHz reference band while the
        equalizer sees it in the symbol band, so the symbol-rate SNR is
        ``snr4k_db + 10log10(ref_bw/baud)`` (+2.22 dB at 2400 baud), and with
        ``mean|y|² = S + N`` the noise power is ``mean|y|²/(1 + snr_sym)``. It is computed
        per frame because a burst fades across a key-down while ``snr4k_db`` is measured
        once, on the leading gap.

        This is deliberately *not* wired at ``arq.phy.RungLink.receive_burst``: this scope
        is the only one holding both ``info.snr4k_db`` and the decimated ``y``, so keeping
        the derivation here leaves ``arq/phy.py``'s ``recv(...)`` line out of the diff.

        Falls back — returns ``noise_var`` unchanged, i.e. ``None`` — when the caller
        supplied one, when the recording had no usable gap (``snr4k_db`` is NaN) or when
        the burst power did not exceed the noise floor (``-inf``): ``np.isfinite`` covers
        both, and the callee's fallback then runs exactly as before. It also inherits
        ``_estimate_snr``'s bias, which is why it lands only with the in-band N0
        measurement (P2 2.11): on a real SSB receive filter the flat-to-Nyquist form read
        +9.5 dB high, and this would have propagated that straight into the LLR scale.
        """
        if noise_var is not None or not np.isfinite(info.snr4k_db):
            return noise_var
        baud = float(self.pm.audio_fs) / float(self.pm.sps)
        snr_sym_db = float(info.snr4k_db) + 10.0 * np.log10(PACTOR4_REF_BW / baud)
        nv = float(np.mean(np.abs(y) ** 2)) / (1.0 + 10.0 ** (snr_sym_db / 10.0))
        return nv if np.isfinite(nv) and nv > 0.0 else None

    def _slot_extent_skip(self, mf: np.ndarray, frame_start: int, n_stream: int,
                          n_frames: int) -> np.ndarray:
        """Which slots are decisively empty air after the burst ended?

        The listen window is sized for the *longest possible* burst, so most windows carry
        1–2 frames followed by slots of plain noise — and each noise slot costs a full
        turbo decode (~70 ms; the field's 8.4 s turn cadence was mostly this,
        docs/reference/prd_acquisition_gate.md). Per-slot energy bounds the burst extent —
        with a guard that makes it fail safe at depth: energies are compared against the
        window's own floor, and slots are skipped only when the window is clearly bimodal
        (some slots ≫ floor, this slot ≈ floor). A deep-SNR burst has per-slot energy at
        the floor *everywhere*, the bimodality test fails, and every slot decodes exactly
        as today — this bound never makes the deep-SNR presence decision, which belongs to
        the (IDLE-only) CFAR gate.
        """
        sps = self.pm.sps
        e = np.zeros(n_frames)
        for i in range(n_frames):
            a = frame_start + i * n_stream * sps
            b = a + n_stream * sps
            if a >= mf.size:
                e[i] = 0.0
                continue
            e[i] = float(np.mean(np.abs(mf[a:min(b, mf.size)]) ** 2))
        floor = float(np.median(e[e > 0])) if np.any(e > 0) else 0.0
        skip = np.zeros(n_frames, dtype=bool)
        if floor <= 0.0 or float(e.max()) < 3.0 * floor:
            return skip                      # not bimodal: decode everything (deep SNR / all-burst)
        # Tail-only: the burst is contiguous from slot 0, so only slots AFTER the last
        # energetic one are empty air. Skipping interior below-bar slots would drop a
        # mid-burst fade's decode attempt AND its Chase LLR — the exact look combining
        # needs (review: finders A4/B3/C4). A full-burst window with one up-faded slot
        # keeps every interior frame under this rule.
        hot = np.flatnonzero(e >= 1.5 * floor)
        last_hot = int(hot[-1]) if hot.size else 0
        skip[last_hot + 1:] = True
        return skip

    # ------------------------------------------------------------------ #
    def _detect(self, audio: np.ndarray):
        """The cheap first half of acquisition: enough to decide *presence*.

        Downconvert + one matched filter + Schmidl-Cox — everything the full
        :meth:`acquire` computes before the CFO de-rotation. Returns
        ``(bb, acq)``: the complex baseband (reused by :meth:`_complete_acquire`,
        so a passing window duplicates no work) and the
        :class:`~modem.acquisition.AcquisitionResult` whose ``metric`` /
        ``metric_median`` pair is the CFAR detection statistic
        (docs/reference/prd_acquisition_gate.md §4.1).

        """
        pm = self.pm
        audio = np.asarray(audio, dtype=float)

        # Downconvert to complex baseband (×2 undoes the real-signal halving).
        t = np.arange(audio.size)
        bb = audio * (2.0 * np.exp(-2j * np.pi * pm.carrier_hz * t / pm.audio_fs))
        return bb, self._detect_bb(bb)

    def _whiten(self, audio: np.ndarray) -> np.ndarray:
        """Frequency-domain prewhitening: flatten the received PSD so a narrowband
        interferer's spectral spike is soft-nulled before acquisition and decode.

        A carrier concentrates its power in a few bins far above the signal+noise floor;
        dividing the spectrum by a *smoothed* magnitude attenuates that spike while leaving
        the spread signal essentially intact. Unlike exact tone subtraction (`_subtract_tones`)
        this handles a real, spectrally-spread, drifting carrier — measured to move the
        real-carrier acquisition cliff from −3 dB to ≤ −15 dB SIR (qrm_bench_ftx1f.md). The
        divide is by a real, even magnitude, so it is ~zero-phase and does not shift timing;
        on a tone-free window the smoothed PSD is ~flat, so it is ~identity (no regression,
        measured 8/8 clean at +20…−6 dB and no deep-SNR acquisition loss). The smoothing width
        is set in Hz (``whiten_smooth_hz``): wide vs the carrier line, narrow vs the signal
        band, so it soft-notches ~one smoothing width around the carrier (a few % of the band,
        which the FEC absorbs)."""
        x = np.asarray(audio, dtype=float)
        n = x.size
        if n < 8:
            return x
        ya = hilbert(x)  # analytic signal: shape the spectrum where the energy actually is
        X = np.fft.fft(ya)
        P = np.abs(X) ** 2
        w = max(9, int(round(self.cfg.whiten_smooth_hz * n / self.pm.audio_fs)) | 1)
        k = np.ones(w) / w
        # circular smoothing of the PSD (the noise+interference floor estimate)
        Ps = np.convolve(np.concatenate([P[-w:], P, P[:w]]), k, "same")[w:-w]
        Xw = X / np.sqrt(Ps + 1e-9 * float(P.max()))
        return np.real(np.fft.ifft(Xw))

    def _detect_bb(self, bb: np.ndarray):
        """Schmidl-Cox on an already-downconverted baseband (the re-detect path)."""
        pm, cfg = self.pm, self.cfg
        # Coarse timing + CFO from the repeated preamble (at the audio rate: the
        # sub-sequence spans ls*sps samples). CFO-immune, so run before de-rotate.
        mf0 = np.convolve(bb, pm.rrc)
        return estimate_cfo_timing(mf0, cfg.ls * pm.sps, cfg.m, pm.audio_fs)

    def would_gate(self, audio: np.ndarray, gate_k: float) -> bool:
        """The full gate decision — detect, tone-subtraction escalation, re-detect —
        without any demodulation. The audit path judges the gate with THIS, not with the
        raw first-pass ratio: under a steady carrier the raw ratio is ≈1 on every window
        while the deployed ladder rescues it, and a raw-ratio audit would report the gate
        as wrongly dropping decodable bursts until an operator disabled it
        (review: finder A6)."""
        bb, acq = self._detect(audio)
        if not self._gate_fires(acq, gate_k):
            return False
        bb_clean, n_tones = _subtract_tones(bb)
        if n_tones:
            acq = self._detect_bb(bb_clean)
        return self._gate_fires(acq, gate_k)

    def _gate_fires(self, acq, gate_k: float | None) -> bool:
        """CFAR presence test: peak below ``gate_k`` × trace median → nothing there."""
        if gate_k is None:
            return False
        return acq.cfar_ratio < float(gate_k)

    def _cfo_capture_hz(self) -> float:
        """Half-width of the Schmidl-Cox unambiguous CFO range, in Hz.

        The estimator reads the CFO from the phase of one autocorrelation lag of
        ``ls*sps`` samples (``modem.acquisition.estimate_cfo_timing``), so it is
        one-to-one only while that phase stays inside ±π: ``audio_fs/(2*ls*sps)``.
        """
        return float(self.pm.audio_fs) / (2.0 * self.cfg.ls * self.pm.sps)

    def _resolve_cfo_wrap(self, bb: np.ndarray, acq) -> tuple[float, bool]:
        """Pick the CFO wrap hypothesis the known preamble actually supports.

        Schmidl-Cox is ambiguous by whole multiples of ``fs/(ls*sps)`` (150 Hz at the
        deployed geometry, twice :meth:`_cfo_capture_hz`), and the dial offsets this
        project models reach ±150 Hz — so a real two-radio path can and does land on the
        wrong branch, silently: measured at a true +120 Hz the receiver reports −32.9 Hz
        with ``metric`` 0.982 and ``cfar_ratio`` 249, indistinguishable from a good
        acquisition.

        The discriminant costs nothing new to transmit. The turbo frame already opens with
        a *non-repeating* PN preamble and the receiver already correlates against it for
        fine timing; that correlation peak is the likelihood of the de-rotated baseband
        under each hypothesis ``cfo + k·fs/(ls·sps)``. This is the standard known-sequence
        coarse-frequency resolution of STANAG 4285 / MIL-STD-188-110, reusing a sequence
        the waveform already sends.

        Windowed on purpose: only ``(preamble_symbols + turbo preamble + 16)·sps`` samples
        around the coarse timing are de-rotated and re-filtered per candidate, which is
        what keeps the scan at 0.32–0.40x of one single-frame ``receive_burst`` instead of
        0.74–0.80x. The window is a *ranking* device only — the winning ``k`` is then run
        through the ordinary full-capture path below, so a ``k = 0`` win reproduces
        today's output bit-for-bit rather than approximately.

        Measured (rung 3, ±150 Hz dial, SNR@4k 20 dB): correct on 6/6 offsets, best/2nd
        margin 4.9x, falling to 2.81x at SNR@4k −3 dB — below rung 3's own waterfall, so
        the scan outlives the decode it protects. A wrong ``k`` produces a frame that
        fails to decode, which is exactly what happens today.

        Returns ``(cfo_hz, resolved)`` where ``resolved`` is True only when the scan chose
        ``k = 0`` (see :class:`OTARxInfo`).
        """
        pm, cfg = self.pm, self.turbo.cfg
        sps = pm.sps
        n = int(self.cfg.cfo_wrap_candidates)
        step = 2.0 * self._cfo_capture_hz()
        # The window must hold the whole fine-timing search: it starts 8 symbols before the
        # coarse timing and the search runs to `centre + 8*sps` with a `preamble_len`-symbol
        # correlation tail, so the span is that plus the acquisition preamble.
        lo0 = max(0, acq.timing - 8 * sps)
        span = (self.preamble_symbols + cfg.preamble_len + 16) * sps
        seg = bb[lo0:lo0 + span]
        if seg.size < span // 2:      # a capture too short to rank on; keep the coarse value
            return float(acq.cfo_hz), False
        t = np.arange(seg.size)
        best_k, best_c = 0, -1.0
        for k in range(-n, n + 1):
            cand = acq.cfo_hz + k * step
            mf_k = np.convolve(seg * np.exp(-1j * 2 * np.pi * cand * t / pm.audio_fs), pm.rrc)
            _s, c = self._fine_timing(mf_k, acq.timing - lo0)
            if c > best_c:
                best_c, best_k = c, k
        return float(acq.cfo_hz + best_k * step), best_k == 0

    def _complete_acquire(self, bb: np.ndarray, acq) -> tuple[np.ndarray, OTARxInfo]:
        """The expensive second half: de-rotate, re-filter, fine timing."""
        pm = self.pm
        cfo_hz, wrap_resolved = float(acq.cfo_hz), False
        if int(self.cfg.cfo_wrap_candidates) > 0:
            cfo_hz, wrap_resolved = self._resolve_cfo_wrap(bb, acq)
        # Remove the CFO, then re-matched-filter the de-rotated baseband (a
        # rotating signal smears through a matched filter; de-rotate first).
        bb_c = bb * np.exp(-1j * 2 * np.pi * cfo_hz * np.arange(bb.size) / pm.audio_fs)
        mf = np.convolve(bb_c, pm.rrc)

        # Fine timing: correlate the unique turbo PN preamble against symbol-rate
        # decimations near the coarse estimate. Unique -> no periodic ambiguity.
        frame_start, _corr = self._fine_timing(mf, acq.timing)
        info = OTARxInfo(
            cfo_hz=cfo_hz,
            coarse_timing=acq.timing,
            frame_start=frame_start,
            metric=acq.metric,
            metric_median=acq.metric_median,
            cfo_capture_hz=self._cfo_capture_hz(),
            cfo_wrap_resolved=wrap_resolved,
        )
        return mf, info

    def acquire(self, audio: np.ndarray) -> tuple[np.ndarray, OTARxInfo]:
        """Downconvert, synchronize, and return matched-filtered baseband.

        Returns ``(mf, info)`` where ``mf`` is the CFO-corrected matched-filter
        output (audio-rate complex baseband) and ``info.frame_start`` is the
        matched-filter sample index of turbo-stream symbol 0. Split out from
        :meth:`receive` so the sync result can be inspected on its own.
        """
        bb, acq = self._detect(audio)
        return self._complete_acquire(bb, acq)

    def _fine_timing(self, mf: np.ndarray, coarse: int) -> tuple[int, float]:
        """Sample-exact turbo-frame start via the unique PN preamble.

        The turbo stream opens with ``preamble_len`` non-repeating PN symbols
        (TurboLink's own preamble). Its symbol-0 matched-filter peak lies about
        ``preamble_symbols*sps`` after the acquisition preamble; search a window
        there for the decimation phase that best correlates with the known PN.

        Returns ``(best_s, best_c)``. The peak correlation is returned as well as the
        index because it is the natural likelihood of the de-rotated baseband under the
        known preamble — which is what :meth:`_resolve_cfo_wrap` compares across CFO
        wrap hypotheses. Nothing extra is computed for it; it was already the loop's
        running maximum and was previously discarded.
        """
        pm, cfg = self.pm, self.turbo.cfg
        sps = pm.sps
        tpre = self.turbo._pn(cfg.preamble_len, 0).astype(complex)
        centre = coarse + self.preamble_symbols * sps
        lo = max(0, coarse - 4 * sps)  # generous: coarse plateau can lag the peak
        hi = centre + 8 * sps
        best_s, best_c = lo, -1.0
        for s in range(lo, hi):
            idx = s + sps * np.arange(cfg.preamble_len)
            if idx[-1] >= mf.size:
                break
            c = abs(np.vdot(tpre, mf[idx]))
            if c > best_c:
                best_c, best_s = c, s
        return best_s, best_c

    @staticmethod
    def _interp(mf: np.ndarray, pos: np.ndarray) -> np.ndarray:
        """Linear interpolation of the complex matched-filter output at ``pos``.

        Fractional-sample decimation for the drifted symbol instants; linear
        interpolation of the already-matched-filtered (band-limited) signal is
        more than adequate at 20 samples/symbol.
        """
        pos = np.clip(np.asarray(pos, dtype=float), 0.0, mf.size - 2)
        i0 = np.floor(pos).astype(int)
        frac = pos - i0
        return mf[i0] * (1.0 - frac) + mf[i0 + 1] * frac

    def _timing_score(self, mf: np.ndarray, pos: np.ndarray, meta: dict) -> float:
        """Known-symbol correlation at ``pos`` — a timing quality score to gate the
        drift tracker (trust a tracked ramp only if it lands the pilots better than the
        fixed grid). Summed as per-run coherent magnitudes: the channel phase is stable
        *within* a pilot run but rotates across the frame, so a whole-frame coherent sum
        would cancel — summing |Σ| per run is phase-robust and rewards correct timing
        (each run sums to |h|·len at its true instants, to noise when mistimed)."""
        known = np.asarray(meta["known"], dtype=bool)
        kval = np.real(np.asarray(meta["kval"]))
        jk = np.where(known)[0]
        if jk.size == 0:
            return 0.0
        total = 0.0
        for run in np.split(jk, np.where(np.diff(jk) != 1)[0] + 1):
            p = np.clip(pos[run], 0.0, mf.size - 2)
            total += abs(np.sum(kval[run] * self._interp(mf, p)))
        return float(total)

    def _track_timing(self, mf: np.ndarray, s0: int, meta: dict) -> tuple[float, float]:
        """Linear (offset, slope) of the symbol-timing ramp from known runs.

        Walks the frame's known-symbol runs (preamble + pilots) left to right;
        for each run it searches the timing offset over ±half a symbol *around
        the running estimate*, so the per-run drift stays unambiguous (the clock
        ratio is small — the drift between adjacent pilot clusters is well under
        a symbol). A sub-sample parabolic refine sharpens each run, then a
        least-squares line gives ``(a, b)``: sampling instant = s0 + k·sps +
        (a + b·k). ``b`` is the drift slope in samples/symbol (b/sps = clock ppm).
        """
        sps = self.pm.sps
        known = np.asarray(meta["known"], dtype=bool)
        # Real part of the (possibly complex, for QAM) known symbols — the preamble/
        # pilots are BPSK ±1 PN in every constellation, so their timing reference is
        # real; ``np.real`` keeps this complex-safe (a plain float cast warns on QAM).
        kval = np.real(np.asarray(meta["kval"]))
        jk = np.where(known)[0]
        if jk.size == 0:
            return 0.0, 0.0
        runs = np.split(jk, np.where(np.diff(jk) != 1)[0] + 1)
        half = sps / 2.0
        grid = np.linspace(-half, half, sps + 1)
        step = grid[1] - grid[0]

        off = 0.0
        jc: list[float] = []
        offs: list[float] = []
        for run in runs:
            v = kval[run]
            nominal = s0 + run * sps
            cand = off + grid
            metric = np.array(
                [abs(np.sum(v * np.real(self._interp(mf, nominal + d)))) for d in cand]
            )
            ki = int(np.argmax(metric))
            best = cand[ki]
            if 0 < ki < cand.size - 1:  # parabolic sub-sample refine
                y0, y1, y2 = metric[ki - 1], metric[ki], metric[ki + 1]
                denom = y0 - 2 * y1 + y2
                if denom != 0.0:
                    best = cand[ki] + 0.5 * (y0 - y2) / denom * step
            off = best
            jc.append(float(run.mean()))
            offs.append(float(best))

        if len(jc) < 2:
            return (offs[0] if offs else 0.0), 0.0
        jc_a, offs_a = np.array(jc), np.array(offs)
        A = np.vstack([np.ones(jc_a.size), jc_a]).T
        a, b = np.linalg.lstsq(A, offs_a, rcond=None)[0]
        if jc_a.size >= 3:
            # Adopt the slope only when it stands out from the run-to-run scatter. On a
            # dispersive receive channel each short pilot run's timing peak wanders by
            # several samples for data-dependent reasons (measured: 3.9-sample std over
            # the 7 runs of a rung-0 frame through the FTX-1F, 1.0 through the TX-500),
            # and a line through that scatter has a slope of hundreds of ppm with a
            # t-statistic of ~1. `_timing_score` cannot reject it: the ramp was fitted
            # to the same pilots it is scored on, so it wins by +0.0..+1.8% about half
            # the time and the adopted ramp then breaks an otherwise-clean decode
            # (measured: 13 of 14 adopted frames failed on the FTX twin at true 0 ppm,
            # 0 of 34 non-adopted; 3 real captures recovered, none lost). Genuine drift
            # passes easily -- t = 6.6..9.2 at 30 ppm on rung 3, 4.5..18 at 200 ppm on
            # rung 0 -- and below that the per-frame offset `a` carries the burst.
            resid = offs_a - (a + b * jc_a)
            sigma = float(np.sqrt(np.sum(resid ** 2) / (jc_a.size - 2)))
            se_b = sigma / float(np.sqrt(np.sum((jc_a - jc_a.mean()) ** 2)))
            if abs(b) < self.cfg.track_slope_t_min * se_b:
                b, a = 0.0, float(offs_a.mean())
        return float(a), float(b)

    def _refine_cfo(
        self, audio: np.ndarray, mf: np.ndarray, meta: dict, info: OTARxInfo
    ) -> tuple[np.ndarray, float]:
        """Fine residual-CFO estimate from the known symbols; refined (mf, cfo).

        With the frame start already located, decimate the known (preamble +
        pilot) symbols from the coarse-CFO-corrected matched filter, strip their
        known values, and grid-search the small residual CFO ``d`` that maximizes
        the coherent sum ``|sum_k y_k * conj(kval_k) * exp(-j2*pi*d*k/Rs)|``. The
        known symbols are spread across the whole frame, so this baseline resolves
        ``d`` to well under 0.1 Hz — the precision a spread coherent frame needs
        (see :class:`OTALinkConfig`). A sub-Hz CFO shift does not move the
        matched-filter timing, so ``info.frame_start`` stays valid; only the slow
        phase rotation is corrected, by re-derotating the baseband and
        re-matched-filtering.
        """
        known = np.asarray(meta["known"], dtype=bool)
        jk = np.where(known)[0]
        if jk.size < 2:
            return mf, info.cfo_hz
        kval = np.asarray(meta["kval"], dtype=complex)
        sps = self.pm.sps
        pos = info.frame_start + sps * jk
        keep = pos < mf.size - 1
        pos, jk = pos[keep], jk[keep]
        if jk.size < 2:
            return mf, info.cfo_hz
        p = self._interp(mf, pos) * np.conj(kval[jk])
        kk = jk.astype(float)

        def _search(center: float, rng: float, points: int) -> float:
            """Grid-search the residual CFO maximizing the coherent pilot sum,
            around ``center`` over ``+/-rng`` Hz. The known symbols span the whole
            frame, so this is a long-baseline periodogram of the pilot phases."""
            grid = center + np.linspace(-rng, rng, points)
            phase = np.exp(-2j * np.pi * np.outer(grid, kk) / self.pm.symbol_rate)
            return float(grid[int(np.argmax(np.abs(phase @ p)))])

        # Wide coarse pre-stage brings a several-Hz RF residual within the fine
        # span; returns 0.0 exactly when the true residual is 0, leaving the fine
        # stage identical to the historical single-stage search.
        center = 0.0
        if self.cfg.fine_cfo_coarse_range_hz > 0.0:
            center = _search(
                0.0, self.cfg.fine_cfo_coarse_range_hz, self.cfg.fine_cfo_coarse_points
            )
        dcfo = _search(center, self.cfg.fine_cfo_range_hz, self.cfg.fine_cfo_points)
        if dcfo == 0.0:
            return mf, info.cfo_hz
        t = np.arange(audio.size)
        bb = audio * (2.0 * np.exp(-2j * np.pi * self.pm.carrier_hz * t / self.pm.audio_fs))
        bb_c = bb * np.exp(-1j * 2 * np.pi * (info.cfo_hz + dcfo) * t / self.pm.audio_fs)
        return np.convolve(bb_c, self.pm.rrc), info.cfo_hz + dcfo

    def _estimate_snr(self, audio: np.ndarray, coarse: int, n_stream: int) -> float:
        """SNR @ 4 kHz from a leading silence gap, if the recording has one.

        Uses the samples before the burst (located from the coarse frame timing,
        so it is robust to an unknown recording offset) as the noise gap and an
        interior slice of the burst as signal. Returns NaN if there isn't enough
        leading silence to measure a noise floor.
        """
        pm = self.pm
        sps, fd = pm.sps, pm._filter_delay
        onset = max(0, coarse - 2 * fd)  # raw-audio burst onset (mf adds fd delay)
        if onset < 8 * sps:  # too little leading silence to trust a noise estimate
            return float("nan")
        noise_slice = slice(2 * sps, onset - 2 * sps)
        sig_lo = onset + 4 * sps
        sig_hi = min(audio.size, onset + (self.preamble_symbols + n_stream) * sps)
        if sig_hi - sig_lo < 8 * sps:
            return float("nan")
        return estimate_snr4k_db(
            audio, noise_slice, slice(sig_lo, sig_hi), pm.audio_fs,
            # N0 measured in the WAVEFORM's own -3 dB band rather than assumed flat to Nyquist
            # (P2 2.11). For an RRC |H(1/2T)| = 1/sqrt(2) at every roll-off, so the -3 dB
            # bandwidth IS the symbol rate (modem/spectrum.py) -> 300-2700 Hz here. Identical
            # to the flat form on white noise (<=0.1 dB), +9.5 dB better through a real SSB
            # receive filter at fs 48000, which is what `snr_q` reports on air.
            noise_band_hz=(pm.carrier_hz - pm.symbol_rate / 2.0,
                           pm.carrier_hz + pm.symbol_rate / 2.0),
        )

    # ------------------------------------------------------------------ #
    def receive(
        self,
        audio: np.ndarray,
        meta: dict,
        noise_var: float | None = None,
        true_message: np.ndarray | None = None,
    ) -> tuple[TurboLinkResult, OTARxInfo]:
        """Real passband audio -> decoded message (+ sync diagnostics).

        Wires acquisition to the turbo receiver: synchronize, decimate the turbo
        stream at the recovered frame start, and hand symbol-rate samples to
        :meth:`TurboLink.demodulate`.
        """
        pm = self.pm
        sps = pm.sps
        audio = np.asarray(audio, dtype=float)
        n_stream = int(meta["n"])
        mf, info = self.acquire(audio)
        if self.cfg.fine_cfo:
            mf, info.cfo_hz = self._refine_cfo(audio, mf, meta, info)
        info.snr4k_db = self._estimate_snr(audio, info.coarse_timing, n_stream)
        k = np.arange(n_stream)
        pos = info.frame_start + sps * k
        if self.cfg.track_timing:
            a, b = self._track_timing(mf, info.frame_start, meta)
            pos_tracked = pos + (a + b * k)
            # Self-validating gate: apply the drift ramp only if it actually improves
            # the known-symbol correlation. Over a short frame / small clock offset the
            # drift is sub-sample and the LS ramp merely fits pilot noise, which HURTS
            # (measured: coherent floor +2 dB and a high-SNR error floor on real RF).
            # Scoring tracked-vs-fixed pilot correlation gates the tracker out when there
            # is nothing real to track, and keeps it on genuine multi-ppm drift.
            # docs/bench_results/coherent_depth_ota.md.
            if self._timing_score(mf, pos_tracked, meta) > self._timing_score(mf, pos, meta):
                pos = pos_tracked
                info.clock_ppm = b / sps * 1e6
        if pos[-1] >= mf.size - 1:
            raise ValueError("recovered frame runs past the end of the audio")
        y = self._interp(mf, pos)
        res = self.turbo.demodulate(
            y, meta, noise_var=noise_var, true_message=true_message
        )
        return res, info

    def _half_symbol(self) -> int:
        """Half-symbol offset in matched-filter samples; raises unless ``sps`` is even."""
        sps = self.pm.sps
        if sps % 2:
            raise ValueError(f"fractionally-spaced receive needs an even sps, got {sps}")
        return sps // 2

    def _demodulate_fs(self, y0, y1, meta, noise_var=None, true_message=None):
        """Dispatch a T/2 demodulation to whichever turbo link this OTALink wraps.

        Both links carry the same fractionally-spaced receiver, reached differently: the BPSK
        :class:`~modem.turbo_link.TurboLink` owns
        :meth:`~modem.turbo_link.TurboLink.demodulate_fs` as a method, while the QAM link's
        lives in :mod:`modem.turbo_qam_fs` as a free function over ``QAMTurboLink``. Preferring
        the method means the deployed BPSK waveform gets T/2 without moving the station to the
        QAM PHY — the whole point, since T/2 is a receiver-only change and a PHY swap is not.
        """
        own = getattr(self.turbo, "demodulate_fs", None)
        if own is not None:
            return own(y0, y1, meta, noise_var=noise_var, true_message=true_message)
        from modem.turbo_qam_fs import demodulate_fs
        return demodulate_fs(self.turbo, y0, y1, meta, noise_var=noise_var,
                             true_message=true_message)

    def receive_fs(
        self,
        audio: np.ndarray,
        meta: dict,
        noise_var: float | None = None,
        true_message: np.ndarray | None = None,
    ):
        """Fractionally-spaced (T/2) receive — same sync/acquisition, T/2 demodulation.

        The symbol-spaced :meth:`receive` decimates the matched-filter output to one sample per
        symbol at the recovered timing, so a *residual* sampling-phase error — unavoidable on
        an independently-clocked, Doppler-shifted link even after tracking — aliases the
        roll-off band and can dig a spectral null the equalizer must invert. This samples the
        *same* matched-filter output at two phases per symbol (the recovered centre and a
        half-symbol earlier, both causal in x[n]) and equalizes them jointly, which is
        insensitive to that residual. Works on either turbo link (see :meth:`_demodulate_fs`);
        requires ``pm.sps`` even. **Receiver-only** — the transmitter is untouched, so a T/2
        station and a symbol-spaced one emit the same stream and interoperate.
        """
        pm = self.pm
        sps = pm.sps
        half = self._half_symbol()
        audio = np.asarray(audio, dtype=float)
        n_stream = int(meta["n"])
        mf, info = self.acquire(audio)
        if self.cfg.fine_cfo:
            mf, info.cfo_hz = self._refine_cfo(audio, mf, meta, info)
        info.snr4k_db = self._estimate_snr(audio, info.coarse_timing, n_stream)
        k = np.arange(n_stream)
        pos = info.frame_start + sps * k
        if self.cfg.track_timing:
            a, b = self._track_timing(mf, info.frame_start, meta)
            pos_tracked = pos + (a + b * k)
            if self._timing_score(mf, pos_tracked, meta) > self._timing_score(mf, pos, meta):
                pos = pos_tracked
                info.clock_ppm = b / sps * 1e6
        if pos[-1] >= mf.size - 1:
            raise ValueError("recovered frame runs past the end of the audio")
        y0 = self._interp(mf, pos)
        y1 = self._interp(mf, pos - half)     # half-symbol-early phase, causal in x[n]
        res = self._demodulate_fs(y0, y1, meta, noise_var=noise_var,
                                  true_message=true_message)
        return res, info

    def receive_burst_fs(self, audio: np.ndarray, meta: dict, n_frames: int,
                         noise_var: float | None = None, gate_k: float | None = None):
        """T/2 counterpart of :meth:`receive_burst` — one acquisition, ``n_frames`` decoded.

        The burst receiver is what the live station runs (one key-down carries a whole burst),
        so T/2 only reaches the field through this path. Per-frame timing is re-tracked against
        that frame's own known symbols exactly as in :meth:`receive_burst`, and both polyphase
        phases are taken at the resulting positions. A frame running past the end of the
        recording comes back as ``None`` rather than raising. ``gate_k`` arms the same CFAR
        acquisition gate as :meth:`receive_burst` (shared preamble, shared detect pass).

        Gate, escalation and CFO/SNR are the *same* code the symbol-spaced path runs
        (:meth:`_gate_and_acquire`), and the empty-tail-slot extent bound
        (:meth:`_slot_extent_skip`) is applied here too — before this parity fix the T/2 path
        omitted it, so it turbo-decoded every noise slot at T/2's ~1.44x cost and handed those
        noise ``channel_llr`` to Chase (2026-08-29 review §10; brief 1.9).
        """
        sps = self.pm.sps
        half = self._half_symbol()
        audio = np.asarray(audio, dtype=float)
        if self.cfg.whiten_qrm:
            audio = self._whiten(audio)
        n_stream = int(meta["n"])
        mf, info = self._gate_and_acquire(audio, meta, n_stream, gate_k)
        if mf is None:
            return [None] * int(n_frames), info
        k = np.arange(n_stream)
        skip = self._slot_extent_skip(mf, info.frame_start, n_stream, int(n_frames))
        results = []
        ppm_adopted: list[float] = []
        for i in range(int(n_frames)):
            if skip[i]:
                results.append(None)
                continue
            base = info.frame_start + i * n_stream * sps
            pos = base + sps * k
            if self.cfg.track_timing:
                a, b = self._track_timing(mf, base, meta)
                tracked = pos + (a + b * k)
                if self._timing_score(mf, tracked, meta) > self._timing_score(mf, pos, meta):
                    pos = tracked
                    ppm_adopted.append(b / sps * 1e6)   # see receive_burst
            if pos[-1] >= mf.size - 1 or (pos[0] - half) < 0:
                results.append(None)
                continue
            y0 = self._interp(mf, pos)
            y1 = self._interp(mf, pos - half)
            results.append(self._demodulate_fs(
                y0, y1, meta, noise_var=self._noise_var_for(y0, info, noise_var)))
        if ppm_adopted:
            info.clock_ppm = float(np.mean(ppm_adopted))
        # Known parity gap, flagged not fixed here: unlike `receive_burst`, this path feeds
        # no `info.channel_snaps`, so a `--t2` session starves the live DopplerTracker
        # entirely. Adding the feed is a behaviour addition on the T/2 receiver, not the
        # snapshot-gating defect this change is about, so it belongs with its own gate.
        return results, info
