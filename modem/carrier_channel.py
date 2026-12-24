"""Measure a real HF path from a known carrier — the passive sounding leg.

`docs/reference/prd_channel_sounding.md` §5.1. Standard time-and-frequency
stations (BPM, WWV/WWVH, JJY) radiate continuously from atomic references.
Recorded on a GPS-disciplined receiver, their carrier is a *known* signal whose
received complex gain is the ionospheric path itself, sampled for as long as we
care to listen — at zero transmit cost, and with no licence exposure.

What that yields, against the gaps in `channel_sim` (PRD §1): the bulk Doppler
**shift** (which every shipped profile sets to 0), the Doppler **spread**, the
fading statistics, and — by repeating the measurement over hours — how far all
of them drift, which the Watterson model assumes they do not.

What it cannot yield is delay spread: a carrier is one tone, and delay
resolution goes as 1/bandwidth. That is what the active leg (PRD §3) is for.
Nothing in this module may be read as a delay-spread measurement.

The estimators are the station's own (`modem.doppler`), not a second
implementation — so a real ionosphere tests the code that actually flies, and a
disagreement between this and the bench is a disagreement about the channel
rather than about two people's arithmetic (CLAUDE.md, measurement discipline).

PARKED: this module is an **instrument**, not a station capability. Nothing on
`scripts/stations/station_v0_03.py`'s import closure calls it, and nothing
should: it measures a *carrier*, which the station never transmits or receives.
It lives in `modem/` to share `modem.doppler`'s estimators and conventions
rather than fork them. Registered `parked` in `scripts/tests/reachability.py` so
that its deadness is a recorded decision and cannot be mistaken for an oversight
of the kind that register exists to catch.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

import numpy as np
from scipy.signal import resample_poly

from .doppler import estimate_doppler_shift_hz, estimate_doppler_spread_hz

__all__ = [
    "CarrierChannel",
    "SPREAD_RESOLUTION_MARGIN",
    "max_resolvable_spread_hz",
    "spread_is_resolvable",
    "carrier_gain",
    "carrier_presence_db",
    "coherence_time_s",
    "correlation_vs_gaussian",
    "find_carrier_hz",
    "measure_carrier_channel",
    "rician_k",
    "doppler_modes",
    "gaussian_residual_control",
    "gaussian_shape_residual",
    "shift_standard_error_hz",
    "spread_noise_ratio",
    "spread_precision",
    "within_capture_stationarity",
]

# Output rate for the extracted gain process. It must clear twice the widest
# Doppler we expect to meet — the auroral legs are the 30 Hz class
# (`channel_sim.profiles` "disturbed") — with margin for the anti-alias skirt,
# while staying low enough that a 5-minute record is a few 10^4 snapshots
# rather than 10^7. 200 Hz gives an unambiguous shift range of +/-100 Hz.
DEFAULT_GAIN_FS = 200.0

# Segment span for the averaged periodogram in :func:`doppler_modes`. Fixes the
# spectral resolution at ~1/SEGMENT_SPAN_S (0.2 Hz) whatever the record length,
# which is what keeps the false-mode rate flat across durations.
SEGMENT_SPAN_S = 5.0


@dataclass(frozen=True)
class CarrierChannel:
    """What one carrier record says about the path that carried it.

    ``None`` in any field means *unknown* — too short a record, too little
    signal, or full decorrelation — and must never be substituted with 0.0.
    This repo has shipped a fabricated 10.0 dB SNR onto the wire once
    (`CLAUDE.md`); an unknown that reads as a number is the same defect.
    """

    doppler_shift_hz: float | None
    doppler_spread_hz: float | None
    """Gaussian 2-sigma width — the Watterson convention (`channel_sim.watterson`)."""
    rician_k_db: float | None
    coherence_time_s: float | None
    gain_fs_hz: float
    n_snapshots: int
    duration_s: float


def find_carrier_hz(iq: np.ndarray, fs: float, search_hz: float | None = None) -> float:
    """Offset (Hz) of the strongest spectral line — for acquisition only.

    **Do not mix by this to measure Doppler.** Centring on the measured peak
    subtracts the very bulk shift the measurement is after and reports it as
    zero, with no symptom; that is why :func:`carrier_gain` takes a *nominal*
    frequency instead. Use this to confirm the carrier is where it should be,
    to catch a mistuned receiver, or to size the search — never as the
    reference.
    """
    x = np.asarray(iq)
    n = int(2 ** np.ceil(np.log2(max(len(x), 2))))
    spec = np.fft.fftshift(np.abs(np.fft.fft(x, n)))
    freqs = np.fft.fftshift(np.fft.fftfreq(n, 1.0 / fs))
    if search_hz is not None:
        keep = np.abs(freqs) <= search_hz
        spec, freqs = spec[keep], freqs[keep]
    return float(freqs[int(np.argmax(spec))])


def carrier_presence_db(iq: np.ndarray, fs: float, nominal_hz: float = 0.0,
                        search_hz: float = 50.0, floor_hz: float = 2000.0,
                        nfft: int = 1 << 18) -> float:
    """How far the carrier stands above the local noise floor, in dB.

    Peak spectral density within ``+/-search_hz`` of nominal, over the median
    density across ``+/-floor_hz`` — the guard that says whether there is a
    signal to measure at all.

    **Why this is not optional.** Every estimator here returns a number from
    noise as readily as from a carrier, and the numbers look ordinary. Measured
    on a real empty channel (RWM 9.996 MHz into Tokyo, 90 s, no propagation):
    this ratio read **10.9 dB**, while the pipeline confidently reported a
    Doppler shift of 8.718 Hz and a spread of 10.298 Hz — both pure noise. A
    present carrier stands tens of dB clear. Gate on this before believing
    anything else.
    """
    x = np.asarray(iq, dtype=complex)
    n = min(int(nfft), x.size)
    if n < 16:
        return -np.inf
    w = np.hanning(n)
    segs = [np.abs(np.fft.fftshift(np.fft.fft(x[i:i + n] * w))) ** 2
            for i in range(0, x.size - n + 1, n)]
    if not segs:
        return -np.inf
    psd = np.mean(segs, axis=0)
    f = np.fft.fftshift(np.fft.fftfreq(n, 1.0 / fs)) - nominal_hz
    near, wide = np.abs(f) <= search_hz, np.abs(f) <= floor_hz
    if not np.any(near) or not np.any(wide):
        return -np.inf
    # The floor excludes twice the search width so the carrier's own skirts do
    # not raise the very floor it is being compared against.
    floor = psd[wide & (np.abs(f) > 2 * search_hz)]
    if floor.size == 0:
        floor = psd[wide]
    med = float(np.median(floor))
    if med <= 0:
        return np.inf
    return float(10.0 * np.log10(float(np.max(psd[near])) / med))


def carrier_gain(iq: np.ndarray, fs: float, f_nominal_hz: float,
                 gain_fs: float = DEFAULT_GAIN_FS) -> tuple[np.ndarray, float]:
    """Extract a carrier's complex gain process ``g(t)`` from baseband IQ.

    Mixes down by ``f_nominal_hz`` — the frequency the carrier *should* be at,
    given the receiver's dial and the station's published frequency — then
    low-passes and decimates to ``gain_fs``. What survives is the path's
    complex gain, carrying its own residual rotation: with a GPS-disciplined
    receiver and an atomic-referenced transmitter, that residual **is** the
    Doppler (PRD §4), which is why the mix frequency must be nominal rather
    than measured.

    Returns ``(g, dt_s)`` with ``dt_s = 1/gain_fs``, ready for
    :mod:`modem.doppler`'s estimators.
    """
    x = np.asarray(iq, dtype=complex)
    if x.ndim != 1:
        raise ValueError("iq must be one-dimensional complex baseband")
    if not (fs > 0 and gain_fs > 0):
        raise ValueError("fs and gain_fs must be positive")
    if gain_fs > fs:
        raise ValueError(f"gain_fs {gain_fs} exceeds the input rate {fs}")

    t = np.arange(len(x)) / fs
    mixed = x * np.exp(-2j * np.pi * f_nominal_hz * t)
    ratio = Fraction(gain_fs / fs).limit_denominator(10_000)
    # resample_poly's own FIR is the anti-alias filter; a rate change this large
    # would otherwise fold the whole band onto the gain process.
    g = resample_poly(mixed, ratio.numerator, ratio.denominator)
    # The achieved rate is fs*num/den, which the rational approximation may place
    # a hair off the requested gain_fs; dt_s must describe what was produced, not
    # what was asked for, or every estimate downstream is scaled by the error.
    return np.asarray(g, dtype=complex), float(ratio.denominator / (fs * ratio.numerator))


def rician_k(g: np.ndarray, noise_var: float = 0.0) -> float | None:
    """Rician K (linear power ratio) of a complex gain process, by moments.

    With ``gamma = E[|g|^4] / E[|g|^2]^2``, a Rician envelope satisfies
    ``gamma = (K^2 + 4K + 2)/(K + 1)^2``, which inverts in closed form to

        K = sqrt(2 - gamma) / (1 - sqrt(2 - gamma)).

    ``gamma = 2`` is Rayleigh (K = 0, no specular component — diffuse
    scattering); ``gamma -> 1`` is a pure unfaded tone (K -> infinity). A path
    with one dominant ray over scatter sits in between, and the number says
    how dominant.

    Additive noise inflates both moments and biases K **downward** — a noisy
    record looks more Rayleigh than it is. Pass ``noise_var`` (per-sample
    complex noise power, e.g. measured off-carrier) to remove that bias.

    **Measured bias, and the floor it implies.** The estimator is one-sided, so
    estimation noise on a genuinely Rayleigh path can only push K upward. On
    ``channel_sim.watterson.gaussian_doppler_process`` with no specular
    component (6 seeds per point): K reads up to 0.46 at ~400 independent fades
    (spread 1 Hz over 400 s) and still up to 0.13 at ~20 000 (spread 10 Hz over
    2000 s). So **read K below ~0.5 as Rayleigh**, not as a weak dominant ray;
    a real specular component worth calling one sits at K >= 1 (0 dB), where
    the ray carries as much power as the whole diffuse part.

    Returns ``None`` when the moments fall outside the Rician family, which
    happens with too few samples or an over-large noise correction — unknown,
    not a clamped edge value.
    """
    x = np.asarray(g, dtype=complex)
    if x.size < 2 or not np.all(np.isfinite(x)):
        return None
    p = np.abs(x) ** 2
    m2 = float(np.mean(p)) - noise_var
    if m2 <= 0:
        return None
    # E[|g|^4] with the noise cross-term removed: for independent complex
    # Gaussian noise, E[|g+n|^4] = E[|g|^4] + 4*E[|g|^2]*noise_var + 2*noise_var^2.
    m4 = float(np.mean(p**2)) - 4.0 * m2 * noise_var - 2.0 * noise_var**2
    if m4 <= 0:
        return None
    gamma = m4 / (m2 * m2)
    # gamma >= 1 always (Jensen), so the only edge to handle is the Rayleigh one at
    # gamma = 2. Estimation noise straddles it on any finite record, and refusing to
    # answer there would make an ordinary diffuse path read as unmeasurable about half
    # the time. Past the edge there is simply no specular component to find: K = 0.
    if gamma >= 2.0:
        return 0.0
    u = np.sqrt(2.0 - gamma)
    if u >= 1.0:
        return None  # gamma <= 1: outside the family entirely, K unbounded
    return float(u / (1.0 - u))


def spread_precision(independent_fades: float) -> tuple[float, float] | None:
    """Multiplicative p10-p90 band on a spread estimate, given the fades behind it.

    The precision of a Doppler-spread estimate is set by how many *independent
    fades* the record contained — duration divided by coherence time — not by
    how many seconds or samples it holds. A fast-fading path gives a good
    estimate from a short capture; a quiet one does not, however long you watch.

    Measured against a known 1.0 Hz process, 60 realisations per point
    (`modem/tests/test_carrier_channel.py`):

        fades      median      p10-p90
            5       0.915    0.148-1.255
           10       0.971    0.693-1.130
           20       0.963    0.797-1.092
           50       0.993    0.911-1.061
          200       1.001    0.951-1.037

    So the estimator is median-unbiased from about ten fades up and the whole
    problem is scatter: below five fades it can return 0.0 for a genuinely
    fading path. Confirmed on a real capture — a 180 s record reading 0.154 Hz,
    cut into 10 s windows, produced estimates from 0.000 to 0.467 Hz.

    Returns ``(lo_factor, hi_factor)`` to multiply an estimate by, or ``None``
    below the floor where no useful band can be quoted.
    """
    if independent_fades is None or independent_fades < 5:
        return None
    for n, lo, hi in ((200, 0.95, 1.04), (100, 0.92, 1.06), (50, 0.91, 1.06),
                      (20, 0.80, 1.09), (10, 0.69, 1.13), (5, 0.15, 1.26)):
        if independent_fades >= n:
            return (lo, hi)
    return None


def shift_standard_error_hz(doppler_spread_hz: float,
                            independent_fades: float) -> float | None:
    """Standard error of a Doppler *shift* estimate, in Hz.

    Measured, not derived: against known 0.3 Hz shifts, 50 realisations per
    point, across spreads of 0.5/1.0/2.0 Hz and 10/30/100/300 fades, the scatter
    of :func:`modem.doppler.estimate_doppler_shift_hz` tracks

        SE ~= 0.35 * spread / sqrt(fades)

    with the coefficient staying inside 0.28-0.39 over that whole grid. The form
    is the intuitive one — a wider spectrum localises its own centre less well,
    and averaging over more independent fades helps as sqrt(n) — and the
    coefficient is what the measurement supplies.

    This is what decides whether a per-path shift is distinguishable from the
    zero that every `channel_sim` profile assumes.
    """
    if (doppler_spread_hz is None or independent_fades is None
            or doppler_spread_hz <= 0 or independent_fades <= 0):
        return None
    return float(0.35 * doppler_spread_hz / np.sqrt(independent_fades))


# The estimator's own window-to-window scatter on a channel that is NOT moving,
# as a ratio between quantiles of repeated estimates. Measured against a known
# 1.0 Hz process, 120 realisations per point. Any window-ratio from real data has
# to be set against the matching row here before it means anything.
_SPREAD_NOISE_RATIO = {
    #  fades: (p75/p25, p90/p10)
    10:  (1.293, 1.726),
    20:  (1.152, 1.351),
    50:  (1.096, 1.207),
    100: (1.067, 1.151),
    200: (1.042, 1.091),
}


def spread_noise_ratio(independent_fades: float, quantile: str = "iqr") -> float | None:
    """Ratio between quantiles of repeated spread estimates on a *static* channel.

    ``quantile``: ``"iqr"`` for p75/p25, ``"p10p90"`` for p90/p10. The first is
    insensitive to dropouts and is the one to use on real captures, where a
    window in which the carrier fades out returns an estimate near zero and
    drags any tail statistic with it.
    """
    if independent_fades is None or independent_fades <= 0:
        return None
    idx = 0 if quantile == "iqr" else 1
    best = None
    for n, pair in sorted(_SPREAD_NOISE_RATIO.items()):
        if independent_fades >= n:
            best = pair[idx]
    return best if best is not None else _SPREAD_NOISE_RATIO[10][idx]


# How much of the gain-process bandwidth a credible spread must leave unused.
# A Gaussian of 2-sigma width fd is essentially over by +/-2.5*fd, so requiring
# +/-5*fd to fit inside the analysis band is generous even against the heavy
# tails this campaign measured (4-8x a width-matched Gaussian control). It is a
# resolution criterion, not a tuned threshold.
SPREAD_RESOLUTION_MARGIN = 5.0


def max_resolvable_spread_hz(gain_fs_hz: float,
                             margin: float = SPREAD_RESOLUTION_MARGIN) -> float:
    """Widest Doppler spread a gain process at ``gain_fs_hz`` can actually resolve.

    ``gain_fs / (2*margin)`` — 20 Hz at the default 200 Hz gain rate. A record
    reporting more than this has not measured a wide channel; it has reported a
    width comparable to the window it was measured through.

    **This is a real limit of the passive method, not a formality.** Measuring a
    CCIR `disturbed` path (30 Hz) needs a gain rate of at least 300 Hz, and
    `DEFAULT_GAIN_FS` is 200. Widening it is not free: the gain process then
    integrates proportionally more noise, and on WWV/WWVH it would fold the
    100 Hz subcarrier's sidebands into the fading (see `DEFAULT_GAIN_FS`).
    """
    if gain_fs_hz <= 0 or margin <= 0:
        raise ValueError("gain_fs_hz and margin must be positive")
    return gain_fs_hz / (2.0 * margin)


def spread_is_resolvable(doppler_spread_hz: float | None, gain_fs_hz: float,
                         margin: float = SPREAD_RESOLUTION_MARGIN) -> bool:
    """Did the analysis band resolve this spread, or is the number the band itself?

    **The control this exists for, and what it is not.** Every other gate here
    asks whether the carrier is *strong* — presence over the noise floor, enough
    independent fades, a plausible shift. None asks whether the reported width
    was resolvable at all. An empty channel still yields a gain process, that
    process is white, and white noise decorrelates in one sample, so the spread
    estimator returns a number from a record containing no signal. Two captures
    in the 24 h corpus did exactly that, reporting 27.9 Hz and 34.7 Hz while
    sitting flat at the receiver's own noise floor for all 300 s — and both
    passed the 20 dB presence gate.

    Driven from synthetic ground truth
    (`docs/bench_results/sounding_campaign_2026-09-18.md` §"The ninth"), the
    failure is a cliff and not a slope: the spread estimator is **exact down to
    -15 dB gain SNR**, unmoved by added white noise, because noise contributes a
    delta at lag zero while the fit reads the decay over nonzero lags. It
    shatters between -15 and -20 dB, and on pure noise returns **0-92 Hz**
    (median 10.2 over 60 realisations at 200 Hz / 300 s) depending on nothing but
    which realisation it saw.

    That instability is why this gate keys on **resolvability rather than signal
    quality**. A noise-limited answer is not a fixed value to threshold against,
    but it is always far wider than a real HF path, so it fails to fit inside the
    band that produced it. Conversely a record whose spread *is* resolvable is
    trustworthy even at low presence, which the -15 dB result says directly.

    Approaches tried and rejected before this one, recorded so they are not
    retried: envelope cv (rejects genuine Rician paths, admits the bad records),
    spectral concentration inside +/-fd (depends on the very fd under suspicion,
    and conflicts with the campaign's own non-Gaussian finding), concentration
    scored as a multiple of the white-noise fraction (depends on fd/band, so one
    threshold means different things at different spreads), and spectral
    flatness (a continuum with no gap, and the real bad records score below the
    synthetic cliff because receiver passband shape is not white).

    ``None`` — an unknown spread — is not resolvable.
    """
    if doppler_spread_hz is None or not np.isfinite(doppler_spread_hz):
        return False
    return bool(doppler_spread_hz <= max_resolvable_spread_hz(gain_fs_hz, margin))


def coherence_time_s(doppler_spread_hz: float, level: float = 0.5) -> float | None:
    """Lag at which ``|R(tau)|`` falls to ``level``, for a Gaussian spectrum.

    Inverts the closed form the spread estimator fits
    (`modem.doppler`): ``|R(tau)| = exp(-2*pi^2*sigma_f^2*tau^2)`` with
    ``sigma_f = doppler_spread_hz/2``, so

        tau = sqrt(-ln(level) / (2*pi^2*sigma_f^2)).

    This is what sets whether a channel estimate is still valid a frame later,
    and therefore which rungs a path can carry (`modem.doppler` module
    docstring). ``None`` for a static channel, whose coherence time is
    unbounded rather than zero.
    """
    if not np.isfinite(doppler_spread_hz) or doppler_spread_hz <= 0:
        return None
    if not (0.0 < level < 1.0):
        raise ValueError("level must lie in (0, 1)")
    sigma_f = doppler_spread_hz / 2.0
    return float(np.sqrt(-np.log(level) / (2.0 * np.pi**2 * sigma_f**2)))


def within_capture_stationarity(g: np.ndarray, dt_s: float,
                                fades_per_window: float = 20.0,
                                min_windows: int = 3) -> dict:
    """Does the channel hold still *inside* one capture? Or is it too short to say?

    Watterson's own paper claims validity only while conditions are stationary.
    This tests that directly: split the gain process into windows, estimate the
    spread in each, and report how far the estimates travel.

    **The window is sized in independent fades, not seconds, and that is the
    whole difficulty.** A ratio between windowed estimates is only evidence of a
    changing channel if each window could measure its own spread — and
    :func:`spread_precision` shows that at five fades the p10-p90 band already
    spans 8.5x, so short windows manufacture a ratio out of nothing. A first
    version of this function used fixed 4 s windows and duly reported a "4.1x"
    change on a quiet mid-latitude path whose windows held less than one fade
    each. That number was entirely estimator scatter.

    So: the window is ``fades_per_window / spread`` long, and the function
    returns ``ratio: None`` unless the record holds ``min_windows`` of them. A
    record too short to answer says so rather than answering wrongly.

    ``expected_noise_ratio`` is what the estimator alone would produce at this
    window size; a measured ratio must clear it to mean anything.
    """
    whole = estimate_doppler_spread_hz(g, dt_s)
    out = {"windows": [], "ratio": None, "window_s": None,
           "expected_noise_ratio": None, "spread_hz": whole,
           "ratio_p90_p10": None, "ratio_max_min": None, "n_failed_windows": None,
           "ratio_iqr": None, "expected_noise_iqr": None}
    if whole is None or whole <= 0:
        return out
    window_s = fades_per_window / whole
    n = int(round(window_s / dt_s))
    out["window_s"] = window_s
    out["expected_noise_ratio"] = spread_noise_ratio(fades_per_window, "p10p90")
    out["expected_noise_iqr"] = spread_noise_ratio(fades_per_window, "iqr")
    if n < 8 or g.size < min_windows * n:
        return out                      # too short to split: unknown, not "stable"
    vals = []
    for i in range(0, g.size - n + 1, n):
        v = estimate_doppler_spread_hz(g[i:i + n], dt_s)
        if v is not None and v > 0:
            vals.append(float(v))
    out["windows"] = vals
    if len(vals) < min_windows:
        return out
    # A ROBUST ratio, and the reason for it. On a 400 s auroral capture the
    # windows sat steadily at 1.6-2.5 Hz apart from a handful reading ~0.01 —
    # deep fades where the carrier drops into the noise and the estimate simply
    # fails. max/min turned that into "269x", which would have read as a
    # spectacular non-stationarity. The p90/p10 ratio describes the bulk, and is
    # directly comparable with spread_precision's own p10-p90 band, so the
    # measured spread of window estimates can be set against what the estimator
    # produces on a channel that is not moving at all.
    arr = np.sort(np.asarray(vals, dtype=float))
    lo_q = float(np.percentile(arr, 10))
    hi_q = float(np.percentile(arr, 90))
    q25, q75 = float(np.percentile(arr, 25)), float(np.percentile(arr, 75))
    out["ratio_iqr"] = (q75 / q25) if q25 > 0 else None
    out["ratio"] = out["ratio_iqr"]      # the robust one is the headline
    out["ratio_p90_p10"] = (hi_q / lo_q) if lo_q > 0 else None
    out["ratio_max_min"] = float(arr[-1] / arr[0]) if arr[0] > 0 else None
    out["n_failed_windows"] = int(np.sum(arr < 0.05 * float(np.median(arr))))
    return out


def doppler_modes(g: np.ndarray, dt_s: float, max_modes: int = 4,
                  floor_db: float = 6.0, min_averages: int = 8,
                  min_dip_db: float = 3.0) -> list[tuple[float, float]]:
    """Distinct peaks in the Doppler spectrum: ``[(hz, relative_dB), ...]``.

    **The row that actually threatens Fractor.** A single bulk Doppler shift is
    harmless — the receiver's own CFO tracking removes it. What cannot be
    removed is two propagation paths arriving with *different* shifts, because
    `DopplerTracker` estimates one offset and no single correction fits both
    (`docs/reference/prd_channel_sounding.md` §1). Every shipped `channel_sim`
    profile sets the per-tap shift to zero, so nothing here has been run against
    that channel.

    **Averaged periodograms, and a control that had to be run.** A single
    periodogram has about 100% variance per bin, so it grows peaks out of noise.
    A first version of this function used one, and on a *known single-mode*
    Gaussian channel it reported a median of four modes at the spread and
    duration of a real equatorial capture — separations of 0.38-0.56 Hz, all
    invented. Welch averaging over ``min_averages`` independent segments is what
    makes a peak mean something, and the price is resolution: segments are
    ``duration / min_averages`` long, so modes closer than about
    ``min_averages / duration`` cannot be separated at all.

    Returns ``[]`` when the record cannot supply the averages — unknown, not
    "one mode". Testing for multiple modes needs a long capture, and that is a
    statement about the measurement rather than about the ionosphere.
    """
    x = np.asarray(g, dtype=complex)
    if x.size < 64 * min_averages or not np.all(np.isfinite(x)):
        return []
    # Segment length is held near a fixed span rather than a fixed fraction of the
    # record, so resolution and per-bin variance do not drift with duration. Left
    # to scale, a 300 s record got finer resolution, more independent bins, and
    # duly split a known single mode four ways.
    target_seg = max(1, int(round(SEGMENT_SPAN_S / dt_s)))
    n_avg = max(min_averages, x.size // target_seg)
    seg = x.size // n_avg
    min_averages = n_avg
    n = int(2 ** np.ceil(np.log2(seg)))
    w = np.hanning(seg)
    acc = np.zeros(n)
    for i in range(min_averages):
        chunk = x[i * seg:(i + 1) * seg]
        acc += np.abs(np.fft.fftshift(np.fft.fft(chunk * w, n))) ** 2
    psd = acc / min_averages
    freqs = np.fft.fftshift(np.fft.fftfreq(n, dt_s))
    if psd.max() <= 0:
        return []
    found = []
    for i in range(1, psd.size - 1):
        if psd[i] > psd[i - 1] and psd[i] >= psd[i + 1]:
            rel = 10.0 * np.log10(max(psd[i], 1e-30) / psd.max())
            if rel >= -floor_db:
                found.append((float(freqs[i]), float(rel)))
    found.sort(key=lambda t: -t[1])
    res = 1.0 / (seg * dt_s)            # resolution of one averaged segment
    db = 10.0 * np.log10(np.maximum(psd, 1e-30) / psd.max())

    def separated(hz_a: float, hz_b: float, rel: float) -> bool:
        """Is there a real trough between these two peaks, or one broad mode?

        Prominence, not just distance. Without it a single wide spectrum
        fragments into several "modes" at its noisy top — the control showed a
        known single-mode channel splitting into four.
        """
        i, j = np.searchsorted(freqs, min(hz_a, hz_b)), np.searchsorted(freqs, max(hz_a, hz_b))
        if j <= i + 1:
            return False
        return float(db[i:j].min()) <= rel - min_dip_db

    kept: list[tuple[float, float]] = []
    for hz, rel in found:
        if all(abs(hz - h) > 2 * res and separated(hz, h, rel) for h, _r in kept):
            kept.append((hz, rel))
        if len(kept) >= max_modes:
            break
    return kept


# What a GENUINELY Gaussian Doppler spectrum scores on the residual below, as a
# function of its own width. Not zero, and not flat: a wider spectrum is less
# well resolved by a fixed analysis band, so the control has to be matched in
# sigma before any real residual means anything. Measured on
# `channel_sim.watterson.gaussian_doppler_process`, 400 s records, 80 averages,
# 8 seeds per point.
_GAUSSIAN_RESIDUAL_CONTROL = {
    #  sigma_hz: median residual of a true Gaussian process
    0.18: 0.007,
    0.25: 0.013,
    0.40: 0.023,
    0.65: 0.028,
    0.92: 0.039,
    1.20: 0.051,
}


def gaussian_residual_control(sigma_hz: float) -> float | None:
    """Residual a true Gaussian spectrum of this width would score.

    Interpolated between the measured points; clamped at the ends. A measured
    residual is only evidence of a non-Gaussian spectrum in RATIO to this.
    """
    if sigma_hz is None or sigma_hz <= 0:
        return None
    pts = sorted(_GAUSSIAN_RESIDUAL_CONTROL.items())
    if sigma_hz <= pts[0][0]:
        return pts[0][1]
    if sigma_hz >= pts[-1][0]:
        return pts[-1][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= sigma_hz <= x1:
            t = (sigma_hz - x0) / (x1 - x0)
            return float(y0 + t * (y1 - y0))
    return None


def gaussian_shape_residual(g: np.ndarray, dt_s: float, band_hz: float | None = None,
                            min_averages: int = 8) -> dict:
    """How far the Doppler spectrum departs from the Gaussian shape Watterson assumes.

    **A named assumption of the model, tested directly.** `channel_sim.watterson`
    gives every tap a Gaussian-shaped Doppler power spectrum — it is in the
    module's first paragraph and in the closed form the spread estimator fits.
    Nothing in this repo had ever checked it against a real path.

    Method: Welch-average the gain process's periodogram, normalise, fit the
    Gaussian implied by the spectrum's own centroid and second moment, and
    return the RMS residual. A control is mandatory, because the residual of a
    *genuinely* Gaussian process is not zero at finite averaging — measured at
    0.044 (range 0.026-0.080, 8 seeds) for an 80-average record. The first real
    auroral capture returned **0.230**, three to nine times that.

    **Which departure this is.** A poor Gaussian fit could mean either a
    non-Gaussian *diffuse* spectrum or a **specular line**, which Watterson's
    Rayleigh taps have no term for. The two are separable by whether the
    residual tracks Rician K, and it does not: across 27 real captures the
    correlation is +0.22, and the fifteen with K = 0.00 — no detectable dominant
    ray at all — still score 2.1-7.5x their control, median 5.6. The Rician ones
    sit slightly higher (median 7.2), consistent with a line adding to the
    departure rather than causing it. So the diffuse spectrum itself is not
    Gaussian.

    Returns ``{residual, ratio, control, centroid_hz, sigma_hz, n_averages}``;
    ``residual`` is ``None`` when the record cannot supply the averages, and
    ``ratio`` is the only number that should be quoted.
    """
    x = np.asarray(g, dtype=complex)
    out = {"residual": None, "centroid_hz": None, "sigma_hz": None, "n_averages": 0,
           "control": None, "ratio": None}
    if x.size < 64 * min_averages or not np.all(np.isfinite(x)):
        return out
    seg = max(64, int(round(SEGMENT_SPAN_S / dt_s)))
    if x.size < seg * min_averages:
        seg = x.size // min_averages
    n = int(2 ** np.ceil(np.log2(seg)))
    w = np.hanning(seg)
    acc = np.zeros(n)
    k = 0
    for i in range(0, x.size - seg + 1, seg):
        acc += np.abs(np.fft.fftshift(np.fft.fft(x[i:i + seg] * w, n))) ** 2
        k += 1
    if k < min_averages:
        return out
    psd = acc / k
    freqs = np.fft.fftshift(np.fft.fftfreq(n, dt_s))
    if band_hz is None:
        band_hz = 0.5 / dt_s * 0.06        # a narrow slice around the carrier
    m = np.abs(freqs) <= band_hz
    f2, p2 = freqs[m], psd[m]
    if p2.size < 16 or p2.max() <= 0:
        return out
    p2 = p2 / p2.max()
    centroid = float(np.sum(f2 * p2) / np.sum(p2))
    var = float(np.sum((f2 - centroid) ** 2 * p2) / np.sum(p2))
    if var <= 0:
        return out
    model = np.exp(-((f2 - centroid) ** 2) / (2 * var))
    model /= model.max()
    sigma = float(np.sqrt(var))
    resid = float(np.sqrt(np.mean((p2 - model) ** 2)))
    control = gaussian_residual_control(sigma)
    out.update(residual=resid, centroid_hz=centroid, sigma_hz=sigma, n_averages=k,
               control=control,
               ratio=(resid / control) if control else None)
    return out


def correlation_vs_gaussian(g: np.ndarray, dt_s: float,
                            fractions: tuple[float, ...] = (0.25, 0.5, 1.0)) -> dict:
    """Measured ``|R(tau)|`` over the Gaussian model's prediction, at lags that matter.

    The operational form of the non-Gaussian finding. `gaussian_shape_residual`
    says the Doppler spectrum is the wrong *shape*; this says what that costs a
    receiver, because the lag-domain correlation is what decides whether a
    channel estimate is still valid a pilot later.

    Lags are expressed in coherence times, so paths of different speed are
    comparable. The prediction is the closed form the whole repo uses,
    ``exp(-2*pi^2*sigma_f^2*tau^2)``, with ``sigma_f`` from the same fit the
    station's own estimator performs.

    **Not circular, and the control is what shows it.** Feeding a genuinely
    Gaussian process through this same pipeline — sigma from the same fit —
    returns 0.99-1.01 at every lag, across spreads 0.06-2.0 Hz (10 seeds per
    point, 400 s records). Real captures return a median of 0.85 / 0.78 / 0.84
    at 0.25 / 0.5 / 1.0 coherence times, over 32 records: the channel
    decorrelates FASTER than the model of the same fitted width. At half a
    coherence time the model says 0.84 and the measurement says about 0.66.

    Returns ``{fractions, ratios, measured, predicted}``; ratios are ``None``
    where the record is too short for that lag.
    """
    x = np.asarray(g, dtype=complex)
    out = {"fractions": fractions, "ratios": [], "measured": [], "predicted": []}
    fd = estimate_doppler_spread_hz(x, dt_s)
    if not fd or fd <= 0 or x.size < 16:
        out["ratios"] = [None] * len(fractions)
        return out
    sigma = fd / 2.0
    tc = coherence_time_s(fd)
    power = float(np.mean(np.abs(x) ** 2))
    for frac in fractions:
        tau = frac * tc
        m = int(round(tau / dt_s))
        if m < 1 or m >= x.size // 2 or power <= 0:
            out["ratios"].append(None)
            out["measured"].append(None)
            out["predicted"].append(None)
            continue
        meas = float(np.abs(np.mean(np.conj(x[:-m]) * x[m:])) / power)
        pred = float(np.exp(-2 * np.pi ** 2 * sigma ** 2 * tau ** 2))
        out["measured"].append(meas)
        out["predicted"].append(pred)
        out["ratios"].append(meas / pred if pred > 0 else None)
    return out


def measure_carrier_channel(iq: np.ndarray, fs: float, f_nominal_hz: float,
                            gain_fs: float = DEFAULT_GAIN_FS,
                            noise_var: float = 0.0) -> CarrierChannel:
    """One carrier record in, one path characterisation out (PRD §5.1)."""
    g, dt_s = carrier_gain(iq, fs, f_nominal_hz, gain_fs=gain_fs)
    spread = estimate_doppler_spread_hz(g, dt_s)
    k = rician_k(g, noise_var=noise_var)
    return CarrierChannel(
        doppler_shift_hz=estimate_doppler_shift_hz(g, dt_s),
        doppler_spread_hz=spread,
        rician_k_db=None if k is None else float(10.0 * np.log10(k)) if k > 0 else -np.inf,
        coherence_time_s=None if spread is None else coherence_time_s(spread),
        gain_fs_hz=1.0 / dt_s,
        n_snapshots=int(g.size),
        duration_s=float(g.size * dt_s),
    )
