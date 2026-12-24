"""Named channel + impairment fixtures — the profile suite the harnesses sweep.

This module has **two layers**, kept in one file because they describe one thing:

1. The static parameter table (``PROFILES`` / :func:`get_profile` /
   :func:`two_path_profile`): the CCIR 520 / ITU-R F.1487 test channels quoted as
   *parameters* (delay spread, Doppler spread), realised on demand by
   :class:`channel_sim.watterson.WattersonChannel`. This layer is what ~20 sweep
   scripts and the modem tests import today (``get_profile("poor")``); it is
   preserved verbatim.

2. The **callable fixture registry** (:func:`make_profile`, ``PROFILE_FACTORIES``,
   and the overlay functions): named ``audio -> audio`` channel functions at a
   requested SNR@4k, composable with impairment overlays. This is the WS0.2
   deliverable — the fixtures every later harness (0.4 par-benchmark, WS4/WS5
   measurement campaigns) sweeps over. See :data:`PROFILE_FACTORIES` for the
   registry and the module ``__all__`` for the overlays.

Design intent for layer 2 (docs/archive/todo_from_review_2026-08-29.md §0.2):
a harness should be able to say "sweep goodput over ``ccir_moderate`` with a
``qrn_impulses`` overlay at the 5 ms storm knee" by name, and get back a channel
function it can call on TX audio. The channel functions operate on **real
passband audio** at ``fs`` (what the station/TNC pipeline produces —
:class:`radio.tnc.Tnc` keys 48 kHz real audio), so the multipath/fading (which is
defined on the complex baseband) is applied to the analytic signal and the real
part taken, exactly as :func:`radio.tnc.ssb_cfo` does for the SSB CFO.

The 4 kHz calibration convention (docs/LESSONS.md "Gotchas" — load-bearing)
------------------------------------------------------------------------
SNR@4k here follows :func:`radio.tnc.make_hf_channel` exactly: for real audio at
``fs`` the representable one-sided bandwidth is ``fs/2``, so white noise for a
target SNR referenced to a 4 kHz band has per-sample variance

    sigma^2 = (S / 10**(snr4k_db/10)) * (fs/2) / 4000

with ``S`` the average power of the *active* (keyed, non-silent) samples. Adding
noise across the full band **without** the ``(fs/2)/4000`` factor measures 7.78 dB
easier than the label at fs=48 kHz (10*log10(24000/4000)); that error once produced
a clean, confident, meaningless null result. The calibration test in the test
sibling is therefore the one that matters most.

Standard CCIR profile parameters (unchanged layer-1 table)
----------------------------------------------------------
    profile      delay spread   Doppler spread   ITU-R F.1487 equivalent
    ---------    ------------   --------------   ------------------------
    good         0.5 ms         0.1 Hz           mid-latitude quiet
    moderate     1   ms         0.5 Hz           mid-latitude moderate
    poor         2   ms         1   Hz           mid-latitude disturbed
    flutter      0.5 ms         10  Hz           flutter fading
    disturbed    7   ms         30  Hz           high-latitude disturbed
    pactor4      8.8 ms         30  Hz           PACTOR-4 stress (flagged)

Note on ``pactor4`` (FLAGGED PARAMETER CHOICE — docs/design.md §7 Phase 0.2):
PACTOR-4's published spec is equalization of delay spread up to 8.8 ms; SCS does
not publish an accompanying Doppler figure. The 30 Hz here is the worst standard
Doppler stretched to that delay-spread limit — a "does the equalizer survive"
stress case, not a claim about the exact channel PACTOR-4 was characterised on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
from numpy.random import default_rng
from scipy.signal import hilbert

from .awgn import (
    PACTOR4_REF_BW,
    measure_snr4k_real_from_powers,
    snr4k_noise_var,
    tx_power,
)
from .watterson import ChannelProfile, WattersonChannel, WattersonTap

__all__ = [
    # Layer 1 — static parameter table (preserved for the sweep scripts).
    "PROFILES",
    "get_profile",
    "two_path_profile",
    # Layer 2 — callable fixture registry.
    "HFChannel",
    "ProfileSpec",
    "PROFILE_FACTORIES",
    "make_profile",
    "list_profiles",
    "awgn4k_sigma2",
    "measure_snr4k_real",
    "PACTOR4_REF_BW",
    # Overlays, composable on any HFChannel.
    "qrn_impulses",
    "carrier",
    "dial_offset_hz",
    "clock_ppm",
    "compose",
]

# The reference bandwidth SNR@4k figures are quoted against (docs/design.md §4.1)
# — re-exported from channel_sim.awgn, which owns the convention.

# The QRN "knee": impulse bursts longer than ~5 ms (baud-12, ~5-10% of a symbol)
# collapse the non-coherent floor's SUM combiner; a bare sferic rings ~250 us and
# survives (docs/archive/adversarial_review.md §6b; adversarial-review-2026-08 memory).
QRN_STORM_KNEE_S = 5e-3
QRN_SFERIC_RING_S = 250e-6

# Raw single-carrier tolerance to an in-band carrier is ~+6 dB SIR; frequency-domain
# excision moves that cliff to ~0 dB SIR (modem/excision.py, deleted 2026-12-07 unused; adversarial_review.md).
CARRIER_RAW_CLIFF_DB = 6.0
CARRIER_EXCISION_CLIFF_DB = 0.0


HFChannel = Callable[[np.ndarray], np.ndarray]
"""An ``audio -> audio`` real-passband HF channel function at a fixed ``fs``."""


# =========================================================================== #
# Layer 1 — static CCIR parameter table (preserved; imported across the repo).
# =========================================================================== #
def two_path_profile(
    name: str,
    delay_ms: float,
    doppler_hz: float,
    description: str = "",
) -> ChannelProfile:
    """Build a standard 2-path equal-power CCIR-style profile.

    Tap 0 at zero delay, tap 1 at ``delay_ms`` differential delay, both 0 dB
    and sharing the same Gaussian Doppler spread ``doppler_hz`` (2σ width,
    docs/design.md §3).
    """
    return ChannelProfile(
        name=name,
        taps=(
            WattersonTap(delay_s=0.0, gain_db=0.0, doppler_spread_hz=doppler_hz),
            WattersonTap(
                delay_s=delay_ms * 1e-3, gain_db=0.0, doppler_spread_hz=doppler_hz
            ),
        ),
        description=description,
    )


_GOOD = two_path_profile(
    "good", 0.5, 0.1, "CCIR/ITU-R mid-latitude quiet: 0.5 ms / 0.1 Hz."
)
_MODERATE = two_path_profile(
    "moderate", 1.0, 0.5, "CCIR/ITU-R mid-latitude moderate: 1 ms / 0.5 Hz."
)
_POOR = two_path_profile(
    "poor", 2.0, 1.0, "CCIR/ITU-R mid-latitude disturbed: 2 ms / 1 Hz."
)
_FLUTTER = two_path_profile("flutter", 0.5, 10.0, "Flutter fading: 0.5 ms / 10 Hz.")
_DISTURBED = two_path_profile(
    "disturbed", 7.0, 30.0, "CCIR/ITU-R high-latitude disturbed: 7 ms / 30 Hz."
)
_PACTOR4 = two_path_profile(
    "pactor4",
    8.8,
    30.0,
    "PACTOR-4 stress: 8.8 ms delay spread (exceeds CCIR 'disturbed') paired "
    "with 30 Hz Doppler. Deliberately harder than any standard CCIR channel.",
)

PROFILES: dict[str, ChannelProfile] = {
    p.name: p for p in (_GOOD, _MODERATE, _POOR, _FLUTTER, _DISTURBED, _PACTOR4)
}


def get_profile(name: str) -> ChannelProfile:
    """Look up a static CCIR profile (layer 1) by name (case-insensitive)."""
    key = name.strip().lower()
    if key not in PROFILES:
        raise KeyError(
            f"unknown channel profile {name!r}; available: {sorted(PROFILES)}"
        )
    return PROFILES[key]


# =========================================================================== #
# Layer 2 — the callable fixture registry.
# =========================================================================== #
def _active_power(x: np.ndarray) -> float:
    """Average power of the *keyed* (non-silent) samples.

    A keyed frame is bracketed with lead/trail silence (:class:`radio.tnc.Tnc`);
    the noise/interference references must be set from the burst, not diluted by
    the silence, matching :func:`radio.tnc.make_hf_channel`. Delegates to
    :func:`channel_sim.awgn.tx_power`, which is the same measurement under the
    name that says *when* to take it (before the channel).
    """
    return tx_power(x)


def awgn4k_sigma2(sig_power: float, snr4k_db: float, fs: float) -> float:
    """Per-sample real-noise variance for ``snr4k_db`` in the 4 kHz band.

    The load-bearing calibration (docs/LESSONS.md): ``(fs/2)/4000`` converts the 4 kHz
    reference figure to the full real-audio band ``fs/2``. Identical to the noise
    line of :func:`radio.tnc.make_hf_channel`.

    A thin delegation to :func:`channel_sim.awgn.snr4k_noise_var` at
    ``band="real"`` since the P1 consolidation (engineering review 2026-09-05
    R3): bit-identical, and now one implementation instead of four.
    """
    return snr4k_noise_var(sig_power, snr4k_db, fs, band="real")


def measure_snr4k_real(
    signal: np.ndarray,
    noise: np.ndarray,
    fs: float,
    ref_bandwidth: float = PACTOR4_REF_BW,
) -> float:
    """Measure realised SNR@4k (dB) for **real audio**, the inverse of injection.

    For real audio the representable one-sided bandwidth is ``fs/2``, so white
    noise power in a ``ref_bandwidth`` slice is ``total · ref_bandwidth/(fs/2)``.
    This is the measurement dual of :func:`awgn4k_sigma2` /
    :func:`radio.tnc.make_hf_channel`; using the complex-baseband dual
    (``ref/fs``, :func:`channel_sim.awgn.measure_band_snr`) instead reads 3.01 dB
    optimistic on real audio — a smaller cousin of the 7.78 dB "no factor at all"
    trap in docs/LESSONS.md. The validation test asserts this recovers the label.
    """
    s = float(np.mean(np.asarray(signal, dtype=float) ** 2))
    n_total = float(np.mean(np.asarray(noise, dtype=float) ** 2))
    return measure_snr4k_real_from_powers(s, n_total, fs, ref_bandwidth)


@dataclass(frozen=True)
class ProfileSpec:
    """A named base profile: how to realise its ``audio -> audio`` channel.

    ``kind`` is ``"awgn"`` (no multipath — AWGN only) or ``"watterson"`` (a
    :class:`ChannelProfile` faded before noise). ``defining_stat`` records the
    single number the validation test asserts against, per the repo's
    "every claim carries its measurement" discipline.
    """

    name: str
    kind: str
    profile: ChannelProfile | None
    description: str
    defining_stat: str


def _watterson_real(
    profile: ChannelProfile,
    audio: np.ndarray,
    fs: float,
    seed: int,
    channel: WattersonChannel | None = None,
) -> np.ndarray:
    """Fade real passband ``audio`` through ``profile`` and return real audio.

    The Watterson model is complex-baseband; a real SSB passband is its analytic
    signal's real part. So: take the analytic signal (:func:`scipy.signal.hilbert`),
    pass it through the complex channel, take the real part — the same real↔complex
    bracketing :func:`radio.tnc.ssb_cfo` uses. Power is preserved on average
    (``normalize_power=True``), so an SNR set on the input still holds at the output.

    ``channel`` lets the caller supply a **persistent** channel object so the fade
    continues across calls (:func:`make_profile`); passing ``None`` builds a fresh
    one per call, which is the repeatable one-off.
    """
    x = np.asarray(audio, dtype=float)
    analytic = hilbert(x)
    ch = channel if channel is not None else WattersonChannel(
        profile, fs=fs, seed=seed, normalize_power=True, continuous=False
    )
    y = ch.apply(analytic)
    return np.real(y)


def make_profile(
    name: str,
    fs: float = 48000.0,
    *,
    snr4k_db: float | None = None,
    seed: int = 0,
    single_shot: bool = False,
) -> HFChannel:
    """Build the named base profile as an ``audio -> audio`` channel at ``fs``.

    The returned function fades the input through the profile's multipath (if
    any) and adds AWGN at ``snr4k_db`` referenced to the 4 kHz band. Pass
    ``snr4k_db=None`` for a noiseless base (fading only) to sweep the impairment
    overlays without an SNR confound.

    The Watterson channel is built **once, outside the returned closure**, so
    successive calls continue one fade (P1 D-4). Before that fix the fixture
    captured ``seed`` and rebuilt the channel per call: two noiseless calls
    returned bit-identical audio (``max|diff| = 0.0``), i.e. a burst and its
    retransmission saw the *same* fade rather than a later stretch of the same
    path — the opposite of what an ARQ harness needs, and inconsistent with
    :class:`modem.doppler.DopplerTracker`, which accumulates across frames.

    ``single_shot=True`` restores the per-call rebuild for a caller that wants a
    repeatable one-off (each call an independent, identical realisation).

    Overlays (:func:`qrn_impulses`, :func:`carrier`, :func:`dial_offset_hz`,
    :func:`clock_ppm`) wrap the result — see :func:`compose`.
    """
    key = name.strip().lower()
    if key not in PROFILE_FACTORIES:
        raise KeyError(
            f"unknown profile fixture {name!r}; available: {sorted(PROFILE_FACTORIES)}"
        )
    spec = PROFILE_FACTORIES[key]
    rng = default_rng(seed)
    fade = None
    if spec.kind == "watterson" and not single_shot:
        assert spec.profile is not None
        fade = WattersonChannel(
            spec.profile, fs=fs, seed=seed, normalize_power=True, continuous=True
        )

    def channel(audio: np.ndarray) -> np.ndarray:
        x = np.asarray(audio, dtype=float)
        sig_power = _active_power(x)
        if spec.kind == "watterson":
            assert spec.profile is not None
            x = _watterson_real(spec.profile, x, fs, seed, channel=fade)
        if snr4k_db is not None:
            sigma2 = snr4k_noise_var(sig_power, snr4k_db, fs, band="real")
            x = x + np.sqrt(sigma2) * rng.standard_normal(x.size)
        return x

    return channel


# --------------------------------------------------------------------------- #
# The registry. ccir_poor and watterson_2ms_1hz are the same 2 ms / 1 Hz
# channel (see the parameter table); both names are registered so a harness can
# ask by either the CCIR grade or the physical delay/Doppler.
# --------------------------------------------------------------------------- #
_2MS_1HZ = two_path_profile("watterson_2ms_1hz", 2.0, 1.0, "2 ms / 1 Hz two-path.")
_4MS_1HZ = two_path_profile("watterson_4ms_1hz", 4.0, 1.0, "4 ms / 1 Hz two-path.")
_8P8MS_1HZ = two_path_profile(
    "watterson_8p8ms_1hz",
    8.8,
    1.0,
    "8.8 ms / 1 Hz two-path — the PACTOR-4 delay-spread headline point at a "
    "benign 1 Hz Doppler (isolates delay spread from fast fading).",
)

# WS5.2 delay-spread ISOLATION variants: the same three delay-spread points at a
# near-static 0.1 Hz Doppler (== the ccir_good Doppler). WS5.1 measured these at 1 Hz
# and the post-FEC FER came back fading-limited (0.22-0.42 even at 2 ms / 18 dB), because
# a single un-ARQ'd coherent frame hits a flat-fading null regardless of SNR or equalizer
# span — confounding the delay-spread cliff with fading nulls (docs/bench_results/
# delay_spread_ws5.md, "Confound 1"). At 0.1 Hz the fade is near quasi-static over the
# ~1.7 s frame (0.58 Hz FFT resolution => far under 8 bins/2σ; the Watterson model warns,
# and the warn is expected and suppressed by the bench), so each seed sees a random-but-
# constant complex gain per tap. Averaged over >=50 seeds the residual flat-fading loss is
# common across all three delays (they share the 0.1 Hz Doppler and seed stream), so the
# DIFFERENCE across delay is the delay-spread ISI — a tap-support effect independent of the
# fade rate — read cleanly, not through fading nulls. Fast-fading collapse is WS5.4's
# question; these fixtures deliberately remove it. See docs/bench_results/delay_spread_ws5.md.
_2MS_0P1HZ = two_path_profile(
    "watterson_2ms_0p1hz", 2.0, 0.1,
    "2 ms / 0.1 Hz two-path — delay-spread isolation (near-static fade).")
_4MS_0P1HZ = two_path_profile(
    "watterson_4ms_0p1hz", 4.0, 0.1,
    "4 ms / 0.1 Hz two-path — delay-spread isolation (near-static fade).")
_8P8MS_0P1HZ = two_path_profile(
    "watterson_8p8ms_0p1hz", 8.8, 0.1,
    "8.8 ms / 0.1 Hz two-path — PACTOR-4 delay-spread isolation (near-static fade).")


def _spec(name, kind, profile, description, defining_stat) -> tuple[str, ProfileSpec]:
    return name, ProfileSpec(name, kind, profile, description, defining_stat)


PROFILE_FACTORIES: dict[str, ProfileSpec] = dict(
    [
        _spec(
            "awgn4k",
            "awgn",
            None,
            "Pure AWGN at SNR@4k — no multipath, no fading. The calibration "
            "fixture; the flat reference every other profile is harder than.",
            "achieved SNR@4k == label within tolerance",
        ),
        _spec(
            "ccir_good",
            "watterson",
            _GOOD,
            "CCIR/ITU-R mid-latitude quiet: 0.5 ms delay spread / 0.1 Hz Doppler.",
            "delay spread 0.5 ms, Doppler 2σ 0.1 Hz",
        ),
        _spec(
            "ccir_moderate",
            "watterson",
            _MODERATE,
            "CCIR/ITU-R mid-latitude moderate: 1 ms / 0.5 Hz.",
            "delay spread 1 ms, Doppler 2σ 0.5 Hz",
        ),
        _spec(
            "ccir_poor",
            "watterson",
            _POOR,
            "CCIR/ITU-R mid-latitude disturbed: 2 ms / 1 Hz. Same channel as "
            "watterson_2ms_1hz.",
            "delay spread 2 ms, Doppler 2σ 1 Hz",
        ),
        _spec(
            "watterson_2ms_1hz",
            "watterson",
            _2MS_1HZ,
            "2 ms / 1 Hz two-path (== ccir_poor).",
            "delay spread 2 ms, Doppler 2σ 1 Hz",
        ),
        _spec(
            "watterson_4ms_1hz",
            "watterson",
            _4MS_1HZ,
            "4 ms / 1 Hz two-path — reduced-rate-hold delay-spread point (WS5.3).",
            "delay spread 4 ms, Doppler 2σ 1 Hz",
        ),
        _spec(
            "watterson_8p8ms_1hz",
            "watterson",
            _8P8MS_1HZ,
            "8.8 ms / 1 Hz two-path — PACTOR-4 delay-spread headline (stretch).",
            "delay spread 8.8 ms, Doppler 2σ 1 Hz",
        ),
        _spec(
            "watterson_2ms_0p1hz",
            "watterson",
            _2MS_0P1HZ,
            "2 ms / 0.1 Hz two-path — WS5.2 delay-spread isolation (near-static fade).",
            "delay spread 2 ms, Doppler 2σ 0.1 Hz",
        ),
        _spec(
            "watterson_4ms_0p1hz",
            "watterson",
            _4MS_0P1HZ,
            "4 ms / 0.1 Hz two-path — WS5.2 delay-spread isolation (near-static fade).",
            "delay spread 4 ms, Doppler 2σ 0.1 Hz",
        ),
        _spec(
            "watterson_8p8ms_0p1hz",
            "watterson",
            _8P8MS_0P1HZ,
            "8.8 ms / 0.1 Hz two-path — WS5.2 PACTOR-4 delay-spread isolation "
            "(near-static fade).",
            "delay spread 8.8 ms, Doppler 2σ 0.1 Hz",
        ),
        _spec(
            "flutter_10hz",
            "watterson",
            _FLUTTER,
            "Flutter fading: 0.5 ms / 10 Hz. Fast-fading stress for the crawl "
            "rungs (WS5.4).",
            "delay spread 0.5 ms, Doppler 2σ 10 Hz",
        ),
    ]
)


def list_profiles() -> list[str]:
    """The registered base-profile fixture names, sorted."""
    return sorted(PROFILE_FACTORIES)


# =========================================================================== #
# Overlays — each takes an HFChannel and returns a wrapped HFChannel. They are
# composable in any order via :func:`compose`; the intended reception order is
# multipath+fading+noise (the base) then carrier/QRN (added interference) then
# dial offset / clock ppm (RX front-end effects).
# =========================================================================== #
def compose(base: HFChannel, *overlays: Callable[[HFChannel], HFChannel]) -> HFChannel:
    """Chain overlay wrappers onto a base channel, left to right.

    ``compose(base, a, b)`` returns ``b(a(base))`` — ``a`` is applied to the
    signal first, then ``b``. Each overlay here is a partial that already has its
    parameters bound (e.g. ``functools.partial(carrier, fs=fs, c_over_s_db=0)``),
    so this is a thin left fold used by the harnesses to build a stack by name.
    """
    ch = base
    for ov in overlays:
        ch = ov(ch)
    return ch


def qrn_impulses(
    base: HFChannel,
    fs: float,
    *,
    crash_len_s: float = QRN_STORM_KNEE_S,
    density_per_s: float = 5.0,
    c_over_s_db: float = 10.0,
    seed: int = 0,
) -> HFChannel:
    """Overlay a train of impulsive-noise crashes (sferics / QRN) on ``base``.

    Real low-band night noise is sferic-dominated and non-Gaussian: short, strong
    crashes rather than a raised Gaussian floor. This adds a Poisson train of
    rectangular Gaussian-noise bursts, each ``crash_len_s`` long, at ``density_per_s``
    crashes per second on average, at a per-crash power ``c_over_s_db`` above the
    active signal power (the "carrier-to-signal" of the crash).

    The defining statistic is the **impulse duty cycle** = ``crash_len_s *
    density_per_s`` (fraction of time crashing), asserted by the validation test
    against the requested parameters.

    Physics / operating point (docs/archive/adversarial_review.md §6b;
    adversarial-review-2026-08 memory): the non-coherent floor's SUM combiner
    survives crashes up to the **~5 ms knee** (≈5-10% of a baud-12 symbol) and a
    bare sferic ring (~250 µs), but collapses on sustained crash-trains
    (10-100 ms). ``crash_len_s`` is clamped to [0.25 ms, 50 ms] — the range the
    storm work characterised — so a fixture cannot silently request a crash the
    study never measured.
    """
    if not (0.25e-3 <= crash_len_s <= 50e-3):
        raise ValueError(
            f"crash_len_s {crash_len_s} outside the characterised [0.25 ms, 50 ms] "
            f"range (storm-work knee ~{QRN_STORM_KNEE_S * 1e3:.0f} ms; "
            f"sferic ring ~{QRN_SFERIC_RING_S * 1e6:.0f} µs)"
        )
    if density_per_s < 0:
        raise ValueError("density_per_s must be non-negative")
    rng = default_rng(seed)
    crash_len = int(round(crash_len_s * fs))

    def channel(audio: np.ndarray) -> np.ndarray:
        x = np.asarray(base(audio), dtype=float).copy()
        sig_power = _active_power(np.asarray(audio, dtype=float))
        crash_power = sig_power * 10.0 ** (c_over_s_db / 10.0)
        sigma = np.sqrt(crash_power)
        n = x.size
        duration_s = n / fs
        # Poisson number of crashes over the record; uniform random onsets.
        expected = density_per_s * duration_s
        n_crash = rng.poisson(expected)
        for _ in range(n_crash):
            start = rng.integers(0, max(1, n))
            stop = min(n, start + max(1, crash_len))
            x[start:stop] += sigma * rng.standard_normal(stop - start)
        return x

    return channel


def carrier(
    base: HFChannel,
    fs: float,
    *,
    c_over_s_db: float = 0.0,
    freq_offset_hz: float = 1000.0,
    seed: int = 0,
) -> HFChannel:
    """Overlay a steady in-band CW carrier (QRM) on ``base``.

    A tuning het, an idling data carrier, or a CW station in the passband: a pure
    tone at ``freq_offset_hz`` (audio, relative to the SSB dial) whose power is
    ``c_over_s_db`` relative to the active signal power — the carrier-to-signal
    ratio the request names. A small random phase per call (``seed``) keeps
    repeats independent without changing the C/S.

    Defining statistic: the measured tone-to-signal power ratio equals
    ``c_over_s_db`` (asserted by the validation test). Operating points that
    matter (modem/excision.py, deleted 2026-12-07 unused; adversarial_review.md): raw single-carrier tolerates
    to ~+6 dB SIR (C/S ~ −6 dB), frequency-domain excision extends that to ~0 dB
    SIR (C/S ~ 0 dB). ``c_over_s_db`` accepts the brief's −20…+20 dB span.
    """
    if not (-20.0 <= c_over_s_db <= 20.0):
        raise ValueError(f"c_over_s_db {c_over_s_db} outside the [-20, +20] dB span")
    if abs(freq_offset_hz) > fs / 2.0:
        raise ValueError(f"freq_offset_hz {freq_offset_hz} exceeds Nyquist fs/2")
    phase = float(default_rng(seed).uniform(0, 2 * np.pi))

    def channel(audio: np.ndarray) -> np.ndarray:
        x = np.asarray(base(audio), dtype=float)
        sig_power = _active_power(np.asarray(audio, dtype=float))
        # A real tone of amplitude A has power A^2/2; set A for the requested C/S.
        carrier_power = sig_power * 10.0 ** (c_over_s_db / 10.0)
        amp = np.sqrt(2.0 * carrier_power)
        t = np.arange(x.size)
        tone = amp * np.cos(2 * np.pi * freq_offset_hz * t / fs + phase)
        return x + tone

    return channel


def dial_offset_hz(base: HFChannel, fs: float, *, offset_hz: float) -> HFChannel:
    """Overlay an SSB dial / TCXO offset (±150 Hz) on ``base``.

    Two SSB radios tuned a little apart translate the whole received passband by a
    fixed audio offset — the impairment :meth:`OTALink.acquire` estimates and
    removes. Implemented exactly as :func:`radio.tnc.ssb_cfo`: shift the analytic
    signal, take the real part. Defining statistic: the passband spectrum is
    rigidly shifted by ``offset_hz`` (asserted by the validation test on a probe
    tone). The brief's ±150 Hz bounds the range.
    """
    if abs(offset_hz) > 150.0:
        raise ValueError(f"offset_hz {offset_hz} outside the ±150 Hz SSB dial range")

    def channel(audio: np.ndarray) -> np.ndarray:
        x = np.asarray(base(audio), dtype=float)
        if offset_hz == 0.0:
            return x
        t = np.arange(x.size)
        return np.real(hilbert(x) * np.exp(2j * np.pi * offset_hz * t / fs))

    return channel


def clock_ppm(base: HFChannel, fs: float, *, ppm: float) -> HFChannel:
    """Overlay a sample-clock offset (to ±200 ppm) on ``base``.

    Models the RX sound card running ``ppm`` faster (or slower) than the TX's —
    the same resample as :func:`radio.tnc._resample_ppm`. A ``ppm``-faster clock
    reads the same audio in fewer samples, so the returned signal is shorter by
    ~``ppm·1e-6``. Defining statistic: output length ratio ==
    ``1/(1+ppm·1e-6)`` (asserted by the validation test). The brief's ±200 ppm
    bounds the range; measured clean ≤50 ppm/pair, cliff ~100 ppm (STATUS §SCO).
    """
    if abs(ppm) > 200.0:
        raise ValueError(f"ppm {ppm} outside the ±200 ppm range")

    def channel(audio: np.ndarray) -> np.ndarray:
        x = np.asarray(base(audio), dtype=float)
        if ppm == 0.0:
            return x
        eps = ppm * 1e-6
        n = x.size
        idx = np.arange(int(n / (1.0 + eps))) * (1.0 + eps)
        idx = idx[idx <= n - 1]
        return np.interp(idx, np.arange(n), x)

    return channel
