"""Watterson HF channel model — tapped-delay-line with Gaussian-Doppler taps.

This is the Phase 0 test bench core (see docs/design.md §3, §6, §7 Phase 0).
Everything downstream — the baseline DFE modem (Phase 1) and the turbo
equalizer (Phase 2) — is validated against synthetic channels produced here,
so correctness of the *statistics* matters more than speed.

Model (Watterson / CCIR / ITU-R F.1487, docs/design.md §3):
    y(t) = Σ_i  g_i(t) · x(t − τ_i)

where each tap i is one ionospheric ray path with

    * a fixed relative delay τ_i (seconds),
    * a fixed average power (``gain_db``, relative to the strongest tap),
    * a complex-Gaussian tap-gain process g_i(t) — Rayleigh envelope, uniform
      phase — whose Doppler power spectral density is Gaussian-shaped with a
      configurable spread and centre-frequency shift.

Doppler-spread convention
-------------------------
``doppler_spread_hz`` is the **2σ width** of the Gaussian Doppler power
spectrum, i.e. sigma_f = doppler_spread_hz / 2. This is the ITU-R F.1487 /
CCIR 520 convention that the profile table in docs/design.md §3 is quoted in
(e.g. mid-latitude "moderate" = 1 ms / 0.5 Hz). It is the single place this
convention lives; change it here if a downstream reference uses a different
definition.

Tap-gain generation — synthesise LOW, interpolate UP
----------------------------------------------------
Filtered white Gaussian noise via the spectral (IFFT) method: draw an i.i.d.
circular-complex-Gaussian spectrum, shape it by sqrt(Gaussian-PSD), inverse-
FFT to the time domain. The result is an exactly-Gaussian, wide-sense-
stationary process whose autocorrelation is the IFFT of the specified PSD.

The synthesis happens on a **low-rate grid spanning many coherence times**, and
the result is interpolated up to ``fs`` (engineering review 2026-09-05 R11).
Synthesising directly at ``fs`` over one frame ties the frequency resolution to
the frame length — ``fs/n_samples`` — and an HF Doppler spread is *far* narrower
than that: at fd = 0.1 Hz (the ``good`` profile, where every good-channel rung's
floor is measured) over a 1.725 s frame at 2400 sps there are **0.17 bins inside
the 2σ width**, so the shipped-before-P1 generator produced a single static
Rayleigh draw per frame — measured **zero** level crossings in 2070 s of record,
against a Rice closed form of 0.065/s at ρ = 1. Even at fd = 1.0 Hz the realised
|R(0.86 s)| was 0.611 against a theoretical 0.291: the channel was more coherent
than its label at every profile the ladder is measured on.

The geometry (all of it forced by the statistics, none of it tuned):

    f_lo = max(8·fd + 2·|shift|, 4/T)     low-rate Nyquist headroom over 2σ
    span = max(8/fd, 2T) + 4/fd           >= 8 coherence times, >= the request
    n_lo = ceil(span·f_lo) + 4

``span·fd >= 8`` *is* "8 bins inside the 2σ width", so the under-resolution the
old code warned about is now an invariant rather than a caller's problem. A
random segment of the low-rate realisation is then read with a cubic spline —
band-limited enough for a process whose content sits below ``fd``, and cheap:
the IFFT is over ``n_lo`` samples, not over ``n_samples``.

The in-repo baseline for this construction is ``arq.par_bench._SessionFade``,
which already realises the tap process once at ``max(20·doppler_2σ, 200)`` Hz
over a whole session and interpolates up.

Continuity across ``apply()``
-----------------------------
A :class:`WattersonChannel` models **one physical path**, so successive
``apply()`` calls continue the same fade (``continuous=True``, the default): the
low-rate realisation is held per object and read through a float cursor. Before
P1 each call drew an independent realisation — measured |ρ| = 0.0374 at lag 1
across an ``apply()`` seam, against a theoretical 1.0 — while
``modem.doppler.DopplerTracker`` accumulates snapshots across frames on exactly
the opposite assumption. ``continuous=False`` restores the independent-per-call
behaviour for a caller that wants a one-off.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from numpy.random import Generator, default_rng
from scipy.interpolate import CubicSpline

__all__ = [
    "WattersonTap",
    "ChannelProfile",
    "WattersonChannel",
    "fractional_delay",
    "gaussian_doppler_process",
]


# --------------------------------------------------------------------------- #
# Channel description dataclasses
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class WattersonTap:
    """One ionospheric ray path.

    Parameters
    ----------
    delay_s:
        Relative propagation delay of this ray, in seconds. The differential
        delay between taps is what the CCIR "delay spread" figure refers to
        (docs/design.md §3).
    gain_db:
        Average power of this tap relative to a 0 dB reference, in dB. The
        CCIR 2-path test channels use two equal-power (0 dB) taps.
    doppler_spread_hz:
        2σ width of the Gaussian Doppler power spectrum (see module docstring
        for the convention). 0 Hz gives a static (non-fading) tap.
    doppler_shift_hz:
        Centre-frequency offset of the Gaussian Doppler spectrum, in Hz. A
        non-zero value models a bulk frequency shift of the ray (rare in the
        standard CCIR profiles, which use 0).
    """

    delay_s: float
    gain_db: float = 0.0
    doppler_spread_hz: float = 1.0
    doppler_shift_hz: float = 0.0


@dataclass(frozen=True)
class ChannelProfile:
    """A named multipath channel — an ordered set of taps.

    ``description`` should record *why* the parameters are what they are and
    cite the design-doc section, per the repo's docstring convention.
    """

    name: str
    taps: tuple[WattersonTap, ...]
    description: str = ""

    @property
    def delay_spread_s(self) -> float:
        """Differential delay between the earliest and latest tap (seconds)."""
        delays = [t.delay_s for t in self.taps]
        return max(delays) - min(delays)

    @property
    def max_doppler_spread_hz(self) -> float:
        return max(t.doppler_spread_hz for t in self.taps)


# --------------------------------------------------------------------------- #
# Fractional delay
# --------------------------------------------------------------------------- #
def fractional_delay(
    x: np.ndarray, delay_samples: float, half_width: int = 16
) -> np.ndarray:
    """Delay a complex signal by a (possibly fractional) number of samples.

    Uses a windowed-sinc (Blackman) fractional-delay FIR. The delay is split
    into an integer part (applied by shifting) and a fractional part (applied
    by the sinc interpolator), so an integer delay — in particular delay 0 —
    reduces to an exact shift with no interpolation loss.

    Why fractional delay: at fs = 2400–9600 sps one sample is 0.1–0.4 ms, which
    is comparable to the shortest CCIR delay spreads (0.5 ms). Rounding tap
    delays to the sample grid would materially distort the "good"/"flutter"
    profiles, so the channel places taps at their true fractional positions.

    Parameters
    ----------
    x:
        Input signal (complex or real).
    delay_samples:
        Non-negative delay in samples; may be fractional.
    half_width:
        Half-length of the sinc kernel (kernel has ``2*half_width+1`` taps).
        16 gives a 33-tap interpolator, accurate across the HF audio band.

    Returns
    -------
    Delayed signal, same length as ``x``. The first ~``half_width`` samples
    carry the filter's edge transient.
    """
    if delay_samples < 0:
        raise ValueError("delay_samples must be non-negative")

    x = np.asarray(x)
    n = x.shape[0]
    int_delay = int(np.floor(delay_samples))
    frac = float(delay_samples - int_delay)

    # Fractional-delay sinc kernel centred at `frac`.
    k = np.arange(-half_width, half_width + 1)
    h = np.sinc(k - frac) * np.blackman(2 * half_width + 1)
    h = h / np.sum(h)  # unity DC gain
    h = h.astype(x.dtype if np.iscomplexobj(x) else float)

    full = np.convolve(x, h)  # length n + 2*half_width
    # Remove the kernel's bulk group delay (half_width), leaving only `frac`.
    frac_delayed = full[half_width : half_width + n]

    out = np.zeros(n, dtype=frac_delayed.dtype)
    if int_delay < n:
        out[int_delay:] = frac_delayed[: n - int_delay]
    return out


# --------------------------------------------------------------------------- #
# Gaussian-Doppler tap-gain process
# --------------------------------------------------------------------------- #
# Geometry constants. Both are statistical requirements, not tuning knobs:
# OVERSAMPLE sets the low-rate Nyquist headroom over the 2σ width, SPAN_COH the
# number of coherence times the realisation must span for the Gaussian spectrum
# to be resolved (span·fd == "bins inside 2σ"). See the module docstring.
_OVERSAMPLE = 8.0
_SPAN_COH = 8.0


def _lowrate_geometry(
    n_samples: int, fs: float, doppler_spread_hz: float, doppler_shift_hz: float
) -> tuple[float, int, float]:
    """(f_lo, n_lo, span_s) for the low-rate synthesis grid.

    ``f_lo`` carries the whole spectrum (2σ width plus any centre shift) with
    8× headroom, and never falls below ``4/T`` so a request shorter than one
    coherence time still gets a few grid points across itself. ``span`` is at
    least 8 coherence times *and* at least twice the request, plus a 4/fd tail
    so a random start offset always has a full segment ahead of it.
    """
    t_req = max(n_samples, 1) / float(fs)
    f_lo = max(_OVERSAMPLE * doppler_spread_hz + 2.0 * abs(doppler_shift_hz), 4.0 / t_req)
    span = max(_SPAN_COH / doppler_spread_hz, 2.0 * t_req) + 4.0 / doppler_spread_hz
    n_lo = int(np.ceil(span * f_lo)) + 4
    return f_lo, n_lo, span


def _ifft_doppler(
    n: int, fs: float, doppler_spread_hz: float, doppler_shift_hz: float, rng: Generator
) -> np.ndarray:
    """The spectral (IFFT) synthesis itself, on whatever grid it is handed.

    Unchanged from the pre-P1 implementation — the defect was never here, it was
    the *grid* this was called on (engineering review R11). Callers must supply a
    grid that resolves the spectrum; the assert states that as an invariant
    rather than warning the caller about it, because
    :func:`_lowrate_geometry` now guarantees it (``span·fd >= 8``).
    """
    sigma_f = doppler_spread_hz / 2.0
    freqs = np.fft.fftfreq(n, d=1.0 / fs)
    bins_in_2sigma = doppler_spread_hz / (fs / n)
    assert bins_in_2sigma >= 8.0 - 1e-9, (
        f"internal: Doppler spectrum under-resolved ({bins_in_2sigma:.2f} bins in "
        f"the 2σ width) — _lowrate_geometry guarantees >= 8"
    )
    # White circular-complex-Gaussian spectrum: E[|W|²] = 2.
    w = rng.standard_normal(n) + 1j * rng.standard_normal(n)
    psd = np.exp(-((freqs - doppler_shift_hz) ** 2) / (2.0 * sigma_f**2))
    g = np.fft.ifft(w * np.sqrt(psd))
    # Normalise to E[|g|²] = 1. With numpy's 1/N ifft and E[|W|²] = 2,
    # E[|g|²] = (2/N²) Σ_k psd_k, so divide by sqrt(2 Σ psd)/N.
    return g / (np.sqrt(2.0 * np.sum(psd)) / n)


def _static_gain(n_samples: int, rng: Generator) -> np.ndarray:
    """A single Rayleigh draw held constant — the fd = 0 (non-fading) tap."""
    g0 = (rng.standard_normal() + 1j * rng.standard_normal()) / np.sqrt(2.0)
    return np.full(n_samples, g0, dtype=complex)


class _TapFadeReader:
    """One tap's low-rate realisation plus a persistent float read cursor.

    The object that makes a :class:`WattersonChannel` one physical path rather
    than a sequence of unrelated ones: successive :meth:`take` calls read on
    from where the last stopped, so the fade is continuous across ``apply()``
    (measured |ρ| = 0.0374 across a seam before P1, against a theoretical 1.0).

    When the cursor runs off the end the buffer is extended by another ``span``.
    The join is a fresh realisation of the same process, cross-faded over one
    coherence time (``1/fd``, ≈ 8% of the span) so the tap gain has no step in
    it; a raised-cosine weighting keeps the instantaneous power at 1 through the
    handover (``a² + b² = 1``). Only a session longer than ~12 coherence times
    reaches one.
    """

    def __init__(self, tap: "WattersonTap", fs: float, n_hint: int, rng: Generator) -> None:
        self.fs = float(fs)
        self.fd = float(tap.doppler_spread_hz)
        self.shift = float(tap.doppler_shift_hz)
        self.rng = rng
        self.static = self.fd == 0.0
        if self.static:
            self._const = _static_gain(1, rng)[0]
            return
        self.f_lo, n_lo, self.span_s = _lowrate_geometry(n_hint, fs, self.fd, self.shift)
        self._buf = _ifft_doppler(n_lo, self.f_lo, self.fd, self.shift, rng)
        # A random start offset inside the realisation, so two channels seeded
        # differently do not all begin at the same point of their own record.
        self._n_lo = n_lo
        # Cross-fade window for a buffer extension: ~2 coherence times of the
        # low-rate grid, bounded so it can never swallow a quarter of the buffer.
        self._xf = int(min(max(3, round(2.0 * self.f_lo / self.fd)), max(3, n_lo // 4)))
        self._cursor = float(rng.random()) * max(
            0.0, self._buf.size - self._xf - 2
        )

    def take(self, n: int) -> np.ndarray:
        """The next ``n`` samples of this tap's gain, at ``fs``."""
        if self.static:
            return np.full(n, self._const, dtype=complex)
        step = self.f_lo / self.fs                    # low-rate samples per output sample
        # Leave the cross-fade window ahead of the cursor untouched: _extend rewrites
        # the last `_xf` samples, and rewriting ground the cursor has already crossed
        # would put a step in the middle of a burst.
        while self._cursor + n * step + self._xf + 2.0 >= self._buf.size:
            self._extend()
        idx = self._cursor + np.arange(n) * step
        out = CubicSpline(np.arange(self._buf.size), self._buf)(idx)
        self._cursor += n * step
        return np.asarray(out, dtype=complex)

    def _extend(self) -> None:
        """Append another ``span`` of the same process, cross-faded into the tail.

        The weights run from exactly (1, 0) to exactly (0, 1) over ``_xf`` low-rate
        samples (~2 coherence times), so the join is continuous at both ends, and
        ``a² + b² = 1`` keeps the instantaneous power at unity through it.
        """
        nxt = _ifft_doppler(self._n_lo, self.f_lo, self.fd, self.shift, self.rng)
        xf = self._xf
        w = 0.5 * (1.0 - np.cos(np.pi * np.arange(xf) / (xf - 1)))   # 0 .. 1
        joined = np.concatenate([self._buf, nxt[xf:]])
        joined[self._buf.size - xf : self._buf.size] = (
            np.sqrt(1.0 - w) * self._buf[-xf:] + np.sqrt(w) * nxt[:xf]
        )
        self._buf = joined


def gaussian_doppler_process(
    n_samples: int,
    fs: float,
    doppler_spread_hz: float,
    doppler_shift_hz: float = 0.0,
    rng: Generator | None = None,
) -> np.ndarray:
    """Generate a unit-average-power complex-Gaussian tap-gain process.

    The process has a Gaussian-shaped Doppler power spectrum of 2σ width
    ``doppler_spread_hz`` centred at ``doppler_shift_hz``. Envelope is
    Rayleigh, phase uniform, E[|g|²] = 1.

    A ``doppler_spread_hz`` of 0 yields a static (time-invariant) complex
    Gaussian gain — a single Rayleigh draw held constant.

    Synthesised on a low-rate grid spanning ≥ 8 coherence times and splined up
    to ``fs`` (module docstring; engineering review 2026-09-05 R11). Measured
    against the closed forms at fs = 2400 over 1.725 s frames, 1200
    realisations: |R(τ)| within 0.018 of ``exp(−2π²σ_f²τ²)`` at τ ∈ {0.2, 0.4,
    0.86} s, and the level-crossing rate within 5% of
    ``2·sqrt(π)·σ_f·ρ·e^(−ρ²)`` at fd ∈ {1.0, 0.5} — where the pre-P1 synthesis
    read 0.77–0.81× at fd 0.5 and produced **no crossings at all** at fd 0.1.

    There is no under-resolution warning any more: the geometry makes ≥ 8 bins
    in the 2σ width an invariant, whatever ``n_samples`` and ``fs`` are.
    """
    if rng is None:
        rng = default_rng()
    if doppler_spread_hz < 0:
        raise ValueError("doppler_spread_hz must be non-negative")
    if doppler_spread_hz == 0.0:
        return _static_gain(n_samples, rng)
    if n_samples <= 0:
        return np.zeros(0, dtype=complex)

    f_lo, n_lo, _span = _lowrate_geometry(n_samples, fs, doppler_spread_hz, doppler_shift_hz)
    g_lo = _ifft_doppler(n_lo, f_lo, doppler_spread_hz, doppler_shift_hz, rng)
    # Read a random segment: the realisation spans more than the request, so the
    # start must not always be the same point of the record.
    step = f_lo / float(fs)
    max_start = (n_lo - 2) - n_samples * step
    t0 = float(rng.random()) * max(0.0, max_start)
    idx = t0 + np.arange(n_samples) * step
    return np.asarray(CubicSpline(np.arange(n_lo), g_lo)(idx), dtype=complex)


# --------------------------------------------------------------------------- #
# The channel
# --------------------------------------------------------------------------- #
class WattersonChannel:
    """Time-varying multipath channel realising a :class:`ChannelProfile`.

    Parameters
    ----------
    profile:
        The multipath description to realise.
    fs:
        Complex-baseband sample rate, Hz.
    seed / rng:
        Seed or :class:`numpy.random.Generator` for reproducible fading.
    normalize_power:
        If True (default) the tap voltages are scaled so the total average
        power gain of the channel is unity (Σ tap_power = 1). This keeps the
        average signal power unchanged through the channel, so an SNR set by
        :mod:`channel_sim.awgn` on the input still holds at the output — the
        fading redistributes power in time/frequency without adding or
        removing it on average.
    continuous:
        If True (default) successive :meth:`apply` / :meth:`tap_gains` calls
        **continue the same fade** — one object, one physical path. Before P1
        each call drew an independent realisation (|ρ| = 0.0374 at lag 1 across
        the seam, against 1.0), which is the defect, not a setting; and
        :class:`modem.doppler.DopplerTracker` accumulates snapshots across
        frames on the continuity assumption. Set False for a caller that wants
        each call to be an independent one-off. 27 of the 30 in-repo call sites
        build a fresh channel per block, so independent-block fading and the
        campaign's common-random-numbers pairing are unaffected either way.
    """

    def __init__(
        self,
        profile: ChannelProfile,
        fs: float,
        seed: int | None = None,
        rng: Generator | None = None,
        normalize_power: bool = True,
        continuous: bool = True,
    ) -> None:
        self.profile = profile
        self.fs = float(fs)
        self.rng = rng if rng is not None else default_rng(seed)
        self.continuous = bool(continuous)

        # Per-tap voltage amplitudes from the relative power (gain_db).
        amps = np.array([10.0 ** (t.gain_db / 20.0) for t in profile.taps])
        if normalize_power:
            total_power = np.sum(amps**2)
            amps = amps / np.sqrt(total_power)
        self._amps = amps
        self._last_gains: np.ndarray | None = None
        self._readers: list[_TapFadeReader] | None = None

    def tap_gains(self, n_samples: int) -> np.ndarray:
        """Return the (n_taps, n_samples) array of complex tap-gain processes.

        Each row is unit-average-power *before* the profile's relative-power
        and normalisation scaling; use :attr:`_last_gains` (set by
        :meth:`apply`) for the values actually applied to the signal.

        Contract note: ``arq.par_bench._SessionFade`` calls this directly with
        one large ``n_samples`` to realise a whole session, so the shape
        ``(n_taps, n_samples)`` and the unit average power of each row are load
        bearing outside this module.

        Under ``continuous=True`` (the default) the call **advances** the fade:
        two successive calls return consecutive stretches of one realisation,
        not two independent ones.
        """
        if not self.continuous:
            gains = np.empty((len(self.profile.taps), n_samples), dtype=complex)
            for i, tap in enumerate(self.profile.taps):
                gains[i] = gaussian_doppler_process(
                    n_samples,
                    self.fs,
                    tap.doppler_spread_hz,
                    tap.doppler_shift_hz,
                    rng=self.rng,
                )
            return gains

        if self._readers is None:
            self._readers = [
                _TapFadeReader(tap, self.fs, n_samples, self.rng)
                for tap in self.profile.taps
            ]
        gains = np.empty((len(self.profile.taps), n_samples), dtype=complex)
        for i, reader in enumerate(self._readers):
            gains[i] = reader.take(n_samples)
        return gains

    def apply(self, x: np.ndarray) -> np.ndarray:
        """Pass complex-baseband signal ``x`` through the channel.

        Returns the faded, multipath-spread output (no AWGN — add that
        separately with :mod:`channel_sim.awgn` so the noise reference
        bandwidth stays explicit). The per-tap gain realisation is cached on
        ``self._last_gains`` for inspection / genie-aided receivers.
        """
        x = np.asarray(x, dtype=complex)
        n = x.shape[0]
        gains = self.tap_gains(n)
        self._last_gains = gains * self._amps[:, None]

        y = np.zeros(n, dtype=complex)
        for i, tap in enumerate(self.profile.taps):
            delayed = fractional_delay(x, tap.delay_s * self.fs)
            y += self._last_gains[i] * delayed
        return y
