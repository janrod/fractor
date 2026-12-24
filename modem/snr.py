"""SNR estimation from received audio — the noise-floor-in-a-gap measurement.

The last pure-DSP block the two-radio bridge needs before radio control
(docs/archive/acquisition_progress.md §Next.1): read the working SNR off a real
recording so the link can report the channel it is actually running on (and,
later, drive an adaptive-rate decision).

Method (the classic gap method). The transmitted burst is preceded by a short
silence, so a slice of the recording is **noise only**; another slice sits inside
the **signal-plus-noise** burst. With ``σ²`` = mean-square of the noise gap,
``P`` = mean-square of the burst and ``N0`` = the noise **power spectral density**
where the signal lives,

    S = P − σ²                       (signal power)
    N_4k = N0 · ref_bw               (noise folded into the 4 kHz reference band)
    SNR@4k(dB) = 10·log10(S / N_4k)

``N0 · ref_bw`` is the convention (design.md §7 Phase 0.3): the figure counts only
the noise inside the 4 kHz reference band, which is the same calibration the AWGN
bench and the passband chain impose, run *backwards* to recover SNR from a
measurement.

**Flat-to-Nyquist is a special case, not the convention.** When the recording's
noise is white to Nyquist, ``N0 = σ²/(fs/2)`` exactly, and that closed form is what
this estimator used unconditionally — correct on the simulation bench, where the
AWGN is generated white, and wrong on every real capture in this repo:

* through a modelled SSB receive filter (300–2700 Hz, Butterworth-6) at fs 48000
  on the flown PHY, the flat form reads **+9.5 dB high** at rungs 0 and 3 across
  −2…+10 dB@4k — the noise is not spread over 24 kHz, it is confined to ~2.4 kHz,
  so ``σ²/(fs/2)`` under-states ``N0`` by ``10·log10((fs/2)/B)``;
* on this repo's own Digirig card-gap recordings (fs 8000) it reads **−2.7 dB
  low** — a plain sound card's floor is coloured, not white, and the sign of the
  error is therefore not predictable from the equipment.

Pass ``noise_band_hz`` — the signal's own band — and ``N0`` is *measured* there
rather than assumed. The measurement is used as evidence, not as a replacement: the
flat form is returned unless the band disagrees with it by more than the in-band
estimate's own sampling spread can explain (``_SIGNIFICANCE_SIGMAS``). That keeps
the white-noise answer **bit-identical** — the no-regression pin for every simulated
number in ``docs/RESULTS.md`` — while an SSB filter, which puts the two ~60σ apart at
the deployed 0.30 s gap, is corrected in full. Omit the band and the flat form is used
exactly as before: the documented fallback for a caller with no band, and for gaps too
short to support a PSD estimate at all.

**Which samples are the gap.** Only the transmitter's lead silence is guaranteed to be noise. The
gap starts there and grows backwards only while it stays statistically consistent with it
(:func:`grown_noise_gap`), so a previous burst's tail in a streaming span is left out when it is
detectable. At deep SNR a short weak tail is not (see "Detection limit" below).

**In-burst N0 (floor rungs v4-9-v4-15, crawl rungs 4-6).** These families need no gap for a decoded frame.
:func:`fsk_inburst_snr4k` re-encodes the decoded frame to its tones and projects every payload symbol
onto the span of all M tones. The occupied tone's pair of dimensions holds signal and noise; the other
2M-2 dimensions hold noise only, measured at the tones. It averages over the whole frame, so no tail
before the burst can reach it. The baseline copied is the weak-signal MFSK receivers' off-signal-bin
noise estimate (the WSJT family). The link layer reports it only for a frame whose CRC holds
(:meth:`arq.link.AdaptiveLink._window_snr`), since other bits name the wrong tones. Every other window,
and every coherent rung, keeps the gap method below and its NaN rule. The FSK demodulators keep the gap
variance (`_measure_noise`): the crawl decode is invariant to it, and an oracle variance changed no
floor delivery at the operating points (``docs/bench_results/ws2_on_air_2026-09-14.md``).

**Too short a gap reports nothing.** A caller must not report an SNR measured on fewer noise samples
than :func:`min_report_gap_samples` (126 ms on the coherent rungs; the guarded lead on the robust
ones): it returns NaN, the ON_BURST SNR CONTRACT keeps the last real report on the wire, and the
demodulator keeps its own noise estimate. On air a window that opened 7 ms before the burst read
+8 dB high (megatest 2026-09-15 block E, ``docs/bench_results/ws2_on_air_2026-09-14.md``).

Accurate to a few tenths of a dB where it matters (SNR ≳ 4 dB); near 0 dB the
``P − σ²`` subtraction gets noisy, as any power-difference estimator does. What no
software correction can recover is a receiver whose **AGC** moved between the gap
and the burst: the two are then measured at different gains and the gap method
fails outright, which is why the Stage-2 runbook's calibration pre-step
(``docs/reference/field_campaign_v03.md`` §"Calibration first") requires AGC, noise
blanker, notch and DSP-NR off at both stations.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import welch

__all__ = ["estimate_snr4k_db", "fsk_inburst_snr4k", "grown_noise_gap", "InBurstSnr",
           "lead_noise_gap", "min_report_gap_samples",
           "NOISE_GAP_CONSISTENCY_K", "NOISE_GAP_EDGE_MARGIN_S", "PACTOR4_REF_BW", "SNR_MIN_GAP_S",
           "SNR_REPORT_SIGMAS", "SNR_REPORT_TOL_COHERENT_DB", "SNR_REPORT_TOL_ROBUST_DB"]

# The PACTOR-4 "dB @ 4 kHz" reference bandwidth, in Hz — the band the convention counts.
PACTOR4_REF_BW = 4000.0

# Shortest noise gap that supports an in-band PSD estimate, in seconds. Measured
# (Butterworth-6 300–2700 Hz, true +6 dB@4k, 8 seeds, fs 48000): the residual error is
# −0.12…−0.04 dB with a 10–90 spread of 0.26–0.27 dB for gaps ≥ 0.20 s, 0.61–0.70 dB at
# 0.05–0.10 s, and 1.33 dB at 0.01–0.02 s. Below this the estimate is worse than the bias it
# removes, so the caller falls back to the flat form — degrading to the status quo, never to
# noise. The transmit bracket gives 0.30 s (``arq/phy.py`` ``LEAD_SILENCE_S``), comfortably above.
SNR_MIN_GAP_S = 0.05

# Lower-edge margin of the lead-silence noise gap, in seconds: how far inside the transmitter's
# guaranteed silence the gap starts. It must cover (a) the receiver's onset estimate landing EARLY —
# measured (sim, CFO 8 Hz, 0/2/8.8 ms echo, 2026-09-14) at <= 1.06 ms early on coherent rungs 0/v4-5/3,
# a constant 3.0 ms early on split-baud rung 4, and never early on floor rung v4-9 (+7.25 ms late) —
# and (b) the previous burst's energy ringing past its last emitted sample: the 8.8 ms delay spread
# the design equalizes (design.md §4.1 table) plus the coherent RRC half-span (200 samples = 4.2 ms
# at fs 48000). That sums to ~16 ms; 50 ms is ~3x it. Against the 0.30 s coherent lead it leaves a
# 0.25 s gap, so the estimate's sampling spread grows by sqrt(0.30/0.25) = 1.10x (measured: in-band
# spread 0.16 -> 0.18 dB), still far above SNR_MIN_GAP_S.
NOISE_GAP_EDGE_MARGIN_S = 0.05


def lead_noise_gap(onset: int, *, lead_silence_s: float, audio_fs: float, edge_guard: int) -> slice:
    """The noise-only slice before a burst: the transmitter's guaranteed lead silence, guarded.

    The gap method needs samples that are *noise only*. The one span a transmitter guarantees is its
    own keying lead silence, ``[onset - lead, onset)``; what comes before it is unknown — in a
    streaming span or a long listen window it is usually the previous burst's tail, and counting it
    as noise under-reported +25 dB@4k as +10.3 dB (sim, rung 3, 0.5 s tail + 4 s gap). So the slice
    is::

        hi = onset - edge_guard
        lo = max(edge_guard, onset - lead + max(edge_guard, NOISE_GAP_EDGE_MARGIN_S * fs))

    ``edge_guard`` is each waveform's own guard against its onset estimate landing late (the upper
    edge; ``2*sps`` coherent, one symbol FSK) and is never less than the margin at the lower edge.

    When the recording holds less than the guaranteed lead (``onset`` close to the start of the
    audio) ``lo`` clamps to ``edge_guard`` and the slice is exactly the historical
    ``[edge_guard, onset - edge_guard)``: nothing earlier exists to contaminate it. A lead shorter
    than both guards yields an empty slice, which every caller already treats as "no gap" (NaN /
    fallback) — never as licence to measure outside the silence.
    """
    lead = int(round(float(lead_silence_s) * float(audio_fs)))
    margin = max(int(edge_guard), int(round(NOISE_GAP_EDGE_MARGIN_S * float(audio_fs))))
    hi = max(int(edge_guard), int(onset) - int(edge_guard))
    lo = min(hi, max(int(edge_guard), int(onset) - lead + margin))
    return slice(lo, hi)


# Shortest noise gap that supports a REPORTED SNR (defect, on air 2026-09-15, megatest block E,
# SSB-pair: a streaming window opened with the burst already on air -- span start 0, 7 ms and 27 ms
# of audio before the preamble -- and the report read ~+8 dB high against the AirSpy-decoded SNR; 2 of
# 194 windows). A few ms of gap is both tiny-sample and exposed to onset smear or a receiver still
# settling, so below this length the estimator reports no measurement (NaN) rather than a number.
#
# Derivation. The noise power is the mean of x^2 over T seconds of noise band-limited to B Hz, whose
# relative spread is 1/sqrt(B*T) (the variance law in `grown_noise_gap`). At high SNR -- the regime
# of the defect, where S/sigma^2 >> 1 and the P - sigma^2 subtraction adds nothing -- that is
# 10/ln(10)/sqrt(B*T) dB of reported error. Requiring SNR_REPORT_SIGMAS of it inside a tolerance
# `tol` gives B*T >= (2 * 4.343 / tol)^2. The tolerances are the station sim's gate
# (`scripts/run_station_sim.py` SNR_TOLERANCE_SCHEDULE; a test pins the equality), per family:
#
#   coherent rungs 0-3, tol 0.5 dB (the schedule's >= +6 dB band, where they fly): B*T >= 302,
#     B = 2000 Hz -> 151 ms, against a 249 ms guarded lead (it was 126 ms at the 2400 Bd this
#     project shipped until 2026-09-21: a narrower waveform measures its own noise band more
#     slowly, so the margin over the lead fell from 2.0x to 1.65x and is still comfortable);
#   floor rungs v4-9-v4-15 and crawl rungs 4-6, tol 2.0 dB (below the coherent control floor): B*T >= 18.9,
#     i.e. 26 ms (rungs v4-9-v4-10, B 732 Hz) and 54 ms (rung v4-11, B 348 Hz), already under the one-symbol
#     (83 ms) minimum those links had; 315 ms (rungs v4-12-v4-15, B 60 Hz), 111 ms (16-17, B 170 Hz) and
#     130 ms (18, B 145 Hz), each longer than the guarded lead its own transmitter guarantees.
#
# The bound is clamped to that guarded lead (`lead_noise_gap` on a full recording): a record holding
# the whole lead keeps reporting as it always did, and the growth past the lead (`grown_noise_gap`)
# supplies the rest in a streaming span. So on rungs 4-6 the rule reads "the whole lead must be in
# the recording", not the 2-sigma bound, which their lead alone cannot meet.
#
# The DEMODULATOR is not gated: the coherent equalizer keeps deriving its noise variance from the same
# short-gap estimate (`modem.otalink.OTARxInfo.snr_demod_db`), so decoding is bit-identical; the FSK
# links take theirs from `_measure_noise`, untouched. Measured (sim, rung 0, +17/+20 dB@4k, 2 frames x
# 8 seeds): 16/16 decoded with the measured variance, with it 8 dB overconfident, and with the no-gap
# fallback alike, so the LLR scale does not decide delivery there.
SNR_REPORT_SIGMAS = 2.0
SNR_REPORT_TOL_COHERENT_DB = 0.5
SNR_REPORT_TOL_ROBUST_DB = 2.0


def min_report_gap_samples(*, noise_band_hz: tuple[float, float], audio_fs: float, tol_db: float,
                           lead_silence_s: float, edge_guard: int) -> int:
    """Fewest noise-gap samples that support a reported SNR within ``tol_db`` (see the block above).

    ``ceil((SNR_REPORT_SIGMAS * 10/ln10 / tol_db)^2 / B * fs)``, clamped to the guarded lead
    silence :func:`lead_noise_gap` yields on a recording that holds the whole lead.
    """
    bw = float(noise_band_hz[1]) - float(noise_band_hz[0])
    fs = float(audio_fs)
    bt = (SNR_REPORT_SIGMAS * 10.0 / np.log(10.0) / float(tol_db)) ** 2
    stat = int(np.ceil(bt / bw * fs))
    lead = int(round(float(lead_silence_s) * fs))
    full = lead_noise_gap(10 * lead, lead_silence_s=lead_silence_s, audio_fs=fs,
                          edge_guard=edge_guard)
    return min(stat, full.stop - full.start)


# Consistency test for growing the noise gap backwards past the guaranteed lead silence.
#
# Statistic. For real Gaussian noise band-limited to B Hz, the time-average of x^2 over T seconds
# has variance P^2/(B*T): with R(tau) = P*sinc(B*tau)*cos(2*pi*f0*tau), var = (2/T)*int R^2 = P^2/(BT).
# So a window's in-band power q and the accepted region's in-band power p (T0 seconds) differ, under
# "same noise", by a relative spread sigma = sqrt(1/(B*T) + 1/(B*T0)); the Gaussian form is good once
# B*T >= NOISE_GAP_MIN_BT (a chi-square with 2BT >= 50 degrees of freedom).
#
# Threshold. |q/p - 1| > K*sigma stops the growth. A false stop only SHORTENS the gap (a precision
# cost, never a bias), so K is set for a rare false stop over the many overlapping windows of a long
# recording: K = 4 is a two-sided Gaussian tail of 6.3e-5 per test. The test is symmetric: a window
# far BELOW the reference is not this noise either -- a receiver still recovering from its own key-up
# (muted/AGC-pumped audio) or a zero-filled capture pad would drag sigma^2 down and read the SNR high.
#
# Detection limit (physics, not tuning). A prior tail with in-band S/N rho and duration T_t is seen
# only if rho*sqrt(B*T_t) exceeds ~K. rho = SNR@4k(linear) * 4000/B. So a coherent tail at -5 dB@4k
# (B 2000 Hz) is caught within 4 ms, while a 0.5 s crawl tail at -17 dB (B 170 Hz) sits at 4.3 and a
# 0.5 s floor-rung-v4-9 tail at -18 dB (B 732 Hz) at 1.6 -- below the limit. An undetected tail of
# fraction f of the gap biases SNR by ~10*log10(1 - f) at deep SNR; the growth keeps f small by
# taking all the clean noise that precedes it.
NOISE_GAP_CONSISTENCY_K = 4.0
#: Window length in B*T units (2BT = 200 degrees of freedom, relative spread 0.1), and at least 50 ms.
NOISE_GAP_WINDOW_BT = 100.0
#: Shortest window tested at the recording start (2BT = 50 degrees of freedom).
NOISE_GAP_MIN_BT = 25.0
#: Forward-filter settling excluded at the recording start, in units of 1/B.
_NOISE_GAP_SETTLE_B = 8.0


#: Consecutive exact-zero samples that mark muted or padded audio. Real noise can hold a single zero (an int16
#: codec at a low level); 32 in a row has probability far below anything a recording reaches.
ZERO_RUN_MIN = 32


def after_zero_run(audio: np.ndarray, stop: int, min_run: int = ZERO_RUN_MIN) -> int:
    """The first sample after the last run of ``min_run`` or more exact zeros in ``audio[:stop]``, or 0."""
    x = np.asarray(audio[:max(0, int(stop))])
    z = np.flatnonzero(x == 0.0)
    if z.size < min_run:
        return 0
    # Run boundaries: where consecutive zero indices break. Walk the runs from the newest back.
    breaks = np.flatnonzero(np.diff(z) != 1)
    ends = np.r_[breaks, z.size - 1]
    starts = np.r_[0, breaks + 1]
    for s, e in zip(starts[::-1], ends[::-1]):
        if e - s + 1 >= min_run:
            return int(z[e]) + 1
    return 0


def grown_noise_gap(audio: np.ndarray, onset: int, *, lead_silence_s: float, audio_fs: float,
                    edge_guard: int, noise_band_hz: tuple[float, float] | None) -> slice:
    """The longest contiguous noise-only slice before a burst: the lead silence, grown backwards.

    Starts from :func:`lead_noise_gap` -- the silence the transmitter guarantees -- and extends it
    towards the recording start while each earlier window's **in-band** power (``noise_band_hz``, the
    waveform's own band) stays statistically consistent with the region already accepted
    (:data:`NOISE_GAP_CONSISTENCY_K`). It stops at the first inconsistent window: a previous burst's
    tail (power above) or a quiet stretch (power below).

    Why grow at all. The gap method subtracts sigma^2 from the burst power, so sigma^2 must be known to
    a fraction of S/sigma^2. At -17 dB@4k on a crawl rung that is ~4 %, which the 0.2 s guaranteed
    lead cannot deliver (±7 % at 432 samples): bounding the gap to the lead alone collapsed the report
    to -inf on 3 of 8 seeds and stopped three robust sessions delivering (sim). Growing restores the
    full-recording precision on a clean record; the test keeps a detectable tail out.

    Windows are ``max(50 ms, NOISE_GAP_WINDOW_BT/B)`` long and step by a quarter window. A step is
    accepted only after the whole window beyond it passes, so a tail can enter the gap only if a full
    window of it went undetected. Where fewer than a window's samples remain before the recording start,
    the remainder is tested as one window if ``B*T >= NOISE_GAP_MIN_BT``, otherwise left out.

    Falls back to the reference slice when no band is given, when there is nothing before it to test,
    or when the reference holds no power (a zero-noise synthetic record: there is no statistic).
    The in-band power is computed with a forward-only Butterworth bandpass, so the burst after
    ``onset`` never leaks into the gap.
    """
    ref = lead_noise_gap(onset, lead_silence_s=lead_silence_s, audio_fs=audio_fs,
                         edge_guard=edge_guard)
    # Never past a run of digital zeros: that is a receiver muted by its own key-up or a capture pad, not
    # noise. stack-sim 2026-11-09: a reply 0.46 s into a window put the lead slice inside the station's
    # half-duplex mute, a -2 dB@4k rung-10 burst reported +16.8 dB, and the peer was commanded to rung 12.
    floor = after_zero_run(audio, ref.stop)
    if floor > ref.start:
        ref = slice(min(floor, ref.stop), ref.stop)
    if noise_band_hz is None or ref.stop - ref.start <= 0:
        return ref
    fs = float(audio_fs)
    lo_hz, hi_hz = float(noise_band_hz[0]), float(noise_band_hz[1])
    bw = hi_hz - lo_hz
    if not (0.0 < lo_hz < hi_hz < fs / 2.0):
        return ref
    start_min = max(int(edge_guard), floor) + int(round(_NOISE_GAP_SETTLE_B / bw * fs))
    win = max(int(round(0.05 * fs)), int(round(NOISE_GAP_WINDOW_BT / bw * fs)))
    min_win = int(round(NOISE_GAP_MIN_BT / bw * fs))
    if ref.start - start_min < min_win:
        return ref
    from scipy.signal import butter, sosfilt   # noqa: PLC0415 - scipy.signal already a dependency

    sos = butter(4, [lo_hz / (fs / 2.0), hi_hz / (fs / 2.0)], btype="band", output="sos")
    x = sosfilt(sos, np.asarray(audio[:ref.stop], dtype=float))
    c = np.concatenate([[0.0], np.cumsum(x * x)])
    hi = ref.stop

    def power(a: int, b: int) -> float:
        return (c[b] - c[a]) / float(b - a)

    b = ref.start
    p = power(b, hi)
    if not p > 0.0:
        return ref
    hop = max(1, win // 4)
    while b > start_min:
        a = max(start_min, b - win)
        n = b - a
        if n < min_win:
            break
        q = power(a, b)
        sigma = np.sqrt(fs / (bw * n) + fs / (bw * (hi - b)))
        if abs(q / p - 1.0) > NOISE_GAP_CONSISTENCY_K * sigma:
            break
        b = a if a == start_min else b - hop
        p = power(b, hi)
    return slice(b, hi)

# Fewest PSD bins the band must span for its mean to be a meaningful estimate. Under this the
# band is a couple of Welch bins wide and its mean is dominated by the periodogram's own
# chi-squared spread, so the flat fallback is the better answer.
_MIN_BAND_BINS = 4

# Welch segments across the gap. Enough averaging to pull the periodogram's variance down
# (a chi-squared-2 estimate per bin becomes ~chi-squared-2N), few enough that each segment still
# resolves the filter skirt at a 0.30 s gap: 2048 samples ≈ 23 Hz bins at 48 kHz.
_WELCH_SEGMENTS = 6

# How many standard deviations of the in-band estimate's OWN sampling spread the two answers must
# differ by before the in-band one is believed.
#
# The two estimators are not equally precise, and the difference is structural, not a defect. The
# flat form averages the noise over the whole fs/2, so on white noise its 1σ is 4.343/√(fs·T/2)
# — 0.08 dB over a 0.12 s gap at 48 kHz. The in-band form deliberately looks at B Hz only, so its
# 1σ is 4.343/√(B·T) — 0.28 dB over the same gap at B = 2000. Measured, not modelled: a 0.123 s
# gap of white noise (seed 11 of `test_snr_estimated_from_leading_gap`) really does hold +0.62 dB
# more power in 300–2700 Hz than the ensemble mean, and an in-band estimator correctly reports it.
# Paying that spread everywhere would have moved a passing sim number for no gain, since on the
# AWGN bench there is nothing to correct.
#
# So the in-band measurement is used as EVIDENCE, not as a replacement: when it agrees with
# flat-to-Nyquist inside its own noise the assumption stands and the low-variance form is
# returned unchanged; when it disagrees by more than this many σ the noise is demonstrably not
# white and the in-band value is the only correct one. The separation is enormous where it
# matters — an SSB receive filter at fs 48000 puts the two 9.5–10.5 dB apart against a 0.16 dB σ
# at the deployed 0.30 s bracket, i.e. ~60σ — so a 4σ gate costs nothing there while making the
# white-noise identity exact rather than approximate (P(false trigger) ≈ 6e−5 per estimate).
# What it does forgo is a real bias SMALLER than 4σ. At the floor family's bandwidth-time
# products that is the whole effect: B·T ≈ 124 (`floor_otalink`) gives 1σ = 0.39 dB, 4σ =
# 1.56 dB; B·T ≈ 20 (`split_baud`) gives 1σ = 0.98 dB, 4σ = 3.91 dB — both above the ~1 dB the
# convention is worth at fs 4000–8000, so **those two call sites are effectively inert** (P2
# review must-fix 5): they pass the kwarg, and the gate returns the flat form. Only the coherent
# family (B·T ≈ 700) is corrected. That is the conservative direction — the flat form is the
# status quo, and an estimate noisier than the bias it removes is not an improvement — but it
# means the floor rungs' `snr_q` still carries the bias through a narrow receive filter.
_SIGNIFICANCE_SIGMAS = 4.0


def _in_band_psd(gap: np.ndarray, audio_fs: float,
                 band_hz: tuple[float, float]) -> tuple[float, float] | None:
    """``(N0, σ_dB)`` — mean one-sided noise PSD over ``band_hz`` and its own sampling spread.

    ``scipy.signal.welch``'s one-sided ``density`` scaling integrates to the signal's variance,
    so on white-to-Nyquist noise the mean over any band is ``σ²/(fs/2)`` — the closed form the
    flat estimator assumes. That identity is what makes measuring the band a generalization of
    assuming it rather than a second, rival estimator.

    ``σ_dB`` is the estimate's standard deviation in dB, ``4.343/√(B·T)``: a band-averaged
    periodogram over ``B`` Hz and ``T`` seconds carries ``2·B·T`` degrees of freedom, so its
    relative standard deviation is ``√(2/(2·B·T))``. It is returned alongside the value because
    the caller uses it to decide whether a disagreement with the flat form is real (see
    :data:`_SIGNIFICANCE_SIGMAS`); measured against 40 white-noise seeds it predicts the observed
    spread to within a few percent (0.25 dB predicted / 0.27 dB measured at B·T = 295, 0.16/0.16
    at B·T = 713).

    ``None`` is returned (and the caller keeps the flat form) when the gap is shorter than
    :data:`SNR_MIN_GAP_S`, when the band lies outside ``[0, fs/2]``, or when it spans fewer than
    :data:`_MIN_BAND_BINS` PSD bins.
    """
    gap = np.asarray(gap, dtype=float)
    if gap.size < int(SNR_MIN_GAP_S * audio_fs) or gap.size < 16:
        return None
    lo, hi = float(min(band_hz)), float(max(band_hz))
    lo = max(0.0, lo)
    hi = min(hi, audio_fs / 2.0)
    if not (hi > lo):
        return None
    nperseg = 1 << max(4, int(np.floor(np.log2(max(16, gap.size // _WELCH_SEGMENTS)))))
    nperseg = min(nperseg, gap.size)
    freqs, pxx = welch(gap, fs=audio_fs, nperseg=nperseg)
    mask = (freqs >= lo) & (freqs <= hi)
    if int(np.count_nonzero(mask)) < _MIN_BAND_BINS:
        return None
    n0 = float(np.mean(pxx[mask]))
    if not np.isfinite(n0) or n0 <= 0.0:
        return None
    band_time = (hi - lo) * (gap.size / float(audio_fs))
    sigma_db = 10.0 / np.log(10.0) / np.sqrt(max(band_time, 1e-9))
    return n0, float(sigma_db)


def estimate_snr4k_db(
    audio: np.ndarray,
    noise_slice: slice,
    signal_slice: slice,
    audio_fs: float,
    ref_bw: float = PACTOR4_REF_BW,
    *,
    noise_band_hz: tuple[float, float] | None = None,
) -> float:
    """Estimate SNR in the ``ref_bw`` (4 kHz) reference band from real audio.

    Parameters
    ----------
    audio:
        Real received audio (a sound-card recording).
    noise_slice:
        A noise-only span (a silence gap around the burst).
    signal_slice:
        A signal-plus-noise span (inside the burst).
    audio_fs:
        Audio sample rate (Hz).
    ref_bw:
        Reference bandwidth for the SNR convention (Hz); 4 kHz for the PACTOR-4
        "dB @ 4 kHz" figure.
    noise_band_hz:
        ``(low, high)`` edges of the **signal's own band**, in Hz. When given, ``N0`` is the
        mean of the gap's Welch PSD over that band instead of ``σ²/(fs/2)`` — correct under any
        receive filter, and identical (≤ 0.1 dB) when the noise really is white to Nyquist. The
        band to pass is the waveform's −3 dB band: for an RRC ``|H(1/2T)| = 1/√2`` at every
        roll-off, so the −3 dB bandwidth *is* the symbol rate (``modem/spectrum.py``) and the
        coherent family's band is ``carrier_hz ± symbol_rate/2``; the floor family's is
        :meth:`modem.fsk_passband.FSKPassband.occupied_bw_hz`. The in-band value replaces the
        flat one only when it is statistically distinguishable from it
        (:data:`_SIGNIFICANCE_SIGMAS`). ``None`` keeps the flat form unconditionally — the
        documented fallback, also taken when the gap is shorter than :data:`SNR_MIN_GAP_S` or
        the band spans too few PSD bins.

    Returns
    -------
    SNR in dB within ``ref_bw``. Returns ``-inf`` if the burst power does not
    exceed the noise floor (no detectable signal).
    """
    audio = np.asarray(audio, dtype=float)
    gap = audio[noise_slice]
    noise_var = float(np.mean(gap ** 2))
    burst_power = float(np.mean(audio[signal_slice] ** 2))
    sig = burst_power - noise_var
    if sig <= 0.0 or noise_var <= 0.0:
        return float("-inf")
    n0 = noise_var / (audio_fs / 2.0)       # white to Nyquist — the special case
    measured = _in_band_psd(gap, audio_fs, noise_band_hz) if noise_band_hz is not None else None
    if measured is not None:
        n0_band, sigma_db = measured
        # Believe the band only where it disagrees with flat-to-Nyquist by more than its own
        # sampling spread can explain (see `_SIGNIFICANCE_SIGMAS`). Real receive-filter shaping
        # is tens of sigmas away; a white gap is not.
        if abs(10.0 * np.log10(n0_band / n0)) > _SIGNIFICANCE_SIGMAS * sigma_db:
            n0 = n0_band
    return 10.0 * np.log10(sig / (n0 * ref_bw))


# --------------------------------------------------------------------------- #
# In-burst N0 for the non-coherent FSK families (module docstring "In-burst N0").
# --------------------------------------------------------------------------- #
#: Timing search half-width, in payload symbols. Sized 0.5 on ca480b5, whose acquirers left the floor
#: payload window +29 samples late (0.087 symbol, one 0.34-symbol outlier on rung v4-12 at -21 dB) and the
#: split-baud one 12 samples early with a +7...+8 Hz CFO residual at 0 dB@4k. eb52fec made both
#: estimates independent of the timing-grid phase, and the search was shrunk to +-0.05 symbol /
#: +-2 Hz (owner-approved 2026-09-17). Measured on identical audio against the wide search (sim):
#: static, 20 seeds, floor rungs v4-9/v4-12 and crawl rungs 4-6 at their deep points, within 0.02 dB of
#: the mean; 12 seeds x static / ccir_good / ccir_moderate / ccir_poor / flutter_10hz x rungs 4-6,
#: 8 Hz dial offset, mean shift -0.09...+0.01 dB per cell, worst frame 0.41 dB, decodes identical
#: (`~/fractor-bench-data/2026-09-17_crawl_surface/narrow_search/`). The residual reads low, the
#: conservative direction for rate selection.
INBURST_TIMING_SEARCH_SYM = 0.05
#: Residual-CFO search half-width, Hz. At `INBURST_CFO_STEP_BAUD` 0.1 this is one step either side on
#: the floor rungs and no CFO search on the crawl rungs (a 5 / 2.5 Hz step at baud 50 / 25).
INBURST_CFO_SEARCH_HZ = 2.0
#: CFO grid step as a fraction of the baud: a half-step residual costs (pi*0.05)^2/3 = 0.8 % of the
#: captured symbol energy, 0.04 dB, on every rung.
INBURST_CFO_STEP_BAUD = 0.1
#: Symbols the (timing, CFO) search runs over, evenly spaced across the frame. The final estimate
#: uses every symbol; the search only has to find a peak that 300+ symbols already resolve.
INBURST_SEARCH_SYMBOLS = 2048


@dataclass(frozen=True)
class InBurstSnr:
    """One in-burst measurement: the report, and what the search found."""

    snr4k_db: float
    #: Noise energy per real signal-space dimension, ``N0 * fs / 2`` -- the per-sample variance white
    #: noise of that in-band PSD would have, i.e. the ``noise_var`` convention of ``_measure_noise``.
    noise_var: float
    #: Payload window offset the search chose, samples (positive = later than the caller's start).
    timing_offset: int
    #: Residual CFO the search chose, Hz.
    cfo_offset_hz: float
    #: Symbols the estimate averaged over.
    n_symbols: int


def fsk_inburst_snr4k(audio: np.ndarray, start: int, tones: np.ndarray, *, sps: int,
                      tone_hz: np.ndarray, audio_fs: float,
                      ref_bw: float = PACTOR4_REF_BW) -> InBurstSnr | None:
    """SNR @ 4 kHz measured inside a non-coherent M-FSK burst whose symbols are known.

    ``audio`` is the real, CFO-corrected audio the demodulator decoded; ``start`` the sample its
    payload window starts at; ``tones[k]`` the tone index symbol ``k`` carried (the decoded frame
    re-encoded, :meth:`modem.conv_floor_link.ConvFloorLink.symbol_tones`). Returns ``None`` when no symbol lies
    inside the audio or the geometry has no noise subspace (``2M > sps``).

    Derivation. A symbol is ``sqrt(2P)*cos(w_t n + phi)`` over ``sps`` samples plus real noise. Its
    signal lies in the 2-D real span of ``{cos w_t n, sin w_t n}`` for any channel phase ``phi``. Take
    an orthonormal basis of the 2M-dimensional span of every tone's cos and sin, with the occupied
    tone's pair first (QR). For noise of two-sided PSD ``N0/2`` near the tones, each unit basis
    vector collects ``E[(q.w)^2] = N0*fs/2 =: Nd``. So per symbol the occupied pair holds
    ``sps*P + 2*Nd`` and the other ``2M-2`` dimensions hold ``(2M-2)*Nd`` and no signal. Averaged over
    the frame, ``S = mean(pair energy) - 2*Nd`` is ``sps*P``, and::

        SNR@4k = P / (N0 * ref_bw) = S / (2*Nd) * (fs/sps) / ref_bw = Es/N0 * baud / ref_bw.

    ``Nd`` is measured at the tones, so a receive filter's colouring is measured, not assumed.

    Why a projection and not the classic unoccupied-bin energy ``|sum y e^{-j w_j n}|^2``. That form
    reads ``sps*Nd`` of noise only where the tones are orthogonal over a symbol. The crawl rungs'
    120 Hz spacing at baud 50 is 2.4 cycles, so the occupied tone puts 1.6 % of its energy into the
    other bin. Measured (sim, synthetic, 40 seeds), the bin form reads rung 4 at +10 dB@4k as
    -11.5 dB too low and at 0 dB -3.7 dB; the projection is within 0.03 dB at both. On the
    near-orthogonal floor spacing (48 Hz x 83 ms = 3.996 cycles) the two agree to 0.01 dB below 0 dB.

    Why the decoded tones and not the strongest bin. At the depths this estimator exists for,
    non-coherent BFSK picks the wrong tone on ~20 % of symbols (Es/N0 = +2 dB on rung 4 at -17 dB@4k),
    and the strongest bin is biased toward signal. Measured (sim, synthetic): hard decisions read
    +2.3 dB high on rung 4 at -17 dB and +9.2 dB high at -25 dB; the decoded frame's tones read
    +0.01 and -0.45 dB.

    Timing and residual CFO. A payload window offset by tau samples puts part of the neighbouring
    symbol into the noise subspace; a residual CFO rotates the tone out of its pair. Measured (sim,
    synthetic, known tones, no search): rung 4 at 0 dB reads -0.7 dB at 2 samples and -1.7 dB at
    4; rung v4-12 at 0 dB reads -2.3 dB at a 2 Hz residual. The acquirers can leave that much
    (:data:`INBURST_TIMING_SEARCH_SYM`, :data:`INBURST_CFO_SEARCH_HZ`). So the estimator first
    searches offset and residual CFO for the largest energy captured by the known tones over up to
    :data:`INBURST_SEARCH_SYMBOLS` symbols, then projects every symbol at that point. The search
    maximises a noisy statistic, which biases the signal term upward where it is weakest: measured
    +0.7 dB on rung 4 at -25 dB@4k (14 dB below its floor, where it does not decode), +0.06 dB at
    -21 dB and below 0.05 dB from -17 dB up.
    """
    x = np.asarray(audio, dtype=float)
    tones = np.asarray(tones, dtype=int)
    freqs = np.asarray(tone_hz, dtype=float)
    m, sps, start, fs = int(freqs.size), int(sps), int(start), float(audio_fs)
    if m < 2 or 2 * m > sps or tones.size == 0:
        return None
    half = int(round(INBURST_TIMING_SEARCH_SYM * sps))

    # (timing, residual CFO) search on a spread of symbols, their own tones only.
    idx = np.unique(np.linspace(0, tones.size - 1, min(tones.size, INBURST_SEARCH_SYMBOLS))
                    .round().astype(int))
    lo = start + idx * sps - half
    inside = (lo >= 0) & (lo + sps + 2 * half <= x.size)
    idx, lo = idx[inside], lo[inside]
    if idx.size == 0:
        return None
    span = np.arange(sps + 2 * half)
    seg = x[lo[:, None] + span]
    step = INBURST_CFO_STEP_BAUD * fs / sps
    n_steps = int(np.floor(INBURST_CFO_SEARCH_HZ / step))
    # Raw argmax, deliberately unsmoothed: the captured energy is not symmetric about the true offset
    # (measured, rung 4 at +10 dB@4k: 0.991 of the peak one sample early, 0.953 one sample late),
    # so a symmetric smoother moved the peak a sample early and read -1.3 dB there. At deep SNR the
    # raw argmax wanders a few samples instead, which costs under 0.3 dB (sim).
    best, tau, dcfo = -np.inf, 0, 0.0
    for d in np.arange(-n_steps, n_steps + 1) * step:
        w = 2.0 * np.pi * (freqs[tones[idx]] + d) / fs
        c = np.cumsum(seg * np.exp(-1j * w[:, None] * span), axis=1)
        c = np.concatenate([np.zeros((idx.size, 1), dtype=complex), c], axis=1)
        e = np.sum(np.abs(c[:, sps:] - c[:, :-sps]) ** 2, axis=0)   # one entry per window offset
        j = int(np.argmax(e))
        if e[j] > best:
            best, tau, dcfo = float(e[j]), j - half, float(d)

    # Exact projection of every in-bounds symbol at the chosen point.
    n = np.arange(sps)
    k_all = np.arange(tones.size)
    es = en = 0.0
    count = 0
    for tone in range(m):
        order = [tone] + [j for j in range(m) if j != tone]
        w = 2.0 * np.pi * (freqs[order] + dcfo) / fs
        basis = np.empty((sps, 2 * m))
        basis[:, 0::2] = np.cos(np.outer(n, w))
        basis[:, 1::2] = np.sin(np.outer(n, w))
        q, _ = np.linalg.qr(basis)
        s0 = start + tau + k_all[tones == tone] * sps
        s0 = s0[(s0 >= 0) & (s0 + sps <= x.size)]
        for c0 in range(0, s0.size, 4096):
            p = x[s0[c0:c0 + 4096, None] + n] @ q
            es += float(np.sum(p[:, :2] ** 2))
            en += float(np.sum(p[:, 2:] ** 2))
        count += int(s0.size)
    if count == 0:
        return None
    nd = en / (count * (2 * m - 2))
    if not nd > 0.0:
        return None
    s = es / count - 2.0 * nd
    snr = float("-inf") if s <= 0.0 else 10.0 * np.log10(s / (2.0 * nd) * (fs / sps) / ref_bw)
    return InBurstSnr(snr4k_db=snr, noise_var=nd, timing_offset=tau, cfo_offset_hz=dcfo,
                      n_symbols=count)
