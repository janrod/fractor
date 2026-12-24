"""Doppler-spread estimation — the measurement that unlocks the good-channel rates.

The rate controller (`arq/rate_control.py`) splits fading into `slow` vs `fast`, but
within `slow` there is a further, throughput-relevant distinction the controller wants
to exploit: a *good* HF path (≈0.1 Hz Doppler, coherence time of seconds) tolerates the
lean framing and rate-3/5 puncturing that lift the coherent ceiling to ~4.3 kbps, while a
*moderate* path (≈0.5 Hz) does not — its sparse-pilot channel estimate goes stale and the
high rungs develop a fading-outage tail (docs/archive/floor_mode_rethink.md "Pushing the ceiling").
So the controller needs a **number**, the fading rate in Hz, not just a fast/slow flag.

Method — autocorrelation of the pilot-derived channel. The turbo receiver already
estimates the channel taps at each pilot cluster (`modem.turbo_qam._interp_channel`); those
snapshots are the channel sampled at the pilot spacing ``dt``. For a Gaussian Doppler
spectrum of 2σ width ``fd`` (the Watterson convention, `channel_sim.watterson`), a tap's
temporal autocorrelation is

    R(τ) = R(0)·exp(−2π²·σ_f²·τ²),   σ_f = fd/2,

a Gaussian in lag. Fitting ``ln|R(mτ)|`` against ``(mτ)²`` over lags ``m = 1..M`` (lag 0 is
excluded — white channel-estimation noise inflates only R(0), leaving the m ≥ 1 lags
unbiased) gives the decay ``α = 2π²σ_f²`` from the slope, hence

    fd = 2·σ_f = √(2α)/π.

Using the magnitude ``|R|`` makes the estimate immune to any bulk Doppler *shift* (a common
carrier rotation across snapshots), and averaging the autocorrelation across taps (weighted
by tap power) buys SNR on a multi-tap channel.

PARKED: :func:`estimate_doppler_shift_hz` — the companion that recovers the bulk
shift ``|R|`` discards — is an **instrument**, not a station capability. The
station has no use for it: acquisition already removes a bulk carrier offset, so
measuring one buys nothing on the deployed path. It exists for the passive
sounding leg (`modem.carrier_channel`,
`docs/reference/prd_channel_sounding.md` §5.1), where the question is whether a
real path's shift differs from the zero every `channel_sim` profile assumes.
Registered `parked` in `scripts/tests/reachability.py`. The spread estimator
above and :class:`DopplerTracker` are NOT parked — those are live on the station
path.
"""

from __future__ import annotations

from collections import deque

import numpy as np

__all__ = ["estimate_doppler_spread_hz", "estimate_doppler_shift_hz", "estimate_doppler_power_hz",
           "calibrate_power_doppler_hz", "POWER_CAL_TRUE_HZ", "POWER_CAL_ROWS",
           "DopplerTracker", "DOPPLER_MIN_SNAPSHOTS"]

# Snapshots the rolling tracker must hold before it will report a number. This is the
# ONE constant the measured leak below turns on: the K-sweep says the discriminator is
# estimator variance, which falls with K alone, so raising this to 1200 is the whole
# lever. Held at 300 pending the owner's tick — it costs 38-66 s of keyed receive
# before the aggressive rungs can unlock (63 s at rung 0, 66 s at rungs v4-1/1, 38 s at
# rung 3), against a 27% -> 0% leak at 0.30 Hz and 15% -> 0% at 0.25 Hz. It fails
# closed, so the price is latency-to-unlock, never a wrong unlock.
DOPPLER_MIN_SNAPSHOTS = 300


def estimate_doppler_spread_hz(
    snapshots: np.ndarray,
    dt_s: float,
    max_lag: int | None = None,
    min_lag_pairs: int = 4,
    corr_floor: float = 0.35,
) -> float | None:
    """Estimate the Gaussian Doppler 2σ spread (Hz) from channel snapshots.

    Parameters
    ----------
    snapshots:
        Channel taps sampled over time, shape ``(K, L)`` (``K`` time snapshots of ``L``
        taps) or ``(K,)`` for a single tap. Successive snapshots are ``dt_s`` apart.
    dt_s:
        Time between successive snapshots (s) — the pilot-cluster spacing.
    max_lag:
        Hard cap on the autocorrelation lag to fit (default ``K-min_lag_pairs``). The
        fit adapts *below* this: it walks lags outward and stops once the correlation
        has decayed to ``corr_floor`` of lag-1 (beyond that the taps are decorrelated
        and only estimation noise remains). This gives a long baseline on a slow path —
        needed to see the tiny decay of 0.1 Hz fading — and a short one on a fast path.
    min_lag_pairs:
        Minimum snapshot pairs a lag must average over, so a lag from too few products
        is dropped.
    corr_floor:
        Stop extending the fit once ``|R(mτ)|`` falls below this fraction of ``|R(τ)|``.

    Returns
    -------
    Estimated Doppler 2σ spread in Hz, or ``None`` when the input carries no usable
    evidence (too few snapshots, a bad ``dt_s``, non-finite taps, or an autocorrelation
    the fit cannot use). **Fail closed** (review 2026-08-29 T-1.10): absence of evidence
    is ``None`` ("unknown", which the rate controller reads as "assume moderate" and keeps
    the aggressive rungs *locked*), never ``0.0`` — that is reserved for a channel measured
    to be static, and would *unlock* those rungs. The function never returns NaN: a NaN
    would slip through the downstream ``fd > max_doppler_hz`` gate (``NaN > x`` is ``False``,
    opening the fast-fading gate on a channel we could not measure). ``0.0`` is returned only
    for a genuinely non-decaying (measured-static) autocorrelation.

    Estimator variance, and what it means for the 0.15 Hz gate
    ----------------------------------------------------------
    Measured on the P1 continuous Watterson generator, a single flat tap decimated
    to the good-rung pilot spacing (108 symbols = 45 ms), **60 seeds per cell**.
    ``P`` is P(reported estimate <= 0.15 Hz), i.e. the probability this path opens
    ``arq/rate_control.GOOD_DOPPLER_HZ`` and unlocks the aggressive rungs.

    | true fd | K=300 (13.5 s) | K=400 (18 s) | K=600 (27 s) | K=900 (40.5 s) | K=1200 (54 s) |
    |---------|----------------|--------------|--------------|----------------|---------------|
    | 0.10    | 0.057 / P 0.90 | 0.066 / 0.90 | 0.075 / 0.92 | 0.083 / 0.98   | 0.093 / 0.98  |
    | 0.15    | 0.099 / 0.73   | 0.112 / 0.65 | 0.124 / 0.57 | 0.123 / 0.68   | 0.136 / 0.62  |
    | 0.20    | 0.146 / 0.57   | 0.154 / 0.42 | 0.186 / 0.25 | 0.181 / 0.25   | 0.191 / 0.12  |
    | 0.25    | 0.196 / 0.30   | 0.193 / 0.30 | 0.218 / 0.15 | 0.234 / 0.08   | 0.239 / 0.00  |
    | 0.30    | 0.247 / 0.27   | 0.279 / 0.12 | 0.271 / 0.08 | 0.285 / 0.07   | 0.295 / 0.00  |
    | 0.50    | 0.435 / 0.07   | 0.464 / 0.07 | 0.477 / 0.00 | 0.499 / 0.00   | 0.490 / 0.00  |
    | 1.00    | 0.950 / 0.00   | 0.981 / 0.00 | 0.976 / 0.00 | 1.009 / 0.00   | 0.989 / 0.00  |

    Read the 0.30 Hz row at K = 300, the shipped ``DOPPLER_MIN_SNAPSHOTS``: **a
    0.30 Hz path — twice the gate — passes the 0.15 Hz gate 27% of the time**, and a
    0.20 Hz path passes 57%. The dominant term is observation-window variance, not
    a bias in ``R(m)``: 300 snapshots at 45 ms span 13.5 s, about 4 coherence times
    at 0.30 Hz, far too few realisations of the fade to fit a decay to. At K = 1200
    the residual low bias is <=10% and the leak is 0.00 at both 0.25 and 0.30 Hz.

    Two things this table rules out, recorded so they are not re-proposed. **A Rice
    bias subtraction** (removing a noise floor ``c/(K-m)`` from ``|R(m)|²`` before
    the log) made the leak *worse*, K=400 / fd=0.30: P 0.25 -> 0.38. And **a span
    rule** (reject when ``K*dt*fd_est`` is under some number of coherence times)
    does not separate the two classes: true 0.10 at K=1200 has span 5.0 where an
    accept is wanted, true 0.25 at K=600 has span 5.9 where a reject is wanted, and
    at the low end the rule would stop the tracker ever reporting below ~0.22 Hz —
    which would lock the good-channel rungs on every path, however calm.
    """
    h = np.asarray(snapshots, dtype=complex)
    if h.ndim == 1:
        h = h[:, None]
    K, L = h.shape
    if K < 4 or not np.isfinite(dt_s) or dt_s <= 0:
        return None
    # Any non-finite tap makes the whole record untrustworthy: the autocorrelation sums
    # across snapshots, so one NaN/inf propagates into every lag and then into the fit.
    # Unknown, not static — do not let it become 0.0 or NaN. (review T-1.10)
    if not np.all(np.isfinite(h)):
        return None

    # Per-tap power to weight the autocorrelation average toward the strong taps.
    tap_power = np.mean(np.abs(h) ** 2, axis=0)  # (L,)
    if not np.any(tap_power > 0):
        return None  # no signal at all -> unknown, not "static"
    wsum = np.sum(tap_power)

    def r(m: int) -> float:
        """Power-weighted autocorrelation magnitude at lag m (unbiased for m >= 1)."""
        acc = 0.0
        for l in range(L):
            acc += tap_power[l] * np.abs(np.mean(np.conj(h[:-m, l]) * h[m:, l]))
        return acc / wsum

    hi_cap = K - min_lag_pairs if max_lag is None else min(max_lag, K - min_lag_pairs)
    if hi_cap < 2:
        return None

    r1 = r(1)
    if r1 <= 0:
        return None
    lags, logmag = [1], [np.log(r1)]
    for m in range(2, hi_cap + 1):
        r_m = r(m)
        if r_m <= 0:
            break
        lags.append(m)
        logmag.append(np.log(r_m))
        if r_m < corr_floor * r1:  # decorrelated past here -> stop extending
            break

    if len(lags) < 2:
        return None

    # Fit ln|R(mτ)| = a − α·(mτ)²  (linear in x = (mτ)²); slope = −α, α = 2π²σ_f².
    x = (np.array(lags) * dt_s) ** 2
    y = np.array(logmag)
    A = np.vstack([np.ones_like(x), x]).T
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    alpha = -coef[1]
    if not np.isfinite(alpha):
        return None  # degenerate fit -> unknown, never NaN
    if alpha <= 0:
        return 0.0  # non-decaying (or rising) -> measured static
    sigma_f = np.sqrt(alpha / (2.0 * np.pi**2))
    fd = float(2.0 * sigma_f)  # 2σ width, the Watterson convention
    return fd if np.isfinite(fd) else None


def estimate_doppler_power_hz(
    bursts: list[np.ndarray],
    dt_s: float,
    min_lag_pairs: int = 8,
    corr_floor: float = 0.35,
    static_frac: float = 0.02,
    mean: str = "burst",
) -> float | None:
    """Doppler 2σ spread (Hz) from the autocovariance of the channel's POWER, pooled over bursts.

    For a Rayleigh tap with a Gaussian Doppler spectrum of 2σ width ``fd``, the power covariance is
    ``cov(|h(t)|², |h(t+τ)|²) = P²·|ρ(τ)|² = P²·exp(−4π²σ²τ²)``, so ``ln C(mτ)`` is linear in ``(mτ)²`` with slope
    ``−4π²σ²`` and ``fd = 2σ`` (the same Watterson convention as :func:`estimate_doppler_spread_hz`). ``|h|²`` carries
    no phase, so a carrier offset, a transmitter's drift during a key-down and slow phase noise cannot reach it: the
    estimator above reads a 0.05 Hz/s drift on a static channel as 0.38-0.41 Hz (`sim`), and this one reads 0.000.

    ``bursts``: one ``(K, L)`` snapshot array per decoded burst (frames of one key-down are contiguous in time; separate
    key-downs are never joined, so no lag spans a gap). Taps are combined power-weighted. ``mean="burst"`` (shipped)
    subtracts each burst's own mean; it reads high at low Doppler by an amount that depends on burst length (0.10 Hz
    read 0.13-0.22 Hz over 26.5-6.6 s bursts, `sim`), which the caller's calibration removes. ``mean="global"``
    subtracts one mean across bursts and halves that bias (0.108-0.120), but fired both falsifiers in the PRD (at
    K = 1200 it leaked 0.05 at 0.30 Hz against the complex estimator's 0.03, and one static, drifting path read
    4.4 Hz), so it is kept only as the measured alternative. Lag 0 is excluded (additive noise inflates only it). A channel whose
    power barely fluctuates (``C(1) <= static_frac·P²``) is measured static, ``0.0``; too little to fit is ``None``
    (unknown, which keeps the gated rungs locked), never NaN.

    Measured (`sim`, `prd_doppler_drift_2026-11-21.md`): at a threshold matched to unlock a 0.10 Hz path 85% of the
    time it leaks no more than the complex estimator in all eight no-drift cells (K = 300 / 1200, clean / 10 dB), and a
    0.10 Hz path with 0.05 Hz/s drift still unlocks 0.83-0.87 where the complex one unlocks 0.00-0.12. Not modelled
    in sim, and the open risk: a rig's AGC acting on the fades, which a power estimator sees and a phase one does not.
    """
    if not np.isfinite(dt_s) or dt_s <= 0:
        return None
    ps = []
    for b in bursts:
        h = np.asarray(b, dtype=complex)
        if h.ndim == 1:
            h = h[:, None]
        if h.ndim != 2 or h.shape[0] < 2 * min_lag_pairs or not np.all(np.isfinite(h)):
            continue
        w = np.mean(np.abs(h) ** 2, axis=0)
        if not np.any(w > 0):
            continue
        ps.append((np.abs(h) ** 2) @ (w / np.sum(w)))
    if not ps:
        return None
    mean_p = float(np.mean(np.concatenate(ps)))
    if not mean_p > 0:
        return None

    def c(m: int) -> float:
        num = den = 0.0
        for p in ps:
            n = p.size - m
            if n < min_lag_pairs:
                continue
            mu = float(np.mean(p)) if mean == "burst" else mean_p
            num += float(np.sum((p[:-m] - mu) * (p[m:] - mu)))
            den += n
        return num / den if den else 0.0

    c1 = c(1)
    # Static, or unmeasurable? On a static noisy path the lag-1 covariance is zero plus its estimation noise, about
    # C(0)/sqrt(pairs); a fixed fraction of P² is crossed by chance (~5% at K = 300 and 10 dB snapshot SNR) and the fit
    # of pure noise then read 4.4-4.7 Hz (`sim`, falsifier 2). So C(1) must also stand 4 standard errors above that.
    # Below it the path is static only if its power barely varies at all (a Rayleigh tap's variance is ~P²; a static
    # path's is the noise's, 0.21·P² at 10 dB); otherwise it is unknown, which keeps the gated rungs locked.
    c0 = sum(float(np.sum((p - (float(np.mean(p)) if mean == "burst" else mean_p)) ** 2)) for p in ps) \
        / sum(p.size for p in ps)
    pairs = sum(max(0, p.size - 1) for p in ps)
    if c1 <= max(static_frac * mean_p ** 2, 4.0 * c0 / np.sqrt(max(pairs, 1))):
        return 0.0 if c0 < 0.5 * mean_p ** 2 else None
    hi = max(p.size for p in ps) - min_lag_pairs
    lags, logc = [1], [np.log(c1)]
    for m in range(2, hi + 1):
        cm = c(m)
        if cm <= 0:
            break
        lags.append(m)
        logc.append(np.log(cm))
        if cm < corr_floor * c1:
            break
    if len(lags) < 2:
        return None
    x = (np.array(lags) * dt_s) ** 2
    A = np.vstack([np.ones_like(x), x]).T
    coef, *_ = np.linalg.lstsq(A, np.array(logc), rcond=None)
    alpha = -coef[1]
    if not np.isfinite(alpha):
        return None
    if alpha <= 0:
        return 0.0
    fd = float(2.0 * np.sqrt(alpha / (4.0 * np.pi ** 2)))
    return fd if np.isfinite(fd) else None



#: 2p's calibration (`sim`, 2026-11-21; `docs/reference/prd_doppler_drift_2026-11-21.md`): the median reading of
#: :func:`estimate_doppler_power_hz` (per-burst mean) by true 2σ spread and burst span, K = 1200 snapshots at the
#: 45 ms good-rung spacing, the K-sweep's continuous Watterson generator, 40 seeds a cell; the bias was the same at
#: 10 dB and with 0.10 Hz/s drift (scale run, same PRD). It reads high because each burst's own mean removes the slow
#: part of the fade, the more so the shorter the burst. :func:`calibrate_power_doppler_hz` inverts it so the gate
#: constants (0.15 Hz, the chain surface's 0.5 Hz) keep their physical meaning. Re-measure if the estimator changes.
POWER_CAL_TRUE_HZ = (0.05, 0.10, 0.15, 0.20, 0.30, 0.50, 0.70, 1.00, 1.50)
POWER_CAL_ROWS = (     # (burst span s, median readings for POWER_CAL_TRUE_HZ)
    (4.41, (0.2825, 0.3053, 0.3380, 0.3615, 0.4619, 0.6396, 0.8605, 1.1478, 1.6299)),
    (6.61, (0.1928, 0.2239, 0.2536, 0.2998, 0.3965, 0.6058, 0.8153, 1.1177, 1.6401)),
    (13.23, (0.1085, 0.1483, 0.2069, 0.2479, 0.3466, 0.5517, 0.7423, 1.0576, 1.4990)),
    (26.46, (0.0747, 0.1243, 0.1711, 0.2224, 0.3272, 0.5256, 0.7425, 1.0356, 1.5448)),
)


def calibrate_power_doppler_hz(raw_hz: float | None, span_s: float) -> float | None:
    """The physical 2σ spread for a raw :func:`estimate_doppler_power_hz` reading at a burst span (s).

    Each span's row is made monotone and inverted by linear interpolation; spans between rows interpolate the two
    inverted values in log span, outside the table they take the nearest row. Below a row's lowest reading the
    value scales down to 0 (0 stays 0, a measured static path); above its highest it scales by the top point's ratio.
    ``None`` stays ``None``."""
    if raw_hz is None or not np.isfinite(raw_hz):
        return None
    r = float(raw_hz)
    if r <= 0.0:
        return 0.0
    truth = np.asarray(POWER_CAL_TRUE_HZ)

    def invert(row) -> float:
        y = np.maximum.accumulate(np.asarray(row, dtype=float))
        if r <= y[0]:
            return float(truth[0] * r / y[0])
        if r >= y[-1]:
            return float(truth[-1] * r / y[-1])
        return float(np.interp(r, y, truth))

    spans = np.array([sp for sp, _ in POWER_CAL_ROWS])
    t = float(span_s) if np.isfinite(span_s) and span_s > 0 else float(spans[-2])
    if t <= spans[0]:
        return invert(POWER_CAL_ROWS[0][1])
    if t >= spans[-1]:
        return invert(POWER_CAL_ROWS[-1][1])
    j = int(np.searchsorted(spans, t))
    a, b = invert(POWER_CAL_ROWS[j - 1][1]), invert(POWER_CAL_ROWS[j][1])
    w = (np.log(t) - np.log(spans[j - 1])) / (np.log(spans[j]) - np.log(spans[j - 1]))
    return float(a + w * (b - a))


class DopplerTracker:
    """Rolling accumulator that turns per-frame channel snapshots into a Doppler estimate.

    A single frame carries too few pilot-cluster snapshots (~20) for a reliable Doppler
    estimate — the empirical autocorrelation of one short fading realization is
    high-variance. But Doppler varies slowly, and the link runs continuously, so the
    receiver accumulates snapshots across successive frames (the channel is continuous
    across them) and estimates over the whole buffer. Until it holds enough history the
    estimate is ``None`` — and the rate controller treats an unknown Doppler as "assume
    moderate", so under-accumulation only *delays* unlocking the good-channel rates, it
    never risks selecting them on a path that cannot hold them.

    ``update(snaps, dt_s)`` after each decoded frame (``snaps, dt_symbols`` come from
    :meth:`modem.turbo_qam.QAMTurboLink.channel_snapshots`, with ``dt_s = dt_symbols /
    baud``); ``estimate()`` returns the current Doppler 2σ spread in Hz, or ``None``.

    The estimate is the power autocovariance (:func:`estimate_doppler_power_hz`, per
    decoded burst, calibrated by burst span), default since 2026-11-22 (owner, 2p): the
    complex autocorrelation (:func:`estimate_doppler_spread_hz`) read a transmitter's
    key-down drift as fading, 0.15-1.55 Hz on static dummy-load paths where this one read
    0.000 Hz on the same recorded input (`RF-bench`, `doppler_power_f4b_2026-11-21.md`).
    The complex estimator stays for the channel-analysis tools; the tracker no longer
    uses it.

    How much history is enough is a measurement, not a guess, and for the complex
    estimator the number the tracker ships with did not close the gate: at ``DOPPLER_MIN_SNAPSHOTS = 300``
    (13.5 s at the good-rung pilot spacing) **a 0.30 Hz path reports <= 0.15 Hz 27%
    of the time**, so it unlocks rungs it cannot hold. The full K-sweep, its
    operating point, and the two fixes it rules out are in
    :func:`estimate_doppler_spread_hz`'s docstring. :attr:`n_snapshots` and
    :attr:`record_span_s` expose the evidence so a caller can see which row of that
    table it is standing on; neither changes any behaviour.
    """

    def __init__(self, min_snapshots: int = DOPPLER_MIN_SNAPSHOTS,
                 max_snapshots: int = 1200):
        self.min_snapshots = int(min_snapshots)
        self._buf: deque[np.ndarray] = deque()
        self._burst_of: deque[int] = deque()       # which decoded burst each buffered frame came from (2p)
        self._dt_of: deque[float] = deque()        # each buffered frame's own pilot spacing (4m)
        self._burst = 0
        self._dt_s: float | None = None
        self._count = 0
        self._max = int(max_snapshots)

    def new_burst(self) -> None:
        """Mark that the frames fed next come from another key-down (the power estimator never lags across one)."""
        self._burst += 1

    def update(self, snaps: np.ndarray, dt_s: float) -> None:
        """Append a frame's channel snapshots (``(K, L)``) sampled ``dt_s`` apart.

        Non-finite snapshot *rows* (a NaN/inf from an underdetermined LS solve on a short
        pilot run — see :meth:`modem.turbo_qam.QAMTurboLink.channel_snapshots`) are dropped
        before they enter the buffer: one NaN row poisons every autocorrelation lag and
        would flip the fast-fading gate open on a channel we could not measure (review
        2026-08-29 T-1.10). The tracker never accumulates the poison, so :meth:`estimate`
        can never return NaN.
        """
        snaps = np.asarray(snaps, dtype=complex)
        if snaps.ndim != 2 or snaps.shape[0] < 2 or not np.isfinite(dt_s) or dt_s <= 0:
            return
        # Keep only the finite rows; a partly-NaN frame still contributes its good snapshots.
        finite_rows = np.all(np.isfinite(snaps), axis=1)
        if not np.any(finite_rows):
            return
        snaps = snaps[finite_rows]
        if snaps.shape[0] < 2:
            return
        # Each frame keeps its own pilot spacing (4m, owner 2026-12-05). The power estimator never lags across a
        # key-down, so bursts of different spacings need not share one: a rate switch used to clear the buffer, and
        # after a switch to rung 11 one 6-frame burst gave 294 snapshots against the 300 minimum, so 76-77% of
        # decoding windows on `main` logged no Doppler and the gated rungs stayed locked (stack-sim, BACKLOG 4m).
        self._dt_s = dt_s
        self._buf.append(snaps)
        self._burst_of.append(self._burst)
        self._dt_of.append(float(dt_s))
        self._count += snaps.shape[0]
        while self._count > self._max and len(self._buf) > 1:
            self._count -= self._buf.popleft().shape[0]
            self._burst_of.popleft()
            self._dt_of.popleft()

    @property
    def n_snapshots(self) -> int:
        """Snapshots currently buffered — the ``K`` of the K-sweep table."""
        return int(self._count)

    @property
    def record_span_s(self) -> float | None:
        """Wall-clock span of the buffered record (s), or ``None`` before the first update.

        ``(K - 1)*dt_s``. Evidence for the caller, not a gate: span alone does not
        separate a correct low estimate from a leaking high one (see the table in
        :func:`estimate_doppler_spread_hz`), which is why nothing here rejects on it.
        """
        if self._dt_s is None or self._count < 1:
            return None
        return float((self._count - 1) * self._dt_s)

    def estimate(self) -> float | None:
        """Doppler 2σ spread (Hz) over the buffer, or ``None`` if too little history.

        Per pilot spacing (4m): the frames of each spacing form a group, and the most recent group holding
        ``min_snapshots`` is estimated at its own spacing, so a rate switch keeps the measurement its earlier bursts
        made. A buffer of one spacing is one group: the estimate is unchanged."""
        if self._dt_s is None or self._count < self.min_snapshots:
            return None
        groups: dict[float, dict] = {}
        for i, (snaps, b, dt) in enumerate(zip(self._buf, self._burst_of, self._dt_of)):
            g = groups.setdefault(round(dt, 12), {"dt": dt, "n": 0, "last": i, "bursts": [], "b": None})
            g["n"] += snaps.shape[0]; g["last"] = i
            if b != g["b"]:
                g["bursts"].append([]); g["b"] = b
            g["bursts"][-1].append(snaps)
        ok = [g for g in groups.values() if g["n"] >= self.min_snapshots]
        if not ok:
            return None
        g = max(ok, key=lambda x: x["last"])
        recs = [np.vstack(x) for x in g["bursts"]]
        raw = estimate_doppler_power_hz(recs, g["dt"])
        spans = [r.shape[0] * g["dt"] for r in recs]
        return calibrate_power_doppler_hz(raw, float(np.median(spans)))

    def reset(self) -> None:
        self._buf.clear(); self._burst_of.clear(); self._dt_of.clear(); self._count = 0; self._dt_s = None


def estimate_doppler_shift_hz(
    snapshots: np.ndarray,
    dt_s: float,
    max_lag: int | None = None,
    min_lag_pairs: int = 4,
    corr_floor: float = 0.35,
) -> float | None:
    """Estimate the bulk Doppler *shift* (Hz) of a fading process.

    The companion to :func:`estimate_doppler_spread_hz`, which takes ``|R|`` and
    is therefore immune to — that is, blind to — exactly this quantity. For a
    Gaussian Doppler spectrum of 2σ width ``fd`` centred at ``f_s``,

        R(τ) = R(0)·exp(j·2π·f_s·τ)·exp(−2π²·σ_f²·τ²),   σ_f = fd/2,

    so the magnitude carries the spread and the **phase carries the shift**,
    linear in lag. Fitting ``arg R(mτ)`` against ``mτ`` through the origin over
    lags ``m = 1..M`` gives ``2π·f_s`` from the slope.

    Why this matters here: `channel_sim` supports a per-tap
    ``doppler_shift_hz`` and every shipped profile sets it to **0**, so no
    result in this repo has ever exercised a path whose hops carry different
    shifts — while a real two-hop path can
    (`docs/reference/prd_channel_sounding.md` §1). This is the estimator that
    says whether that gap matters.

    Lag 0 is excluded for the same reason as in the sibling: additive white
    measurement noise lands entirely on ``R(0)``, leaving ``m ≥ 1`` unbiased.
    Working in the lag domain rather than taking the spectral centroid is what
    buys that — a first moment of the PSD would be pulled toward the band
    centre by any noise floor, silently.

    Unambiguous for ``|f_s| < 1/(2·dt_s)``; beyond that the per-lag rotation
    exceeds π and aliases, as any phase-difference estimator must.

    Parameters
    ----------
    snapshots:
        Channel taps sampled over time, shape ``(K, L)`` or ``(K,)`` — the same
        convention as :func:`estimate_doppler_spread_hz`.
    dt_s:
        Snapshot spacing, seconds.

    Returns
    -------
    The shift in Hz, or ``None`` when the record cannot support an estimate
    (too few snapshots, a non-finite tap, no power, or full decorrelation by
    lag 1). ``None`` means *unknown* and must never be read as 0.0.
    """
    h = np.asarray(snapshots, dtype=complex)
    if h.ndim == 1:
        h = h[:, None]
    K, L = h.shape
    if K < 4 or not np.isfinite(dt_s) or dt_s <= 0:
        return None
    if not np.all(np.isfinite(h)):
        return None

    tap_power = np.mean(np.abs(h) ** 2, axis=0)
    if not np.any(tap_power > 0):
        return None
    wsum = np.sum(tap_power)

    def r(m: int) -> complex:
        """Power-weighted complex autocorrelation at lag m (unbiased for m >= 1).

        Summed as complex, unlike the sibling's ``|.|`` per tap: the phase is
        the signal here. Taps sharing one bulk shift add coherently.
        """
        acc = 0j
        for l in range(L):
            acc += tap_power[l] * np.mean(np.conj(h[:-m, l]) * h[m:, l])
        return acc / wsum

    hi_cap = K - min_lag_pairs if max_lag is None else min(max_lag, K - min_lag_pairs)
    if hi_cap < 1:
        return None

    r1 = r(1)
    a1 = abs(r1)
    if a1 <= 0:
        return None
    lags, phases, weights = [1], [np.angle(r1)], [a1]
    for m in range(2, hi_cap + 1):
        r_m = r(m)
        a_m = abs(r_m)
        if a_m <= 0 or a_m < corr_floor * a1:
            break  # decorrelated past here -> the phase is noise
        lags.append(m)
        phases.append(np.angle(r_m))
        weights.append(a_m)

    # Unwrap along the lag axis before fitting: the per-lag rotation is below pi
    # by the ambiguity condition, but the accumulated rotation over M lags is not.
    tau = np.array(lags) * dt_s
    phi = np.unwrap(np.array(phases))
    w = np.array(weights)
    # Weighted least squares through the origin — R(0) is real and positive, so the
    # line has no intercept to fit, and spending a degree of freedom on one would let
    # noise at the short lags tilt the slope.
    denom = float(np.sum(w * tau * tau))
    if denom <= 0:
        return None
    slope = float(np.sum(w * tau * phi) / denom)
    f_s = slope / (2.0 * np.pi)
    return f_s if np.isfinite(f_s) else None
