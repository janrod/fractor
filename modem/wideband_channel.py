"""Measure a real HF path from our **own** transmitted frames — the active leg.

`docs/reference/prd_channel_sounding.md` §3 and §7.3. The passive leg
(:mod:`modem.carrier_channel`) rides a time station's carrier, and a carrier is
one tone: it carries fading and Doppler, and **structurally cannot carry delay
spread**. Delay resolution goes as 1/bandwidth, so one tone gives one tap.

Our own frames are 2400 Bd with a 0.35 root-raised-cosine, ~3.2 kHz occupied,
which resolves taps at the symbol spacing of **417 µs**. That is enough to
separate the 0.5 ms and 2 ms cases that decide whether the rate controller's
off-surface ceiling is protecting the link or costing up to 2x
(`docs/bench_results/measured_surface_2026-09-19.md`) — the question the passive
campaign raised and could not answer.

What this extracts, per PRD §7.3, from a recording of frames whose payload we
chose and therefore know:

* ``h(τ, t)`` — the time-varying channel, by block least squares against the
  known symbols.
* the power delay profile and **RMS delay spread**, against a measured
  single-path floor (below).
* **per-tap** Doppler spread and shift — what a carrier cannot give, because a
  carrier is a single unresolved tap. Two hops with different Doppler is the row
  that would break a single-CFO tracker.
* the **scattering function** ``S(τ, ν)``.

**The floor that stops this becoming another artifact.** The taps recovered here
are the *effective* discrete-time channel: transmit RRC ⊗ physical path ⊗ receive
RRC, sampled at the symbol rate. A raised cosine sampled at symbol spacing is a
Nyquist pulse, so a single path at perfect timing gives exactly one tap and zero
spread — but a path at a *fractional* delay does not, and neither does a
mistimed sample. Pulse shaping therefore manufactures apparent delay spread, and
a naive RMS over the taps would report it on a flat channel.
:func:`delay_spread_floor_s` measures that floor for this geometry rather than
assuming it, and :func:`measure_wideband_channel` reports it alongside every
estimate. Nine findings in the passive campaign died to controls like this one
(`docs/bench_results/sounding_campaign_2026-09-18.md`); this is the tenth
control, built before the first measurement rather than after.

The Doppler estimators are the station's own (:mod:`modem.doppler`), applied per
tap, so a disagreement between this and the bench is a disagreement about the
channel rather than about two people's arithmetic (CLAUDE.md, measurement
discipline). The resolvability guard from the passive leg applies unchanged:
a tap's spread is a measurement only while it fits inside the band that produced
it (:func:`modem.carrier_channel.spread_is_resolvable`).

PARKED: an **instrument**, not a station capability. Nothing on
`scripts/stations/station_v0_03.py`'s import closure calls it and nothing should
— the station decodes frames, it does not sound channels. Registered `parked` in
`scripts/tests/reachability.py` so its deadness is a recorded decision.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .carrier_channel import spread_is_resolvable
from .channel_est import estimate_channel_ls
from .doppler import estimate_doppler_shift_hz, estimate_doppler_spread_hz

__all__ = [
    "WidebandChannel",
    "align_known_signal",
    "delay_spread_floor_s",
    "estimate_h_tau_t",
    "measure_wideband_channel",
    "per_tap_doppler",
    "power_delay_profile",
    "rms_delay_spread_s",
    "scattering_function",
    "symbols_from_recording",
    "to_complex_baseband",
]

#: Symbols per least-squares window. The window must hold the channel still —
#: 64 symbols is **32.0 ms at the shipped 2000 Bd** (26.7 ms at the 2400 this
#: project ran until 2026-09-21), against a 0.19 s coherence time at the fastest
#: Doppler this campaign has measured (2.76 Hz) — while leaving enough equations
#: to condition an L-tap solve. The margin is 6x at 2000, so the narrowing did
#: not move this constant; only the arithmetic justifying it, which is restated
#: here so nobody re-derives it from the retired rate.
DEFAULT_WINDOW_SYMBOLS = 64

#: Hop between windows. 24 symbols samples ``h(τ, t)`` at **83.3 Hz at 2000 Bd**
#: (100 Hz at 2400), which by the resolvability rule measures Doppler to
#: **8.3 Hz** — still above everything the passive campaign saw (max 2.757 Hz),
#: though now below CCIR `disturbed` (30 Hz) rather than merely under it at 10.
#: A `disturbed` path was already out of reach at 2400 and remains so.
DEFAULT_HOP_SYMBOLS = 24

#: Taps below this fraction of the peak are treated as noise and excluded from
#: the delay-spread moment. Without a threshold the RMS is dominated by the
#: noise floor spread over every tap, which is a measurement of the receiver.
DEFAULT_TAP_THRESHOLD = 0.01        # -20 dB


@dataclass(frozen=True)
class WidebandChannel:
    """What one recorded burst says about the path that carried it.

    ``None`` in any scalar field means *unknown* — too short a record, too little
    signal, or a spread the analysis could not resolve — and must never be
    substituted with 0.0. This repo has shipped a fabricated 10.0 dB SNR onto the
    wire once (`CLAUDE.md`); an unknown that reads as a number is the same defect.
    """

    h: np.ndarray
    """``(n_windows, n_taps)`` complex — ``h(τ, t)``."""
    tap_delays_s: np.ndarray
    window_times_s: np.ndarray
    tap_power: np.ndarray
    """Mean ``|h|²`` per tap: the power delay profile."""
    rms_delay_spread_s: float | None
    delay_spread_floor_s: float
    """What this pulse shaping alone produces on a single path. Read every
    ``rms_delay_spread_s`` against it: at or below the floor, the measurement is
    'flat within our resolution', not 'flat'."""
    tap_doppler_spread_hz: np.ndarray
    """Per tap, Gaussian 2-sigma (the Watterson convention). NaN where the tap is
    below threshold or its spread was not resolvable."""
    tap_doppler_shift_hz: np.ndarray
    scattering: np.ndarray
    """``(n_taps, n_doppler)`` power — the scattering function ``S(τ, ν)``."""
    doppler_axis_hz: np.ndarray
    h_rate_hz: float
    """Rate at which ``h(τ, t)`` is sampled; bounds the Doppler that is
    measurable at all."""

    @property
    def differential_doppler_hz(self) -> float | None:
        """Largest shift difference between resolved taps, or ``None``.

        The row that would actually hurt: a bulk shift is removed by CFO
        tracking, but two hops arriving with *different* shifts fit no single
        correction. The passive leg found no evidence of it at 0.2 Hz resolution
        and could not have — one tone is one tap. This is the measurement that
        can.
        """
        good = self.tap_doppler_shift_hz[np.isfinite(self.tap_doppler_shift_hz)]
        return float(good.max() - good.min()) if good.size >= 2 else None


def estimate_h_tau_t(rx_symbols: np.ndarray, tx_symbols: np.ndarray,
                     n_taps: int, symbol_rate: float,
                     window_symbols: int = DEFAULT_WINDOW_SYMBOLS,
                     hop_symbols: int = DEFAULT_HOP_SYMBOLS,
                     ridge: float = 1e-3) -> tuple[np.ndarray, np.ndarray, float]:
    """Block least squares against known symbols -> ``h(τ, t)``.

    Returns ``(h, window_times_s, h_rate_hz)`` with ``h`` shaped
    ``(n_windows, n_taps)``.

    The payload is ours and therefore known end to end, which is what makes
    *every* symbol training rather than just a preamble — the reason an active
    sounding frame measures the channel continuously instead of at midambles
    (PRD §3). A small ridge is on by default: a short window of random data is
    not guaranteed well-conditioned, and a near-singular solve turns into
    enormous taps that look like delay spread.
    """
    rx = np.asarray(rx_symbols, dtype=complex)
    tx = np.asarray(tx_symbols, dtype=complex)
    if rx.ndim != 1 or tx.ndim != 1:
        raise ValueError("rx_symbols and tx_symbols must be one-dimensional")
    n = min(rx.size, tx.size)
    if n < window_symbols:
        raise ValueError(f"{n} symbols is shorter than one {window_symbols}-symbol window")
    if not (n_taps >= 1 and window_symbols > n_taps and hop_symbols >= 1):
        raise ValueError("need n_taps >= 1 and window_symbols > n_taps")
    if symbol_rate <= 0:
        raise ValueError("symbol_rate must be positive")

    starts = np.arange(0, n - window_symbols + 1, hop_symbols)
    h = np.empty((starts.size, n_taps), dtype=complex)
    for i, s in enumerate(starts):
        sl = slice(s, s + window_symbols)
        h[i, :] = estimate_channel_ls(rx[sl], tx[sl], n_taps, ridge=ridge)
    # Window centre, not its start: the estimate is a snapshot of the middle of
    # the region it was fitted over, and labelling it with the start would bias
    # every Doppler shift by half a window.
    times = (starts + window_symbols / 2.0) / symbol_rate
    return h, times, symbol_rate / hop_symbols


def power_delay_profile(h: np.ndarray) -> np.ndarray:
    """Mean ``|h|²`` per tap, averaged over time."""
    h = np.asarray(h)
    if h.ndim != 2:
        raise ValueError("h must be (n_windows, n_taps)")
    return np.nanmean(np.abs(h) ** 2, axis=0)


def rms_delay_spread_s(pdp: np.ndarray, tap_delays_s: np.ndarray,
                       threshold: float = DEFAULT_TAP_THRESHOLD) -> float | None:
    """RMS delay spread of a power delay profile, noise taps excluded.

    ``sqrt(Σ P(τ)(τ − τ̄)² / Σ P(τ))`` over taps above ``threshold`` of the peak.
    The threshold is not cosmetic: every tap carries the receiver's noise, and
    over a 12-tap window that noise alone produces a confident several-hundred-µs
    "delay spread" from a flat channel.

    ``None`` when fewer than two taps survive — one tap is a flat channel, whose
    spread is *below our resolution* rather than zero.
    """
    p = np.asarray(pdp, dtype=float)
    tau = np.asarray(tap_delays_s, dtype=float)
    if p.shape != tau.shape:
        raise ValueError("pdp and tap_delays_s must have the same shape")
    if not np.any(np.isfinite(p)) or np.nanmax(p) <= 0:
        return None
    keep = np.isfinite(p) & (p >= threshold * np.nanmax(p))
    if keep.sum() < 2:
        return None
    pk, tk = p[keep], tau[keep]
    mean_tau = float(np.sum(pk * tk) / np.sum(pk))
    var = float(np.sum(pk * (tk - mean_tau) ** 2) / np.sum(pk))
    return float(np.sqrt(max(var, 0.0)))


def delay_spread_floor_s(symbol_rate: float, n_taps: int,
                         rolloff: float = 0.35, span: int = 10,
                         threshold: float = DEFAULT_TAP_THRESHOLD,
                         n_offsets: int = 9) -> float:
    """Apparent RMS delay spread a **single path** produces, through this pulse shaping.

    The control this module's docstring promises. The recovered taps are the
    effective channel — transmit RRC ⊗ path ⊗ receive RRC, sampled at ``T`` — and
    a raised cosine is Nyquist, so a single path at *perfect* timing gives one
    tap and zero spread. A path at a fractional delay does not: its energy lands
    across several taps, and the moment computed over them is non-zero with no
    multipath present at all.

    Returned figure is the **worst case over sub-symbol offsets**, so it is a
    bound: an estimate at or below it means "flat within our resolution", never
    "flat". Computed from the raised-cosine pulse itself rather than simulated,
    so it costs nothing to call.

    The taps are sampled **either side of the pulse peak**, which is what least
    squares actually recovers: a path at fractional delay ``d`` puts ``rc((l−d)T)``
    into tap ``l``, and the pre-cursor taps are real. Sampling only from the peak
    forward truncates the pulse asymmetrically and *inflates* the floor — it read
    452 µs at 8 taps against 188 µs at 12, which is the signature of the
    truncation rather than of the pulse.
    """
    from .passband import root_raised_cosine

    if symbol_rate <= 0 or n_taps < 1:
        raise ValueError("symbol_rate must be positive and n_taps >= 1")
    sps = 16                                   # fine grid for the sub-symbol sweep
    rrc = root_raised_cosine(sps, span, rolloff)
    rc = np.convolve(rrc, rrc)                 # tx ⊗ rx = raised cosine
    peak = int(np.argmax(np.abs(rc)))
    tau = np.arange(n_taps) / symbol_rate
    # Put the path a couple of taps in, so pre-cursor taps exist to be sampled.
    n_pre = min(2, max(n_taps - 1, 0))
    worst = 0.0
    for k in range(n_offsets):
        frac = k / max(n_offsets - 1, 1)       # 0 .. 1 symbol of timing offset
        idx = peak + np.rint((np.arange(n_taps) - n_pre - frac) * sps).astype(int)
        p = np.zeros(n_taps)
        inside = (idx >= 0) & (idx < rc.size)
        p[inside] = np.abs(rc[idx[inside]]) ** 2
        got = rms_delay_spread_s(p, tau, threshold=threshold)
        if got is not None:
            worst = max(worst, got)
    return float(worst)


def scattering_function(h: np.ndarray, h_rate_hz: float,
                        nfft: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """``S(τ, ν)`` — Doppler power spectrum per delay tap.

    Returns ``(S, doppler_axis_hz)`` with ``S`` shaped ``(n_taps, nfft)``. The
    mean is **not** removed: a specular component sits at DC and is part of the
    scattering function, not a nuisance to subtract.
    """
    h = np.asarray(h)
    if h.ndim != 2:
        raise ValueError("h must be (n_windows, n_taps)")
    if h_rate_hz <= 0:
        raise ValueError("h_rate_hz must be positive")
    n = int(nfft or h.shape[0])
    win = np.hanning(h.shape[0])[:, None]
    spec = np.fft.fftshift(np.fft.fft(np.nan_to_num(h) * win, n=n, axis=0), axes=0)
    freqs = np.fft.fftshift(np.fft.fftfreq(n, 1.0 / h_rate_hz))
    return (np.abs(spec) ** 2).T, freqs


def per_tap_doppler(h: np.ndarray, h_rate_hz: float, pdp: np.ndarray | None = None,
                    threshold: float = DEFAULT_TAP_THRESHOLD
                    ) -> tuple[np.ndarray, np.ndarray]:
    """Doppler spread and shift for each tap, using the station's own estimators.

    Returns ``(spread_hz, shift_hz)``, NaN where the tap is below ``threshold``
    of the peak or where the spread was **not resolvable** through an
    ``h_rate_hz`` gain process. The resolvability rule is the passive leg's,
    unchanged: white noise decorrelates in one sample, so a tap that is mostly
    noise reports a spread comparable to the band that measured it, and that is
    not a measurement (`modem.carrier_channel.spread_is_resolvable`).

    This is the quantity a carrier structurally cannot produce. A time station's
    carrier is one unresolved tap, so the passive leg's "no differential Doppler"
    null was a statement about a single mode, not about the path.
    """
    h = np.asarray(h)
    if h.ndim != 2:
        raise ValueError("h must be (n_windows, n_taps)")
    p = power_delay_profile(h) if pdp is None else np.asarray(pdp, dtype=float)
    dt = 1.0 / h_rate_hz
    n_taps = h.shape[1]
    spread = np.full(n_taps, np.nan)
    shift = np.full(n_taps, np.nan)
    if not np.any(np.isfinite(p)) or np.nanmax(p) <= 0:
        return spread, shift
    for l in range(n_taps):
        if not np.isfinite(p[l]) or p[l] < threshold * np.nanmax(p):
            continue
        g = np.nan_to_num(h[:, l])
        fd = estimate_doppler_spread_hz(g, dt)
        if fd and spread_is_resolvable(fd, h_rate_hz):
            spread[l] = float(fd)
            shift[l] = float(estimate_doppler_shift_hz(g, dt))
    return spread, shift


def measure_wideband_channel(rx_symbols: np.ndarray, tx_symbols: np.ndarray,
                             symbol_rate: float, n_taps: int = 12,
                             window_symbols: int = DEFAULT_WINDOW_SYMBOLS,
                             hop_symbols: int = DEFAULT_HOP_SYMBOLS,
                             threshold: float = DEFAULT_TAP_THRESHOLD,
                             ridge: float = 1e-3) -> WidebandChannel:
    """The whole PRD §7.3 extraction, from aligned symbols to every figure."""
    h, times, rate = estimate_h_tau_t(rx_symbols, tx_symbols, n_taps, symbol_rate,
                                      window_symbols, hop_symbols, ridge)
    tau = np.arange(n_taps) / symbol_rate
    pdp = power_delay_profile(h)
    spread, shift = per_tap_doppler(h, rate, pdp, threshold)
    S, nu = scattering_function(h, rate)
    return WidebandChannel(
        h=h, tap_delays_s=tau, window_times_s=times, tap_power=pdp,
        rms_delay_spread_s=rms_delay_spread_s(pdp, tau, threshold),
        delay_spread_floor_s=delay_spread_floor_s(symbol_rate, n_taps,
                                                  threshold=threshold),
        tap_doppler_spread_hz=spread, tap_doppler_shift_hz=shift,
        scattering=S, doppler_axis_hz=nu, h_rate_hz=rate)


# --------------------------------------------------------------------------- #
# Front end: a receiver's IQ recording -> symbols aligned with what we sent
# --------------------------------------------------------------------------- #
#
# The receivers are public KiwiSDRs recording complex baseband at ~12 kHz around
# a dial frequency, and our transmission is an SSB audio signal, so it lands at
# the audio carrier's offset from the dial. Everything below is what stands
# between that recording and `measure_wideband_channel`.


def to_complex_baseband(audio: np.ndarray, fs: float, carrier_hz: float,
                        bw_hz: float) -> np.ndarray:
    """Real passband audio -> its complex envelope, band-limited.

    Used on the *transmitted* side, so the known reference is in the same
    representation as a receiver's IQ and the two can be correlated directly.
    """
    x = np.asarray(audio, dtype=float)
    t = np.arange(x.size) / fs
    bb = x * (2.0 * np.exp(-2j * np.pi * carrier_hz * t))
    F = np.fft.fft(bb)
    f = np.fft.fftfreq(bb.size, 1.0 / fs)
    F[np.abs(f) > bw_hz / 2.0] = 0.0
    return np.fft.ifft(F)


def align_known_signal(rx: np.ndarray, tx: np.ndarray, fs: float,
                       max_cfo_hz: float = 60.0,
                       cfo_step_hz: float = 2.0) -> tuple[int, float, float]:
    """Find where a known transmission sits in a recording, and its CFO.

    Returns ``(lag_samples, cfo_hz, normalised_peak)``.

    **Two stages, because one does not work.** Coherent correlation over ``T``
    seconds needs the CFO known to well under ``1/T``: the first version of this
    function correlated the *whole* template — 1.67 s of it — against a 2 Hz CFO
    grid, which leaves up to 1.67 cycles of residual rotation across the
    template and decoheres it completely. Delay and CFO still came out right
    (the grid maximum is still in the right place) while the normalised peak
    collapsed to 0.14, so the confidence figure a caller is told to gate on was
    the thing that broke. So:

    1. **Coarse**, on a prefix short enough for the grid — ``0.25/cfo_step_hz``
       seconds, a quarter-cycle of residual rotation at worst — searched over
       the full ``±max_cfo_hz``. That prefix is ~300 symbols at the default
       settings, worth ~24 dB of processing gain.
    2. **Refine**, by a fine one-dimensional CFO search over the *whole* aligned
       overlap, which is cheap once the delay is known and is what makes the
       full-length coherent peak meaningful.

    The peak is then the normalised coherent correlation at full length: 1.0 for
    a noiseless copy, and a number a caller **must** gate on — a session keyed
    into a dead band must not yield a confident channel estimate of its own noise.

    **Why not reuse `OTALink.acquire`.** That is the receiver's acquisition, tuned
    to find a frame it did not schedule. Here we know the exact transmitted
    waveform and roughly when it was keyed, so the whole burst is the template
    and the processing gain is far larger than a 256-symbol preamble gives —
    which matters precisely on the marginal paths this campaign most wants to
    measure.
    """
    r = np.asarray(rx, dtype=complex)
    s = np.asarray(tx, dtype=complex)
    if r.ndim != 1 or s.ndim != 1:
        raise ValueError("rx and tx must be one-dimensional")
    if s.size < 16 or r.size < s.size:
        raise ValueError("rx must be at least as long as the tx template")
    if fs <= 0 or cfo_step_hz <= 0 or max_cfo_hz < 0:
        raise ValueError("fs and cfo_step_hz must be positive")

    # --- stage 1: coarse delay + CFO on a prefix the grid can hold coherent --
    #
    # Taken from where the template's ENERGY starts, not from its first sample.
    # `RungLink._bracket` prepends LEAD_SILENCE_S = 0.3 s of keying silence to
    # every real burst, which is 3643 samples at a 12 kHz receiver rate against a
    # 1500-sample prefix: correlating pure silence against a recording returned
    # 0.016 and reported "no signal" on a transmission that was plainly there.
    energy = np.abs(s)
    rms = float(np.sqrt(np.mean(energy ** 2)))
    live = np.flatnonzero(energy > 0.05 * rms) if rms > 0 else np.array([], dtype=int)
    start = int(live[0]) if live.size else 0
    prefix_n = int(min(s.size - start, max(64, round(0.25 / cfo_step_hz * fs))))
    if prefix_n < 64:
        start, prefix_n = 0, int(min(s.size, 64))
    sp = s[start:start + prefix_n]
    n = int(2 ** np.ceil(np.log2(r.size + prefix_n)))
    R = np.fft.fft(r, n)
    tp = np.arange(prefix_n) / fs
    offsets = np.arange(-max_cfo_hz, max_cfo_hz + cfo_step_hz / 2, cfo_step_hz)
    best_val, lag, coarse_cfo = -1.0, 0, 0.0
    for f0 in offsets:
        S = np.fft.fft(np.conj((sp * np.exp(2j * np.pi * f0 * tp))[::-1]), n)
        corr = np.abs(np.fft.ifft(R * S))
        k = int(np.argmax(corr))
        if corr[k] > best_val:
            # Back out `start` so the lag still points at the template's first
            # sample, which is what every caller slices with.
            best_val = float(corr[k])
            lag = k - (prefix_n - 1) - start
            coarse_cfo = float(f0)
    lag = max(int(lag), 0)

    # --- stage 2: fine CFO over the whole aligned overlap --------------------
    m = min(s.size, r.size - lag)
    if m < 16:
        return lag, coarse_cfo, 0.0
    seg, ref = r[lag:lag + m], s[:m]
    t = np.arange(m) / fs
    prod = seg * np.conj(ref)
    span = 2.0 * cfo_step_hz                 # the coarse grid's own uncertainty
    fine = np.arange(coarse_cfo - span, coarse_cfo + span, cfo_step_hz / 50.0)
    vals = np.abs(np.exp(-2j * np.pi * np.outer(fine, t)) @ prod)
    cfo = float(fine[int(np.argmax(vals))])
    peak = float(np.max(vals))

    denom = np.sqrt(float(np.sum(np.abs(ref) ** 2)) * float(np.sum(np.abs(seg) ** 2)))
    return lag, cfo, float(peak / denom) if denom > 0 else 0.0


def symbols_from_recording(rx_bb: np.ndarray, fs: float, n_symbols: int,
                           symbol_rate: float, lag: int, cfo_hz: float,
                           rolloff: float = 0.35, span: int = 10) -> np.ndarray:
    """Aligned complex baseband -> matched-filtered symbol-rate samples.

    Removes the CFO, matched-filters with the receive RRC and samples at symbol
    centres. The residual after this is the channel — which is the point.
    """
    from .passband import root_raised_cosine

    r = np.asarray(rx_bb, dtype=complex)
    sps = fs / symbol_rate
    if abs(sps - round(sps)) > 1e-9:
        raise ValueError("fs must be an integer multiple of symbol_rate")
    sps = int(round(sps))
    need = lag + (n_symbols + 2 * span) * sps
    if lag < 0 or need > r.size:
        raise ValueError(f"recording too short for {n_symbols} symbols at lag {lag}")

    seg = r[lag:need]
    t = np.arange(seg.size) / fs
    seg = seg * np.exp(-2j * np.pi * cfo_hz * t)
    mf = np.convolve(seg, root_raised_cosine(sps, span, rolloff))
    idx = 2 * span * sps + sps * np.arange(n_symbols)
    idx = idx[idx < mf.size]
    return mf[idx]
