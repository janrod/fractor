"""The par benchmark — full-stack delivered-goodput sweeps on the wall-clock sim.

This is the harness WS7 will one day read as the program's definition of done
(``docs/archive/todo_from_review_2026-08-29.md`` §0.4): full-stack, wall-clock-honest
sweeps of the *deployed* code path (real :class:`~arq.turn.TurnSession` over real
:class:`~arq.link.AdaptiveLink`, driven exactly as ``station_v0_03.live()`` drives them)
across the channel + impairment suite (:mod:`channel_sim.profiles`), overlaid on the
incumbents' published curves (:mod:`scripts.incumbent_reference`).

**Substrate, not shortcut.** Every number here comes from :class:`arq.wallclock_sim.WallClockSim`
— the causal event-queue two-station clock that consumes ``TurnAction.listen_s`` exactly as
the live loop's blocking ``dev.record`` does — never from the atemporal
``arq.two_station_sim`` (which hands bursts across with no clock and so cannot see the
turn-timing that dominates goodput). Goodput here is therefore *delivered bytes × 8 ÷ the
virtual session seconds the whole exchange actually took* (CONNECT + data + teardown), the
operator-experienced rate, not a per-burst wire rate. The gap between the two is the point of
the instrument.

**Expectation setting — this baselines the DEFECTIVE timing layer (review T1).** Pre-WS2 the
turn protocol replies at a fixed listen-window ceiling that cannot contain the responder's
reply latency; every data turn times out into a retransmit and an RF collision, and delivery
*limps through* at a several-second re-key cadence (``arq.wallclock_sim`` module docstring;
``scripts/run_wallclock_sim.py`` reproduces T1 with a non-zero exit). So the delivered goodput
this harness reports is a fraction of the raw rung rate — far below the incumbents' published
peaks — and that is exactly what it is for: it is the **baseline the WS2 streaming-receive
uplift is measured against.** A par-benchmark run today that read *near* the incumbent curve
would mean the instrument was wrong, not that Fractor was already at par. Read the overlay
plots as "here is the timing tax WS2 must remove", not "here is where we stand versus VARA".

The four sweep families (each a function returning a plain-dict record, JSON-round-trippable):

1. :func:`goodput_vs_snr` — delivered goodput vs SNR@4k per profile. Reports goodput, the
   rungs used, the median cycle, and whether the session closed clean.
2. :func:`establishment_vs_snr` — probability a CONNECT / CONNECT_ACK handshake completes,
   over ``n_trials`` seeded trials per SNR point. Reports ``p_established``.
3. :func:`dip_survival` — the SNR trajectory −4 → −12 → −4 dB@4k over minutes of virtual
   time: does the session *hold* through the dip, and how much is delivered during it. The
   trajectory is driven by a time-varying-SNR channel this module implements
   (:class:`DipRadioChannel`) because the 0.2 profiles API exposes no per-turn SNR hook —
   **flagged as an API gap for the reviewer** (see the class docstring).
4. :func:`cycle_vs_burst` — median cycle time and payload-airtime share vs burst size, at a
   fixed good SNR. This is the cadence half of the WS7 par table.

Every emitted point carries its **operating point** — profile, SNR@4k, payload bytes, burst
size, ``cpu_factor`` (with a Pi-class leg) — per the repo's measurement discipline
(``CLAUDE.md``: "no ratio without its operating point"). ``cpu_factor`` is a **ratio, never a
wall-clock reading on this box** (1.0 = M4-class, ~9 = Pi-class); the container's own wall
clock bounds nothing and is not read into any reported number.

``--smoke`` (:data:`SMOKE`) runs tiny trial counts / few points to finish in <10 min on this
box and is what :mod:`arq.tests.test_par_bench` exercises; the FULL sweep is the orchestrator's
to run overnight. Each family estimates its own full-sweep runtime as a **ratio** extrapolated
from the smoke leg (:func:`estimate_full_runtime_ratio`), so the orchestrator sees an honest
per-leg cost before committing the machine.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from scipy.signal import hilbert

from channel_sim.awgn import snr4k_noise_var
from channel_sim.profiles import (
    PROFILE_FACTORIES,
    dial_offset_hz,
)
from channel_sim.watterson import WattersonChannel, fractional_delay
from .wallclock_sim import (
    DEFAULT_FADE_HOLD_S,
    CpuModel,
    PttModel,
    RadioChannel,
    WallClockSim,
    build_stations,
)

# The ladder's raw top rate, used only for honest labelling / test bounds. Read from the
# ladder and NEVER defaulted to a literal: the 2026-09-21 narrowing to 2000 Bd moved it
# 5554.3 -> 4628.6, and a fallback literal would have kept quoting the retired number in
# any environment where the import failed — silently, because a fallback cannot fail.
from .rate_control import DEFAULT_LADDER

_RUNG0_RAW_BPS = float(max(p.info_bps for p in DEFAULT_LADDER))

__all__ = [
    "ProfileRadioChannel",
    "DipRadioChannel",
    "SweepConfig",
    "SMOKE",
    "FULL",
    "PI_CPU_FACTOR",
    "prose_payload",
    "run_one_session",
    "goodput_vs_snr",
    "establishment_vs_snr",
    "dip_survival",
    "cycle_vs_burst",
    "run_all",
    "estimate_full_runtime_ratio",
    "RUNG0_RAW_BPS",
    # statistics (P1 1.8): one estimator per quantity, promoted not re-derived
    "wilson",
    "SINGLETON_NOTE",
    # WS2 paired uplift (stage 2.6)
    "paired_session",
    "paired_goodput_vs_snr",
    "paired_cycle_vs_burst",
    "run_paired",
]

# The ladder's raw top rate: rung 0 (16QAM r3/4) until rung 15 (64-QAM, 2026-10-18), which keeps the
# name; the bound is the fastest rung, whichever index it holds. Exported so tests can bound smoke goodput
# below it — delivered goodput over a whole wall-clock session can never exceed the single
# best rung's raw information rate, and on the defective T1 timing layer it is far below.
RUNG0_RAW_BPS = _RUNG0_RAW_BPS

# Pi-class decode-latency ratio (CLAUDE.md: several-fold-slower per-core; the review's
# "0.16 s on M4 scales to ~0.8-1.6 s on a Pi" for the gated window). A RATIO, never a
# wall-clock reading on this box. Every family runs at least one Pi-class leg.
PI_CPU_FACTOR = 9.0


# --------------------------------------------------------------------------- #
# The channel bridge: run the wall-clock sim over a channel_sim.profiles fixture.
# --------------------------------------------------------------------------- #
#
# CFO fold-in (fixup rev:dsp #1). The base RadioChannel applies one SSB CFO inside
# ``make_hf_channel``; this subclass replaces ``make_hf_channel`` with the profile stack, so a
# CFO passed here must be re-applied explicitly or it is silently zeroed. It was — every prior
# par number was taken at CFO=0, an easier operating point than the WS0.1 baseline (default
# --cfo 8.0). The fix folds a :func:`channel_sim.profiles.dial_offset_hz` overlay onto every
# per-capture build so acquisition/CFO-estimation is exercised at the real dial offset.
#
# Persistent fade (fixup rev:dsp #5). The prior design re-seeded the profile fixture per capture
# (``build_channel(seed + capture_count)``), so consecutive listen windows saw INDEPENDENT fade
# realisations — block-iid Rayleigh, not the labelled 0.1-1 Hz process. Retransmissions got free
# time diversity and no fade dwell ever spanned consecutive turns, and the short per-window
# record under-resolved the Doppler (watterson.py warns). The fix realises ONE fade process per
# session on the timeline clock, at a modest internal fade rate (well-resolved over the whole
# session), and indexes each capture's window into it by ``t0`` — so a window at t0 and a later
# one at t0' sample the SAME continuous fade at those instants, and slow fades correctly dwell
# across turns. Memory is bounded: the fade is stored at ``fade_fs`` (Hz), not the audio rate.


class _SessionFade:
    """One persistent Watterson fade realisation for a whole session, indexed by wall time.

    Realises the tap-gain process ONCE, at a low internal sample rate ``fade_fs`` chosen so the
    Doppler spectrum is well-resolved over the *whole* session span (unlike the short per-window
    captures the prior per-capture re-seed produced, which degenerated toward a static tap). A
    :meth:`impair` at virtual time ``t0`` reads the slice of tap gains covering that window,
    interpolates them up to the audio rate, and applies the multipath + fade to the analytic
    signal — the same real<->complex bracketing :func:`channel_sim.profiles._watterson_real`
    uses. Because both windows index the one realisation by ``t0``, the fade is continuous across
    turns: a slow fade dwells, a retransmission sees the fade state it actually would on air.

    ``fade_fs`` is ``max(20 * doppler_2sigma, 200)`` Hz — >= ~20x the fastest Doppler (Nyquist
    with margin) and never below 200 Hz, so even flutter (10 Hz) is oversampled and the slow
    profiles get hundreds of resolved bins over a minute-scale session.
    """

    def __init__(self, profile, fs: float, span_s: float, *, seed: int):
        self.profile = profile
        self.fs = float(fs)
        self._amps = _normalised_tap_amps(profile)
        doppler_2sigma = max((t.doppler_spread_hz for t in profile.taps), default=0.0)
        self.fade_fs = max(20.0 * doppler_2sigma, 200.0)
        # Realise the whole session at the fade rate, +1 s guard so a window at the very end
        # still has samples to interpolate over. This is where the Doppler is now resolved: at
        # fade_fs over span_s, bins_in_2sigma = doppler * span_s (e.g. 0.1 Hz * 120 s = 12 bins).
        n_fade = max(2, int(np.ceil((span_s + 1.0) * self.fade_fs)))
        wc = WattersonChannel(profile, fs=self.fade_fs, seed=seed, normalize_power=True)
        self._gains = wc.tap_gains(n_fade)          # (n_taps, n_fade), unit-average-power rows

    def impair(self, audio: np.ndarray, t0: float) -> np.ndarray:
        """Fade real passband ``audio`` for a window opening at virtual time ``t0``."""
        x = np.asarray(audio, dtype=float)
        n = x.size
        if n == 0:
            return x
        analytic = hilbert(x)
        # Audio-time indices for this window map to fade-buffer positions by t0.
        t_audio = t0 + np.arange(n) / self.fs
        fade_pos = t_audio * self.fade_fs
        fade_idx = np.arange(self._gains.shape[1])
        y = np.zeros(n, dtype=complex)
        for i, tap in enumerate(self.profile.taps):
            g_lo = np.interp(fade_pos, fade_idx, self._gains[i].real)
            g_hi = np.interp(fade_pos, fade_idx, self._gains[i].imag)
            gain = (g_lo + 1j * g_hi) * self._amps[i]
            delayed = fractional_delay(analytic, tap.delay_s * self.fs)[:n]
            y += gain * delayed
        return np.real(y)


def _normalised_tap_amps(profile) -> np.ndarray:
    """Per-tap voltage amplitudes with total power normalised to unity (WattersonChannel's law)."""
    amps = np.array([10.0 ** (t.gain_db / 20.0) for t in profile.taps])
    total = float(np.sum(amps ** 2))
    return amps / np.sqrt(total) if total > 0 else amps


class ProfileRadioChannel(RadioChannel):
    """A :class:`~arq.wallclock_sim.RadioChannel` whose per-capture impairment is a
    :mod:`channel_sim.profiles` fixture rather than the bare ``make_hf_channel`` AWGN.

    The wall-clock sim needs a channel that sums overlapping emissions on one timeline (the
    RF collision model) and then impairs the captured window. The base class does the summing
    and drives ``radio.tnc.make_hf_channel`` (AWGN + one CFO). This subclass keeps the summing
    and the noise-only-window band-floor behaviour verbatim, and impairs with a named profile:

    * **AWGN** at ``snr4k_db`` referenced to the 4 kHz band with the identical ``(fs/2)/4000``
      factor ``make_hf_channel`` uses (:func:`channel_sim.profiles.awgn4k_sigma2`; both cite the
      docs/LESSONS.md gotcha), so an ``awgn4k`` profile at a given SNR is the same channel the base
      class would build. Noise is re-seeded per capture (independent, as two receivers would
      hear), matching the base class.
    * a **session-persistent fade** for watterson profiles (:class:`_SessionFade`), realised once
      and indexed by the window's ``t0`` so the fade is continuous across turns (fixup #5), NOT
      the block-iid per-capture re-seed the prior version used.
    * the **SSB CFO** applied via a :func:`dial_offset_hz` overlay (fixup #1), so the ``cfo_hz``
      this channel is built with is actually on air — acquisition/CFO estimation is exercised at
      the real offset, not silently at zero.
    """

    def __init__(self, fs: float, profile: str, *, snr4k_db: float | None = None,
                 floor_snr_db: float | None = 18.0, cfo_hz: float = 8.0, seed: int = 1,
                 span_s: float = 3600.0,
                 snr_at: Callable[[float], float] | None = None):
        # floor_snr_db is only the reference for a silent window (base class `_floor_sigma2`);
        # the actual impairment is the profile below. cfo_hz IS applied (fixup #1), via the
        # dial-offset overlay in `capture`.
        super().__init__(fs, snr4k_db=floor_snr_db, cfo_hz=cfo_hz, seed=seed)
        self.profile = profile
        self._fixed_snr = snr4k_db
        self._snr_at = snr_at            # dip trajectory (fixup: time-varying SNR); else None
        spec = PROFILE_FACTORIES[profile.strip().lower()]
        self._is_watterson = spec.kind == "watterson"
        # One persistent fade for the whole session (fixup #5), only for faded profiles.
        self._fade = (_SessionFade(spec.profile, fs, span_s, seed=seed)
                      if self._is_watterson else None)

    def _snr_for(self, t0: float) -> float | None:
        """The SNR@4k in force for a window opening at ``t0`` (constant, or the dip trajectory)."""
        if self._snr_at is not None:
            return float(self._snr_at(t0))
        return self._fixed_snr

    def capture(self, listener: str, t0: float, duration: float):
        """Sum the medium (base-class collision model), fade it (persistent), add CFO + AWGN.

        The overlap-and-sum is the base class's verbatim, so the collision model is untouched.
        The window is then faded through the one session-persistent realisation indexed by
        ``t0`` (fixup #5), the SSB CFO is applied by a dial-offset overlay (fixup #1), and AWGN
        is added at the 4 kHz-referenced level for the SNR in force at ``t0`` (a constant, or the
        dip trajectory). A silent window still gets the base-class band floor.
        """
        self._capture_count += 1
        n = max(1, int(round(duration * self.fs)))
        t1 = t0 + duration
        self.note_read(listener, t1)     # the base-class causality ledger (wallclock_sim)
        buf = np.zeros(n, dtype=float)
        heard: set[str] = set()
        for e in self.overlapping(t0, t1, exclude=listener):
            off = int(round((e.t_start - t0) * self.fs))
            src_lo = max(0, -off)
            dst_lo = max(0, off)
            span = min(e.audio.size - src_lo, n - dst_lo)
            if span <= 0:
                continue
            buf[dst_lo:dst_lo + span] += e.audio[src_lo:src_lo + span]
            heard.add(e.station)

        sig_power = _active_power(buf)
        # Fade first (multipath + persistent fading), then CFO, then AWGN — the reception order
        # channel_sim.profiles documents (base multipath+fade, then RX front-end dial offset,
        # then noise measured on the faded active power).
        if self._fade is not None and heard:
            buf = self._fade.impair(buf, t0)
        cfo = self.cfo_hz
        if cfo != 0.0 and heard:
            buf = dial_offset_hz(lambda a: a, self.fs, offset_hz=cfo)(buf)
        snr = self._snr_for(t0)
        if snr is not None and heard:
            # `sig_power` is taken at :269, BEFORE `self._fade.impair` — the transmit power,
            # not the faded one, which is the convention `channel_sim.awgn` single-sources
            # (P1 D-1/D-15). `snr4k_noise_var(..., band="real")` is `awgn4k_sigma2` exactly.
            sigma2 = snr4k_noise_var(sig_power, snr, self.fs, band="real")
            rng = np.random.default_rng(self.seed + self._capture_count)
            buf = buf + np.sqrt(sigma2) * rng.standard_normal(buf.size)
        if not heard:
            # Same silent-window band floor the base class adds: a noise-only window is not
            # silence on air but the band floor the CFAR gate runs against.
            sigma2 = self._floor_sigma2()
            if sigma2 > 0.0:
                rng = np.random.default_rng(self.seed + self._capture_count + 10_000)
                buf = buf + np.sqrt(sigma2) * rng.standard_normal(buf.size)
        return buf, sorted(heard)


def _active_power(x: np.ndarray) -> float:
    """Average power of the keyed (non-silent) samples — the AWGN reference (make_hf_channel)."""
    active = x[np.abs(x) > 1e-9]
    return float(np.mean(active ** 2)) if active.size else float(np.mean(x ** 2))


class DipRadioChannel(ProfileRadioChannel):
    """A profile channel whose SNR@4k follows a time-varying trajectory (the dip scenario).

    **API GAP FLAG (for the reviewer):** :mod:`channel_sim.profiles` exposes no per-turn /
    time-varying SNR hook — ``make_profile(name, snr4k_db=...)`` bakes one fixed SNR into the
    returned closure. The dip-survival scenario (todo §0.4: "SNR trajectory −4 → −12 → −4 dB@4k
    over minutes") needs the SNR to change *within one session*, so the base
    :class:`ProfileRadioChannel` takes an ``snr_at`` trajectory and applies the SNR in force at
    each window's ``t0``. This is the "implement the trajectory in par_bench and NOTE it as an
    API gap" path the 0.4 brief authorises. A cleaner design would add an
    ``snr_schedule: Callable[[float], float]`` hook to ``make_profile`` (0.2's file, not ours);
    until then the trajectory lives here.

    Crucially the *fade* is still one persistent realisation across the whole trajectory (fixup
    #5): only the noise level steps with the dip, so a fade that begins before the dip carries
    into it — the physical case P4 downshifts-and-holds through.
    """

    def __init__(self, fs: float, profile: str, snr_at: Callable[[float], float], *,
                 cfo_hz: float = 8.0, seed: int = 1, floor_snr_db: float = -12.0,
                 span_s: float = 3600.0):
        # Drive the silent-window floor off the deepest SNR the trajectory reaches, so a
        # noise-only window during the dip carries the dip's floor, not the peak's.
        super().__init__(fs, profile, snr4k_db=None, floor_snr_db=floor_snr_db,
                         cfo_hz=cfo_hz, seed=seed, span_s=span_s, snr_at=snr_at)


# --------------------------------------------------------------------------- #
# Sweep configuration and the smoke / full presets.
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class SweepConfig:
    """Which points each family visits. ``SMOKE`` is tiny (<10 min); ``FULL`` is the overnight
    grid the orchestrator runs. Every field is an operating-point axis, per CLAUDE.md."""

    # goodput_vs_snr
    profiles: tuple[str, ...] = ("awgn4k", "ccir_moderate")
    snr_points: tuple[float, ...] = (0.0, 8.0, 16.0)
    payload_bytes: int = 2000
    goodput_trials: int = 5           # seeds per (profile, SNR, cpu) point (fixup #6: sweep)
    # establishment_vs_snr
    est_snr_points: tuple[float, ...] = (-4.0, 4.0, 12.0)
    est_trials: int = 3
    # dip_survival
    dip_snr_high: float = -4.0
    dip_snr_low: float = -12.0
    dip_profile: str = "ccir_moderate"
    dip_payload_bytes: int = 400
    dip_seconds: float = 120.0
    dip_trials: int = 5               # seeds per cpu leg (fixup #6)
    # cycle_vs_burst
    burst_sizes: tuple[int, ...] = (1, 4, 16)
    burst_snr: float = 16.0
    burst_profile: str = "awgn4k"
    burst_payload_bytes: int = 2000
    burst_trials: int = 5             # seeds per (burst, cpu) point (fixup #6)
    # shared knobs
    cpu_factors: tuple[float, ...] = (1.0, PI_CPU_FACTOR)
    seed: int = 1
    max_keydowns: int = 200
    max_virtual_s: float = 3600.0
    label: str = "full"


# The smoke preset: minimal points, one Pi leg touched via cpu_factors, small payloads. Sized
# to run all four families in well under 10 min on this box. Deliberately keeps ONE non-AWGN
# profile (ccir_moderate) so the profile-bridge path is exercised, one negative establishment
# point (the interesting one), and burst 1 vs 16 (the cadence extremes).
SMOKE = SweepConfig(
    profiles=("awgn4k", "ccir_moderate"),
    snr_points=(8.0, 16.0),
    payload_bytes=600,
    goodput_trials=3,       # small multi-seed so the per-point spread is visible (fixup #6)
    est_snr_points=(-2.0, 12.0),
    est_trials=2,
    dip_profile="ccir_moderate",
    dip_payload_bytes=120,
    dip_seconds=45.0,
    dip_trials=2,
    burst_sizes=(1, 16),
    burst_snr=16.0,
    burst_payload_bytes=600,
    burst_trials=2,
    cpu_factors=(1.0, PI_CPU_FACTOR),
    seed=1,
    max_keydowns=60,
    max_virtual_s=900.0,
    label="smoke",
)

# The full overnight grid. Wider SNR span, all core profiles, more trials, larger payload.
FULL = SweepConfig(
    profiles=(
        "awgn4k", "ccir_good", "ccir_moderate", "ccir_poor",
        "watterson_4ms_1hz", "flutter_10hz",
    ),
    snr_points=(-4.0, 0.0, 4.0, 8.0, 12.0, 16.0, 20.0),
    payload_bytes=4000,
    goodput_trials=8,       # 8 seeds/point: the median is stable and the spread is meaningful
    est_snr_points=(-10.0, -6.0, -2.0, 2.0, 6.0, 12.0),
    est_trials=12,
    dip_profile="ccir_moderate",
    dip_payload_bytes=800,
    dip_seconds=300.0,
    dip_trials=8,
    burst_sizes=(1, 2, 4, 8, 16, 32),
    burst_snr=16.0,
    burst_profile="awgn4k",
    burst_payload_bytes=4000,
    burst_trials=8,
    cpu_factors=(1.0, PI_CPU_FACTOR),
    seed=1,
    max_keydowns=400,
    max_virtual_s=7200.0,
    label="full",
)


# --------------------------------------------------------------------------- #
# Payload corpus — realistic prose, NOT a repeated template.
# --------------------------------------------------------------------------- #
_WORDS = (
    "field day report coastal site conditions marginal morning heavy fading twenty metres "
    "improving after local noon ionosphere settled logged contacts search pounce across "
    "pacific surprised everyone antenna compromise vertical seawater ground battery held "
    "better expected solar controller absorption next time second radio proper dipole "
    "forty start log earlier weather turned overcast wind picked up tent held station "
    "operators rotated every hour coffee ran out before the final session propagation "
    "opened briefly toward europe then closed again just as quickly grid square locator "
    "signal report five nine both ways thanks for the contact seventy three"
).split()


def prose_payload(n_bytes: int, seed: int = 11) -> bytes:
    """Deterministic natural-language-like text of exactly ``n_bytes``.

    Mirrors ``scripts/run_station_sim._prose``: sampling words from a fixed vocabulary
    reproduces natural-language redundancy without repeating one sentence verbatim — a repeated
    template compresses ~10× and turns a goodput number into a statement about the test data (the
    24 kbps error CLAUDE.md warns of).

    The realised deflate ratio is corpus-length-dependent and NOT a fixed ~1.7× (fixup #2): the
    small vocabulary makes larger corpora *more* compressible — 2.10× at 600 B, 2.79× at 2000 B,
    3.54× at 4000 B. So the goodput family records the realised compression_ratio at EACH point
    and reports wire-bytes goodput alongside delivered goodput, rather than quoting one ratio.
    """
    rng = np.random.default_rng(seed)
    out = bytearray()
    while len(out) < n_bytes:
        out += (" ".join(_WORDS[i] for i in rng.integers(0, len(_WORDS), 12))).encode() + b". "
    return bytes(out[:n_bytes])


# --------------------------------------------------------------------------- #
# The single-session driver every family calls.
# --------------------------------------------------------------------------- #
@dataclass
class SessionRecord:
    """One wall-clock session's honest verdict, at its full operating point."""

    profile: str
    snr4k_db: float | None
    payload_bytes: int
    max_burst: int
    cpu_factor: float
    seed: int
    cfo_hz: float
    delivered_bytes: int
    wire_bytes: int
    compression_ratio: float
    wanted_bytes: int
    bit_exact: bool
    both_done: bool
    keydowns: int
    collisions: int
    initiator_timeouts: int
    virtual_duration_s: float
    goodput_bps: float
    wire_goodput_bps: float
    median_cycle_s: float
    window_can_contain_reply: bool
    rungs_used: list[int] = field(default_factory=list)
    # WS2 fields (stage 2.6). ``streaming`` records which receive model produced this record so a
    # paired legacy/streaming record is never confused; ``payload_airtime_share_cycle`` is the
    # PRD §6 A4 metric (payload airtime / total cycle airtime, the VARA-comparable denominator).
    streaming: bool = False
    payload_airtime_share_cycle: float = 0.0

    def as_dict(self) -> dict:
        return {k: (list(v) if isinstance(v, list) else v) for k, v in self.__dict__.items()}


def _channel_for(profile: str, fs: float, snr4k_db: float | None, *, cfo_hz: float,
                 seed: int, span_s: float = 3600.0) -> ProfileRadioChannel:
    """Build a :class:`ProfileRadioChannel` for a named base profile at ``snr4k_db``.

    CFO is folded into the channel (fixup #1) and the fade is one persistent realisation across
    ``span_s`` of virtual time (fixup #5) — both handled inside :class:`ProfileRadioChannel`.
    """
    return ProfileRadioChannel(fs, profile, snr4k_db=snr4k_db, floor_snr_db=snr4k_db,
                               cfo_hz=cfo_hz, seed=seed, span_s=span_s)


def run_one_session(profile: str, snr4k_db: float | None, payload: bytes, *,
                    max_burst: int = 16, cpu_factor: float = 1.0, cfo_hz: float = 8.0,
                    seed: int = 1, max_keydowns: int = 200, max_virtual_s: float = 3600.0,
                    channel: RadioChannel | None = None,
                    doppler: float | None = None,
                    streaming: bool = False,
                    fade_hold_s: float = DEFAULT_FADE_HOLD_S) -> SessionRecord:
    """Run one full two-station wall-clock session and return its honest verdict.

    The whole point is fidelity to ``station_v0_03.live()``: :func:`build_stations` builds the
    field-configured pair, and :class:`~arq.wallclock_sim.WallClockSim` drives them over a
    causal RF timeline. ``goodput_bps`` = delivered bytes × 8 ÷ virtual session seconds — the
    operator rate over the *whole* exchange (CONNECT + data + teardown).

    ``streaming`` selects the WS2 receive model (PRD ``prd_streaming_receive.md`` stage 2.6):
    ``False`` (default) is the **legacy full-window** path — the T1-defective timing layer this
    harness was built to baseline (reply at a fixed listen-window ceiling that cannot contain
    the peer's reply latency, so every data turn times out into a retransmit + collision, and
    delivery limps at a several-second re-key cadence). ``True`` drives both stations through
    :class:`~arq.streaming_rx.StreamingReceiver` (reply-at-burst-end) — the streaming uplift.
    The two run the SAME stations over the SAME causal channel at the SAME operating point, so a
    per-point legacy-vs-streaming ratio (:func:`paired_session`) is the WS2 uplift the whole
    workstream exists to produce — it is streaming vs *our own* T1-defective legacy, NOT a
    claim against the incumbents (see :func:`paired_goodput_vs_snr`'s caveat).

    ``channel`` overrides the built profile channel (the dip scenario passes a
    :class:`DipRadioChannel`); otherwise one is built from ``profile`` / ``snr4k_db``.
    """
    # `fade_hold_s`: the time-bounded hold, shipped at T = 900 s (owner gate 2026-09-27;
    # `prd_time_bounded_hold.md`); 0.0 = off.
    a, b = build_stations(payload, doppler=doppler, max_burst=max_burst,
                          fade_hold_s=fade_hold_s)
    ch = channel if channel is not None else _channel_for(
        profile, a.fs, snr4k_db, cfo_hz=cfo_hz, seed=seed, span_s=max_virtual_s)
    sim = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=cpu_factor),
                       max_keydowns=max_keydowns, max_virtual_s=max_virtual_s,
                       streaming=streaming)
    res = sim.run()

    # Rungs the initiator actually keyed (read off the timeline tx events) — the operating
    # point the goodput was earned at, so a reader sees WHICH rungs delivered.
    rungs = sorted({ev.detail.get("rung") for ev in res.timeline
                    if ev.kind == "tx" and ev.station == a.name
                    and ev.detail.get("rung") is not None})
    dur = res.virtual_duration_s
    delivered = len(res.delivered)
    # Wire-bytes goodput (fixup #2): TurnSession compresses the stream by default, so
    # ``delivered`` (post-decompression, operator-visible) carries a corpus-dependent
    # compression credit — 2.10x on the 600 B prose smoke corpus, up to 3.5x at 4000 B. The
    # incumbent curves this is overlaid on are labelled UNCOMPRESSED (plot footnote), so a
    # like-for-like comparison needs the ON-AIR bytes too. ``wire`` is the compressed bytes the
    # responder actually reassembled (its raw _rx_buf join, pre-decompress); wire_goodput is the
    # honest uncompressed-equivalent rate, and compression_ratio records the realised credit at
    # THIS operating point so a reader sees exactly how much of the delivered rate is compression.
    wire = _wire_bytes(b)
    # Compression ratio delivered/wire; 1.0 when nothing crossed (never inf — delivered decodes
    # FROM wire, so delivered>0 implies wire>0, and a JSON Infinity would be invalid anyway).
    comp_ratio = round(delivered / wire, 3) if wire > 0 else 1.0
    goodput = (delivered * 8 / dur) if dur > 0 else 0.0
    wire_goodput = (wire * 8 / dur) if dur > 0 else 0.0
    return SessionRecord(
        profile=profile, snr4k_db=snr4k_db, payload_bytes=len(payload), max_burst=max_burst,
        cpu_factor=cpu_factor, seed=seed, cfo_hz=cfo_hz,
        delivered_bytes=delivered, wire_bytes=wire,
        compression_ratio=comp_ratio,
        wanted_bytes=len(res.wanted),
        bit_exact=res.bit_exact, both_done=res.both_done, keydowns=res.keydowns,
        collisions=res.collisions, initiator_timeouts=res.initiator_timeouts,
        virtual_duration_s=round(dur, 3), goodput_bps=round(goodput, 2),
        wire_goodput_bps=round(wire_goodput, 2),
        median_cycle_s=round(res.median_cycle_s, 3),
        window_can_contain_reply=res.window_can_contain_reply,
        rungs_used=[int(r) for r in rungs],
        streaming=bool(res.streaming),
        payload_airtime_share_cycle=round(res.payload_airtime_share_cycle, 4))


def _wire_bytes(responder) -> int:
    """On-air (compressed) bytes the responder reassembled — the pre-decompression _rx_buf join.

    ``TurnSession.received_data`` decompresses; the raw ``_rx_buf`` is what actually crossed the
    channel. Reported alongside the decompressed goodput so the compression credit is explicit
    against the uncompressed incumbent curves (fixup #2). ``b""`` if nothing was reassembled.
    """
    try:
        return len(b"".join(responder.sess._rx_buf))
    except Exception:  # pragma: no cover - defensive; _rx_buf is always a list of bytes
        return 0


# --------------------------------------------------------------------------- #
# WS2 — the paired legacy-vs-streaming uplift (stage 2.6).
# --------------------------------------------------------------------------- #
#
# The pre-WS2-vs-post-WS2 number the whole workstream exists to produce. Every point runs the
# SAME operating tuple (profile, SNR, payload, burst, cpu, seed) through BOTH receive models —
# ``streaming=False`` (legacy, the T1-defective baseline `arq.par_bench`'s module docstring
# describes) and ``streaming=True`` (the reply-at-burst-end uplift) — so the improvement is a
# DIRECT ratio at each point, not a comparison across differently-seeded runs. This is streaming
# vs OUR OWN legacy timing defect, never a claim against the incumbents (§HONESTY below).


def _uplift_ratio(streaming_v: float, legacy_v: float) -> float | None:
    """streaming/legacy, guarding a zero legacy (returns None — no ratio, not a fabricated inf).

    A goodput ratio > 1 is an uplift; a cycle ratio < 1 is a *faster* cadence (the good
    direction for cycle time), so the caller labels each. ``None`` where legacy delivered
    nothing/keyed once (no cadence to speed up) — an honest gap, JSON-valid (Infinity is not).
    """
    if legacy_v is None or streaming_v is None or legacy_v == 0.0:
        return None
    return round(float(streaming_v) / float(legacy_v), 3)


def paired_session(profile: str, snr4k_db: float | None, payload: bytes, *,
                   max_burst: int, cpu_factor: float, seed: int, cfo_hz: float = 8.0,
                   max_keydowns: int = 200, max_virtual_s: float = 3600.0) -> dict:
    """One operating point through BOTH receive models — the paired WS2 uplift unit.

    Runs :func:`run_one_session` twice at the identical tuple, once ``streaming=False`` (legacy)
    and once ``streaming=True``, and returns ``{legacy: {...}, streaming: {...}, uplift: {...}}``.
    The uplift carries the two headline ratios with their *direction* stated:

    * ``goodput_ratio`` = streaming/legacy delivered goodput — **> 1 is the uplift** (streaming
      delivers more bytes in less virtual time).
    * ``cycle_ratio`` = streaming/legacy ``median_cycle_s`` — **< 1 is the uplift** (a faster
      re-key cadence; the T1 timeout ceiling that inflated the legacy cycle is gone). Reported
      as a ratio AND the raw seconds both sides, since a ratio alone hides that the anchor cycle
      is still airtime-bound at > 3 s (PRD §6 A3 — not the ≤3 s target).

    Both records keep the honest WS0.4 metrics (delivered AND wire bytes, compression ratio,
    ``payload_airtime_share_cycle``, timeouts/collisions), so a reader sees exactly where the
    uplift comes from — and where it does NOT (a point that regresses, e.g. burst 16 pre-WS3,
    shows a cycle_ratio ≥ 1 and is reported, not hidden).
    """
    kw = dict(max_burst=max_burst, cpu_factor=cpu_factor, cfo_hz=cfo_hz, seed=seed,
              max_keydowns=max_keydowns, max_virtual_s=max_virtual_s)
    legacy = run_one_session(profile, snr4k_db, payload, streaming=False, **kw)
    stream = run_one_session(profile, snr4k_db, payload, streaming=True, **kw)
    gp_ratio = _uplift_ratio(stream.goodput_bps, legacy.goodput_bps)
    cyc_ratio = _uplift_ratio(stream.median_cycle_s, legacy.median_cycle_s)
    return {
        "operating_point": {
            "seeding": ("common random numbers across SNR points; the seed varies with the trial "
                        "index only (seed = cfg.seed + t), so points within a trial are NOT "
                        "independent and `_spread`'s min/max/iqr understate cross-SNR "
                        "variability"),
            "profile": profile, "snr4k_db": snr4k_db, "payload_bytes": len(payload),
            "max_burst": max_burst, "cpu_factor": cpu_factor, "seed": seed, "cfo_hz": cfo_hz,
        },
        "legacy": legacy.as_dict(),
        "streaming": stream.as_dict(),
        "uplift": {
            # cadence
            "legacy_cycle_s": legacy.median_cycle_s,
            "streaming_cycle_s": stream.median_cycle_s,
            "cycle_ratio": cyc_ratio,          # < 1 = faster (the good direction)
            "cycle_faster": (cyc_ratio is not None and cyc_ratio < 1.0),
            # delivered goodput
            "legacy_goodput_bps": legacy.goodput_bps,
            "streaming_goodput_bps": stream.goodput_bps,
            "goodput_ratio": gp_ratio,         # > 1 = uplift
            "goodput_higher": (gp_ratio is not None and gp_ratio > 1.0),
            # the T1 signature, both sides — the mechanism of the uplift
            "legacy_timeouts": legacy.initiator_timeouts,
            "streaming_timeouts": stream.initiator_timeouts,
            "legacy_collisions": legacy.collisions,
            "streaming_collisions": stream.collisions,
            # delivery must not regress: both bit-exact on a clean point, or the gap is flagged
            "legacy_bit_exact": legacy.bit_exact,
            "streaming_bit_exact": stream.bit_exact,
            "delivery_regressed": bool(legacy.bit_exact and not stream.bit_exact),
        },
    }


def paired_goodput_vs_snr(cfg: "SweepConfig") -> dict:
    """Paired legacy-vs-streaming delivered goodput vs SNR@4k, per profile (WS2 stage 2.6).

    The delivered-goodput half of the WS2 uplift table: for each (profile, SNR, cpu) point run
    ``goodput_trials`` seeded :func:`paired_session`s and summarise the per-seed uplift ratios
    (median + spread), so the headline "streaming delivers Nx the legacy goodput at
    (profile, SNR)" is a swept number, not a singleton (CLAUDE.md: sweep, don't sample). Burst
    is pinned at 16 to match :func:`goodput_vs_snr`'s max_burst.
    """
    payload = prose_payload(cfg.payload_bytes)
    trials = max(1, cfg.goodput_trials)
    points: list[dict] = []
    for profile in cfg.profiles:
        for snr in cfg.snr_points:
            for cpu in cfg.cpu_factors:
                pairs = [paired_session(
                    profile, snr, payload, max_burst=16, cpu_factor=cpu,
                    seed=cfg.seed + t, max_keydowns=cfg.max_keydowns,
                    max_virtual_s=cfg.max_virtual_s) for t in range(trials)]
                points.append(_paired_goodput_point(profile, snr, cpu, cfg, trials, pairs))
    return {
        "family": "paired_goodput_vs_snr",
        "operating_point": {
            "seeding": ("common random numbers across SNR points; the seed varies with the trial "
                        "index only (seed = cfg.seed + t), so points within a trial are NOT "
                        "independent and `_spread`'s min/max/iqr understate cross-SNR "
                        "variability"),
            "payload_bytes": cfg.payload_bytes, "max_burst": 16, "trials_per_point": trials,
            "cpu_factors": list(cfg.cpu_factors), "profiles": list(cfg.profiles),
            "snr_points": list(cfg.snr_points),
            "goodput_ratio_definition": "streaming delivered goodput / legacy — >1 is the uplift",
        },
        "honesty_caveat": (
            "The uplift is streaming vs OUR OWN legacy (the T1 timing defect), NOT vs the "
            "incumbents directly. Legacy = the pre-WS2 fixed-listen-window receive that cannot "
            "contain the peer's reply (every data turn times out into a retransmit + collision); "
            "streaming = reply-at-burst-end. This is the pre-WS2-vs-post-WS2 number, pre-WS4 "
            "(the anchor reply is still a full data frame — airtime-bound, so the anchor cycle "
            "stays > 3 s) and pre-WS3 (burst 16 truncates — its own boundary, cycle_vs_burst)."
        ),
        "points": points,
    }


def _paired_goodput_point(profile: str, snr: float, cpu: float, cfg: "SweepConfig",
                          trials: int, pairs: list[dict]) -> dict:
    """Summarise a paired seed sweep at one (profile, SNR, cpu) point: median + spread of ratios."""
    gp_ratios = [p["uplift"]["goodput_ratio"] for p in pairs
                 if p["uplift"]["goodput_ratio"] is not None]
    cyc_ratios = [p["uplift"]["cycle_ratio"] for p in pairs
                  if p["uplift"]["cycle_ratio"] is not None]
    legacy_gp = [p["legacy"]["goodput_bps"] for p in pairs]
    stream_gp = [p["streaming"]["goodput_bps"] for p in pairs]
    return {
        "profile": profile, "snr4k_db": snr, "cpu_factor": cpu, "trials": trials,
        "seeds": [cfg.seed + t for t in range(trials)],
        "legacy_goodput_bps": _spread(legacy_gp),
        "streaming_goodput_bps": _spread(stream_gp),
        "goodput_ratio": _spread(gp_ratios),        # _spread([]) is the honest zero-n summary
        "cycle_ratio": _spread(cyc_ratios),
        "legacy_cycle_s": _spread([p["legacy"]["median_cycle_s"] for p in pairs]),
        "streaming_cycle_s": _spread([p["streaming"]["median_cycle_s"] for p in pairs]),
        # Delivery / T1 signature both sides (the mechanism, and a regression tripwire).
        "legacy_timeouts_total": sum(p["legacy"]["initiator_timeouts"] for p in pairs),
        "streaming_timeouts_total": sum(p["streaming"]["initiator_timeouts"] for p in pairs),
        "legacy_collisions_total": sum(p["legacy"]["collisions"] for p in pairs),
        "streaming_collisions_total": sum(p["streaming"]["collisions"] for p in pairs),
        "legacy_bit_exact_rate": round(sum(p["legacy"]["bit_exact"] for p in pairs) / trials, 3),
        "streaming_bit_exact_rate": round(
            sum(p["streaming"]["bit_exact"] for p in pairs) / trials, 3),
        "delivery_regressed_any": any(p["uplift"]["delivery_regressed"] for p in pairs),
    }


def paired_cycle_vs_burst(cfg: "SweepConfig") -> dict:
    """Paired legacy-vs-streaming cadence vs burst size, at a fixed good SNR (WS2 stage 2.6).

    The cadence half of the WS2 uplift table — the headline the workstream exists for: the
    legacy re-key cadence (inflated by the T1 timeout ceiling) vs the streaming cadence
    (reply-at-burst-end). For each burst cap runs ``burst_trials`` seeded :func:`paired_session`s
    and summarises the cycle ratio (< 1 = faster) with the raw seconds both sides, plus the
    ``payload_airtime_share_cycle`` both sides (the VARA-comparable A4 metric). Burst 16 is the
    known pre-WS3 boundary — if it regresses (cycle_ratio ≥ 1 or a delivery gap) that is
    REPORTED here, not hidden (PRD §6 A1′).
    """
    payload = prose_payload(cfg.burst_payload_bytes)
    trials = max(1, cfg.burst_trials)
    points: list[dict] = []
    for burst in cfg.burst_sizes:
        for cpu in cfg.cpu_factors:
            pairs = [paired_session(
                cfg.burst_profile, cfg.burst_snr, payload, max_burst=burst, cpu_factor=cpu,
                seed=cfg.seed + t, max_keydowns=cfg.max_keydowns,
                max_virtual_s=cfg.max_virtual_s) for t in range(trials)]
            points.append(_paired_cycle_point(burst, cpu, cfg, trials, pairs))
    return {
        "family": "paired_cycle_vs_burst",
        "operating_point": {
            "seeding": ("common random numbers across SNR points; the seed varies with the trial "
                        "index only (seed = cfg.seed + t), so points within a trial are NOT "
                        "independent and `_spread`'s min/max/iqr understate cross-SNR "
                        "variability"),
            "profile": cfg.burst_profile, "snr4k_db": cfg.burst_snr,
            "payload_bytes": cfg.burst_payload_bytes, "burst_sizes": list(cfg.burst_sizes),
            "cpu_factors": list(cfg.cpu_factors), "trials_per_point": trials,
            "cycle_ratio_definition": "streaming median_cycle_s / legacy — <1 is a FASTER cadence",
            "share_definition": ("payload airtime / total cycle airtime "
                                 "(payload_airtime_share_cycle) — VARA's 85% is data/full-cycle"),
        },
        "honesty_caveat": (
            "The uplift is streaming vs OUR OWN legacy (T1). The anchor cycle stays airtime-bound "
            "at > 3 s pre-WS4 (the reply is a full data frame; PRD §6 A3 target is ≤4.6 s, NOT "
            "≤3 s at the anchor). Burst 16 is the pre-WS3 large-burst boundary; if it regresses "
            "it is reported here (cycle_ratio / delivery flags), not hidden."
        ),
        "points": points,
    }


def _paired_cycle_point(burst: int, cpu: float, cfg: "SweepConfig", trials: int,
                        pairs: list[dict]) -> dict:
    """Summarise a paired cadence seed sweep at one (burst, cpu) point: cycle ratio + raw seconds."""
    cyc_ratios = [p["uplift"]["cycle_ratio"] for p in pairs
                  if p["uplift"]["cycle_ratio"] is not None]
    return {
        "burst": burst, "cpu_factor": cpu, "profile": cfg.burst_profile,
        "snr4k_db": cfg.burst_snr, "trials": trials,
        "legacy_cycle_s": _spread([p["legacy"]["median_cycle_s"] for p in pairs]),
        "streaming_cycle_s": _spread([p["streaming"]["median_cycle_s"] for p in pairs]),
        "cycle_ratio": _spread(cyc_ratios),
        "cycle_faster_rate": round(
            sum(p["uplift"]["cycle_faster"] for p in pairs) / trials, 3),
        "legacy_payload_share_cycle": _spread(
            [p["legacy"]["payload_airtime_share_cycle"] for p in pairs]),
        "streaming_payload_share_cycle": _spread(
            [p["streaming"]["payload_airtime_share_cycle"] for p in pairs]),
        "legacy_timeouts_total": sum(p["legacy"]["initiator_timeouts"] for p in pairs),
        "streaming_timeouts_total": sum(p["streaming"]["initiator_timeouts"] for p in pairs),
        "legacy_collisions_total": sum(p["legacy"]["collisions"] for p in pairs),
        "streaming_collisions_total": sum(p["streaming"]["collisions"] for p in pairs),
        "legacy_bit_exact_rate": round(sum(p["legacy"]["bit_exact"] for p in pairs) / trials, 3),
        "streaming_bit_exact_rate": round(
            sum(p["streaming"]["bit_exact"] for p in pairs) / trials, 3),
        "delivery_regressed_any": any(p["uplift"]["delivery_regressed"] for p in pairs),
    }


def run_paired(cfg: "SweepConfig") -> dict:
    """Run BOTH paired families under one config — the WS2 uplift record (stage 2.6).

    The paired analogue of :func:`run_all`: paired goodput-vs-SNR and paired cadence-vs-burst,
    the two halves of the WS2 uplift table. Wall time per family is captured as a ratio-usable
    reference for the orchestrator only (never read into any uplift number).
    """
    out: dict = {
        "schema_version": "1.0.0",
        "generated_by": "arq/par_bench.py:run_paired",
        "label": cfg.label,
        "kind": "paired_ws2_uplift",
        "config": {k: (list(v) if isinstance(v, tuple) else v)
                   for k, v in cfg.__dict__.items()},
        "families": {},
        "wall_seconds_by_family": {},
    }
    for name, fn in (("paired_goodput_vs_snr", paired_goodput_vs_snr),
                     ("paired_cycle_vs_burst", paired_cycle_vs_burst)):
        t0 = time.time()
        out["families"][name] = fn(cfg)
        out["wall_seconds_by_family"][name] = round(time.time() - t0, 2)
    return out


def _established(a, b) -> bool:
    """Did a full CONNECT / CONNECT_ACK handshake complete — both ends?

    A handshake is TWO messages: the responder decodes the CONNECT (leaving IDLE) AND the
    initiator decodes the responder's CONNECT_ACK (leaving CONNECTING). The prior version
    checked only ``responder left IDLE`` (fixup #3) — it counted a trial where the CONNECT_ACK
    was lost forever as established, which is optimistic exactly in the low-SNR regime this
    family exists to measure (WS4 certifies establish at −17 dB@4k through it, and the
    incumbents' establish figures mean a COMPLETED handshake). So require both ends out of
    IDLE/CONNECTING: the responder past IDLE (heard the CONNECT) and the initiator past
    CONNECTING (heard the CONNECT_ACK it was waiting on).
    """
    from .turn import TurnState
    responder_up = b.sess.state is not TurnState.IDLE
    # The initiator leaves IDLE the instant it SENDS the CONNECT (state -> CONNECTING); it only
    # leaves CONNECTING when it DECODES the CONNECT_ACK. So "initiator holds its CONNECT_ACK" is
    # exactly "initiator is no longer IDLE and no longer CONNECTING".
    initiator_up = a.sess.state not in (TurnState.IDLE, TurnState.CONNECTING)
    return responder_up and initiator_up


# --------------------------------------------------------------------------- #
# Per-point sweep statistics (fixup #6: sweep, don't sample).
# --------------------------------------------------------------------------- #
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score 95% interval for a binomial proportion k/n.

    Promoted **verbatim** from ``scripts/run_conv_floor_sharpen.py:91`` (P1 G-4a) so the repo
    has one estimator for a proportion rather than two derivations of the same formula. It is
    for **proportions only** — a delivered-out-of-n, a clean-close rate. Do NOT put it on a
    cycle-time median; that is a continuous quantity and :func:`_spread` carries its interval.
    Its degenerate end (``k == n``, where the score interval is still informative but the
    familiar answer is the rule of three) is ``scripts._sweep.rule_of_three``.
    """
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


#: What ``_spread`` stamps on a one-trial point, so a singleton can never be read as a swept
#: number (CLAUDE.md: "a single point is a hypothesis, not a result").
SINGLETON_NOTE = "single realisation - not a measurement"


def _spread(values: list[float]) -> dict:
    """Median + spread of a per-point seed sweep — the summary a decision reads (CLAUDE.md).

    ``median`` is the headline (robust to the seed-lottery outliers a single sample records as
    the baseline — e.g. the ccir_moderate 600/600 @ +8 vs 0/600 @ +16 the review flagged);
    ``min``/``max``/``iqr`` carry the spread so a reader sees how much of the number is seed
    noise. ``n`` is the trial count so the point is never mistaken for a singleton again.

    Two keys added in P1 (1.8); every existing key is untouched, so no reader breaks:

    * ``ci95`` — a **normal approximation on the median** via the trial spread
      (``median +- 1.253 * z * s / sqrt(n)``, the large-sample standard error of a median for a
      roughly symmetric distribution). ``None`` below ``n = 4``, where the estimate says
      nothing. This is a **continuous** metric's interval; a proportion's is :func:`wilson`.
    * ``n_note`` — :data:`SINGLETON_NOTE` at ``n == 1``, absent otherwise.
    """
    arr = np.asarray(values, dtype=float)
    if arr.size == 0:
        return {"n": 0, "median": 0.0, "mean": 0.0, "min": 0.0, "max": 0.0, "iqr": 0.0,
                "ci95": None}
    q1, q3 = (float(np.percentile(arr, 25)), float(np.percentile(arr, 75))) if arr.size > 1 \
        else (float(arr[0]), float(arr[0]))
    med = float(np.median(arr))
    out = {
        "n": int(arr.size),
        "median": round(med, 3),
        "mean": round(float(np.mean(arr)), 3),
        "min": round(float(np.min(arr)), 3),
        "max": round(float(np.max(arr)), 3),
        "iqr": round(q3 - q1, 3),
        "ci95": None,
    }
    if arr.size >= 4:
        se = 1.2533 * float(np.std(arr, ddof=1)) / math.sqrt(arr.size)
        out["ci95"] = [round(med - 1.96 * se, 3), round(med + 1.96 * se, 3)]
    if arr.size == 1:
        out["n_note"] = SINGLETON_NOTE
    return out


# --------------------------------------------------------------------------- #
# Family 1 — delivered goodput vs SNR@4k, per profile.
# --------------------------------------------------------------------------- #
def goodput_vs_snr(cfg: SweepConfig, *, streaming: bool = False) -> dict:
    """Delivered goodput vs SNR@4k, swept per profile, CPU class, AND SEED (fixup #6).

    For each (profile, SNR, cpu_factor) runs ``goodput_trials`` seeded sessions of a prose
    payload and records the median + spread of goodput (delivered AND on-wire, fixup #2), the
    realised compression ratio, rungs used, cadence, and clean-close rate. Sweeping seeds (not
    sampling one) is what stops a seed-lottery singleton — the review flagged ccir_moderate
    delivering 600/600 at +8 dB but 0/600 at +16 dB from ONE realisation each — being recorded as
    the baseline the WS2 uplift is measured against. The headline reading is the *shape*
    (goodput climbing with SNR as the ladder unlocks faster rungs) and the *gap* to the incumbent
    curves, which on the T1 layer is the timing tax WS2 removes.

    ``streaming`` (WS2 stage 2.6) selects the receive model: ``False`` (default) is the legacy
    T1-defective baseline; ``True`` runs the reply-at-burst-end streaming path. For the DIRECT
    per-point uplift ratio, use :func:`paired_goodput_vs_snr` (both modes at the same seed);
    this single-mode form is what the standalone legacy or streaming curve is plotted from.
    """
    payload = prose_payload(cfg.payload_bytes)
    trials = max(1, cfg.goodput_trials)
    points: list[dict] = []
    for profile in cfg.profiles:
        for snr in cfg.snr_points:
            for cpu in cfg.cpu_factors:
                recs = [run_one_session(
                    profile, snr, payload, max_burst=16, cpu_factor=cpu,
                    seed=cfg.seed + t, max_keydowns=cfg.max_keydowns,
                    max_virtual_s=cfg.max_virtual_s, streaming=streaming)
                    for t in range(trials)]
                points.append(_goodput_point(profile, snr, cpu, cfg, trials, recs))
    return {
        "family": "goodput_vs_snr",
        "receive_mode": "streaming" if streaming else "legacy",
        "operating_point": {
            "seeding": ("common random numbers across SNR points; the seed varies with the trial "
                        "index only (seed = cfg.seed + t), so points within a trial are NOT "
                        "independent and `_spread`'s min/max/iqr understate cross-SNR "
                        "variability"),
            "payload_bytes": cfg.payload_bytes, "max_burst": 16, "trials_per_point": trials,
            "corpus": ("prose (natural-language); realised compression ratio recorded per point "
                       "(2.10x at 600 B, higher on larger corpora — NOT a fixed ~1.7x)"),
            "goodput_definition": "delivered_bytes * 8 / virtual_session_seconds",
            "wire_goodput_definition": ("wire_bytes (compressed, ON AIR) * 8 / virtual_session_"
                                        "seconds — the like-for-like UNCOMPRESSED-incumbent rate"),
            "receive_mode": "streaming" if streaming else "legacy (T1-defective baseline)",
            "cpu_factors": list(cfg.cpu_factors),
            "profiles": list(cfg.profiles), "snr_points": list(cfg.snr_points),
        },
        "baseline_caveat": (
            ("STREAMING (WS2, reply-at-burst-end): the T1 timeout ceiling is gone, so goodput "
             "is the post-WS2 rate. Still far below the incumbent peaks pre-WS4 (the anchor "
             "reply is a full data frame). "
             if streaming else
             "Baselines the DEFECTIVE T1 timing layer (pre-WS2). Goodput is far below the raw "
             "rung rate and the incumbent peaks BY DESIGN — the WS2 uplift is measured against "
             "this. ")
            + "RUNG0_RAW_BPS = %.0f bps is the ladder ceiling nothing beats. Two goodput "
            "columns: delivered (post-decompress, operator-visible) and WIRE (on-air bytes) — "
            "compare wire_goodput to the UNCOMPRESSED incumbent curves (fixup #2)." % RUNG0_RAW_BPS
        ),
        "points": points,
    }


def _goodput_point(profile: str, snr: float, cpu: float, cfg: SweepConfig,
                   trials: int, recs: list) -> dict:
    """Summarise a seed sweep at one (profile, SNR, cpu) point: median + spread, both goodputs."""
    delivered_gp = [r.goodput_bps for r in recs]
    wire_gp = [r.wire_goodput_bps for r in recs]
    ratios = [r.compression_ratio for r in recs if r.wire_bytes > 0]
    all_rungs = sorted({int(x) for r in recs for x in r.rungs_used})
    return {
        "profile": profile, "snr4k_db": snr, "cpu_factor": cpu, "cfo_hz": recs[0].cfo_hz,
        "payload_bytes": cfg.payload_bytes, "max_burst": 16, "trials": trials,
        "seeds": [cfg.seed + t for t in range(trials)],
        "goodput_bps": _spread(delivered_gp),          # delivered (post-decompress)
        "wire_goodput_bps": _spread(wire_gp),          # on-air (compressed) — vs uncompressed
        "compression_ratio": round(float(np.median(ratios)), 3) if ratios else 1.0,
        "bit_exact_rate": round(sum(r.bit_exact for r in recs) / trials, 3),
        "both_done_rate": round(sum(r.both_done for r in recs) / trials, 3),
        "median_cycle_s": round(float(np.median([r.median_cycle_s for r in recs])), 3),
        "rungs_used": all_rungs,
        "per_trial_delivered_bytes": [r.delivered_bytes for r in recs],
        "per_trial_wire_bytes": [r.wire_bytes for r in recs],
    }


# --------------------------------------------------------------------------- #
# Family 2 — session establishment probability vs SNR.
# --------------------------------------------------------------------------- #
def establishment_vs_snr(cfg: SweepConfig) -> dict:
    """Probability a FULL CONNECT / CONNECT_ACK handshake completes vs SNR@4k.

    ``est_trials`` seeded CONNECT-only exchanges per SNR point (a tiny payload, so the session
    is dominated by the handshake). ``p_established`` is the fraction where BOTH ends completed
    the handshake — the responder decoded the CONNECT (left IDLE) AND the initiator decoded the
    responder's CONNECT_ACK (left CONNECTING), per :func:`_established` (fixup #3: the prior
    definition counted a lost-CONNECT_ACK trial as established, half a handshake). This is the
    ladder floor's establish figure, the thing WS4's robust control mode must push down to
    −17 dB@4k (todo §7.1), and it must mean a completed handshake to compare to the incumbents'.
    """
    tiny = b"CQ FRACTOR PAR ESTABLISH TEST"   # short — the exchange is handshake-dominated
    points: list[dict] = []
    for snr in cfg.est_snr_points:
        n_est = 0
        per_trial: list[bool] = []
        for t in range(cfg.est_trials):
            a, b = build_stations(tiny, max_burst=16)
            ch = _channel_for("awgn4k", a.fs, snr, cfo_hz=8.0, seed=cfg.seed + t,
                              span_s=cfg.max_virtual_s)
            sim = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=1.0),
                               max_keydowns=cfg.max_keydowns, max_virtual_s=cfg.max_virtual_s)
            sim.run()
            ok = _established(a, b)
            per_trial.append(ok)
            n_est += int(ok)
        points.append({
            "profile": "awgn4k", "snr4k_db": snr, "trials": cfg.est_trials,
            "n_established": n_est,
            "p_established": round(n_est / cfg.est_trials, 4) if cfg.est_trials else 0.0,
            "per_trial": per_trial,
        })
    return {
        "family": "establishment_vs_snr",
        "operating_point": {
            "seeding": ("common random numbers across SNR points; the seed varies with the trial "
                        "index only (seed = cfg.seed + t), so points within a trial are NOT "
                        "independent and `_spread`'s min/max/iqr understate cross-SNR "
                        "variability"),
            "profile": "awgn4k", "trials_per_point": cfg.est_trials,
            "established_definition": ("BOTH ends completed the handshake: responder left IDLE "
                                       "(decoded CONNECT) AND initiator left CONNECTING (decoded "
                                       "CONNECT_ACK) — a full round-trip, not a half (fixup #3)"),
            "snr_points": list(cfg.est_snr_points),
        },
        "baseline_caveat": (
            "AWGN establishment on the CURRENT ladder (anchor = BPSK rung 3, breakpoint well "
            "above the incumbent floors). WS4's robust control mode is what lowers this toward "
            "P4's ~-17.5 dB establish figure; this baselines the pre-WS4 floor."
        ),
        "points": points,
    }


# --------------------------------------------------------------------------- #
# Family 3 — the dip-survival scenario.
# --------------------------------------------------------------------------- #
def _dip_trajectory(snr_high: float, snr_low: float, total_s: float) -> Callable[[float], float]:
    """SNR@4k trajectory: high for the first third, low (the dip) for the middle third, high
    again for the last third. A rectangular dip is the honest worst case for "does the session
    hold" — a gradual fade lets rate control track down; a step tests the teardown-vs-hold
    behaviour directly (the competitive verdict against us, todo §4.6)."""
    third = total_s / 3.0

    def snr_at(t: float) -> float:
        return snr_low if (third <= t < 2 * third) else snr_high
    return snr_at


def dip_survival(cfg: SweepConfig) -> dict:
    """The SNR-dip scenario: does the session hold through −4 → −12 → −4 dB@4k?

    Runs one session over a :class:`DipRadioChannel` whose SNR steps down into the dip and back.
    Reports whether the session was still alive after the dip (``held``: not torn down early),
    whether it ultimately delivered, and the delivered fraction — the behaviour todo §4.6 names
    as the current competitive gap (P4 downshifts and holds; we tear down).

    **API-gap note (surfaced in the record):** the time-varying SNR is implemented here, not in
    the 0.2 profiles API — see :class:`DipRadioChannel`.
    """
    payload = prose_payload(cfg.dip_payload_bytes)
    snr_at = _dip_trajectory(cfg.dip_snr_high, cfg.dip_snr_low, cfg.dip_seconds)
    trials = max(1, cfg.dip_trials)
    dip_end = 2.0 * cfg.dip_seconds / 3.0     # the dip is the middle third; recovery starts here
    results: list[dict] = []
    for cpu in cfg.cpu_factors:
        per_trial: list[dict] = []
        for t in range(trials):
            a, b = build_stations(payload, max_burst=16)
            ch = DipRadioChannel(a.fs, cfg.dip_profile, snr_at, cfo_hz=8.0, seed=cfg.seed + t,
                                 floor_snr_db=cfg.dip_snr_low, span_s=cfg.max_virtual_s)
            sim = _DipSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=cpu),
                          max_keydowns=cfg.max_keydowns, max_virtual_s=cfg.max_virtual_s)
            res = sim.run()
            per_trial.append(_dip_verdict(sim, res, dip_end, cfg))
        results.append(_dip_point(cpu, cfg, trials, per_trial))
    return {
        "family": "dip_survival",
        "operating_point": {
            "seeding": ("common random numbers across SNR points; the seed varies with the trial "
                        "index only (seed = cfg.seed + t), so points within a trial are NOT "
                        "independent and `_spread`'s min/max/iqr understate cross-SNR "
                        "variability"),
            "profile": cfg.dip_profile,
            "trajectory": "rectangular dip: snr_high (1st third) -> snr_low (mid) -> snr_high",
            "snr_high_db": cfg.dip_snr_high, "snr_low_db": cfg.dip_snr_low,
            "dip_seconds": cfg.dip_seconds, "payload_bytes": cfg.dip_payload_bytes,
            "trials_per_cpu": trials,
            "held_definition": ("session ALIVE past 2/3 of the trajectory (t > %.1f s) AND "
                                "post-dip delivery > 0 — trajectory-aware, so a session that "
                                "closed clean delivering nothing does NOT count as held "
                                "(fixup #4)" % dip_end),
            "post_dip_definition": ("bytes delivered AFTER the dip ends (t > %.1f s), read off "
                                    "the responder's cumulative-delivery trace" % dip_end),
        },
        "api_gap": (
            "Time-varying SNR is implemented in par_bench.DipRadioChannel, NOT in the 0.2 "
            "channel_sim.profiles API (make_profile bakes one fixed SNR). A cleaner design "
            "adds an snr_schedule hook to make_profile — flagged for the reviewer. The FADE is "
            "one persistent realisation across the whole trajectory (fixup #5); only the noise "
            "level steps with the dip."
        ),
        "baseline_caveat": (
            "Pre-WS4 the ladder has no crawl/robust mode and tears down below its BPSK "
            "breakpoint; holding through a -12 dB dip is exactly what WS4 must add. held=False "
            "here is the expected baseline, not a regression. Note the smoke session runs longer "
            "than the trajectory (snr_high past dip_seconds), so a pre-dip delivery that closes "
            "clean is NOT counted as held — post-dip delivery is required (fixup #4)."
        ),
        "points": results,
    }


class _DipSim(WallClockSim):
    """A :class:`WallClockSim` that records the responder's cumulative-delivery trace by time.

    The base ``held_through_dip`` metric was ``both_done OR delivered>0`` — it could not tell a
    session that HELD through the dip from one that DIED in it (a pre-dip delivery + clean
    teardown during the dip both read held=True; the shipped smoke record showed both_done=True
    with 0/120 delivered flagged held). WS4 §4.6's gate is "holds AND recovers", so the verdict
    needs trajectory-aware evidence (fixup #4): was the session alive past 2/3 of the trajectory,
    and did it deliver anything AFTER the dip. This subclass captures exactly that by snapshotting
    the responder's reassembled byte count at each close event, tagged with the virtual time —
    no change to the timing model, only an observation hook.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # delivery_trace: list of (t, cumulative_delivered_bytes) at each responder decode.
        # self.b is the responder (build_stations names the RESPONDER end 'b').
        self.delivery_trace: list[tuple[float, int]] = [(0.0, 0)]
        self.last_activity_t: float = 0.0

    def _close_and_decode(self, st, action, t_open, t_close):
        next_action, t_next = super()._close_and_decode(st, action, t_open, t_close)
        self.last_activity_t = max(self.last_activity_t, t_next)
        # Snapshot the responder's cumulative delivered (decompressed) bytes at this instant.
        if st is self.b:
            try:
                delivered_now = len(self.b.sess.received_data())
            except Exception:  # pragma: no cover - received_data is defensive already
                delivered_now = 0
            self.delivery_trace.append((t_next, delivered_now))
        return next_action, t_next


def _dip_verdict(sim: _DipSim, res, dip_end: float, cfg: SweepConfig) -> dict:
    """Trajectory-aware held/post-dip verdict for one dip session (fixup #4)."""
    delivered = len(res.delivered)
    # Post-dip delivery: how many more bytes were reassembled after the dip ended (t > dip_end).
    pre_dip = 0
    for t, d in sim.delivery_trace:
        if t <= dip_end:
            pre_dip = d
    post_dip_delivered = max(0, delivered - pre_dip)
    # Alive past the dip: some session activity happened after the recovery point.
    alive_past_dip = sim.last_activity_t > dip_end
    held = bool(alive_past_dip and post_dip_delivered > 0)
    return {
        "delivered_bytes": delivered, "wanted_bytes": len(res.wanted),
        "post_dip_delivered_bytes": post_dip_delivered,
        "pre_dip_delivered_bytes": pre_dip,
        "delivered_fraction": round(delivered / max(1, len(res.wanted)), 4),
        "alive_past_dip": alive_past_dip, "last_activity_s": round(sim.last_activity_t, 3),
        "bit_exact": res.bit_exact, "both_done": res.both_done,
        "held_through_dip": held,
        "keydowns": res.keydowns, "collisions": res.collisions,
        "virtual_duration_s": round(res.virtual_duration_s, 3),
    }


def _dip_point(cpu: float, cfg: SweepConfig, trials: int, per_trial: list[dict]) -> dict:
    """Summarise a dip seed sweep at one cpu leg: held rate + delivery spread (fixup #4, #6)."""
    return {
        "cpu_factor": cpu,
        "profile": cfg.dip_profile,
        "snr_high_db": cfg.dip_snr_high, "snr_low_db": cfg.dip_snr_low,
        "dip_seconds": cfg.dip_seconds, "trials": trials,
        "held_rate": round(sum(p["held_through_dip"] for p in per_trial) / trials, 3),
        "post_dip_delivered_bytes": _spread([p["post_dip_delivered_bytes"] for p in per_trial]),
        "delivered_fraction": _spread([p["delivered_fraction"] for p in per_trial]),
        "both_done_rate": round(sum(p["both_done"] for p in per_trial) / trials, 3),
        "per_trial": per_trial,
    }


# --------------------------------------------------------------------------- #
# Family 4 — cycle time + payload-airtime share vs burst size.
# --------------------------------------------------------------------------- #
def cycle_vs_burst(cfg: SweepConfig, *, streaming: bool = False) -> dict:
    """Median cycle time and payload-airtime share vs burst size, at a fixed good SNR.

    For each burst cap, runs ``burst_trials`` seeded sessions (fixup #6) and reads (a) the median
    full cycle (the initiator's re-key period) and (b) the payload-airtime share under TWO
    denominators (fixup #7): DATA airtime / total KEYED airtime, and DATA airtime / full SESSION
    time. The WS7 target (share ≥70% @ burst ≥8) sits beside VARA's 85% figure, which is
    data-over-FULL-CYCLE (5225 ms / 6067 ms, incumbent_reference.py) — so the keyed-airtime
    number (2.4x more generous here: 25.1% keyed vs 10.5% session on the shipped smoke burst-1)
    is apples-to-oranges against it. Reporting both, with the denominator stated, is the
    like-for-like par row. On the T1 layer the cycle is inflated by the timeout ceiling.

    ``streaming`` (WS2 stage 2.6) selects the receive model. For the DIRECT paired cadence
    uplift, use :func:`paired_cycle_vs_burst`; this single-mode form plots one standalone curve.
    """
    payload = prose_payload(cfg.burst_payload_bytes)
    trials = max(1, cfg.burst_trials)
    points: list[dict] = []
    for burst in cfg.burst_sizes:
        for cpu in cfg.cpu_factors:
            per_trial = [_cycle_trial(payload, burst, cpu, cfg, cfg.seed + t,
                                      streaming=streaming)
                         for t in range(trials)]
            points.append(_cycle_point(burst, cpu, cfg, trials, per_trial))
    return {
        "family": "cycle_vs_burst",
        "receive_mode": "streaming" if streaming else "legacy",
        "operating_point": {
            "seeding": ("common random numbers across SNR points; the seed varies with the trial "
                        "index only (seed = cfg.seed + t), so points within a trial are NOT "
                        "independent and `_spread`'s min/max/iqr understate cross-SNR "
                        "variability"),
            "profile": cfg.burst_profile, "snr4k_db": cfg.burst_snr,
            "payload_bytes": cfg.burst_payload_bytes, "burst_sizes": list(cfg.burst_sizes),
            "trials_per_point": trials,
            "cycle_definition": "median initiator re-key period (full cycle)",
            "share_definition_keyed": ("DATA-frame airtime / total KEYED airtime (excludes "
                                       "listen/dead time)"),
            "share_definition_session": ("DATA-frame airtime / full SESSION time (CONNECT-to-"
                                         "teardown) — the like-for-like denominator vs VARA's "
                                         "85% = data/full-cycle (fixup #7)"),
            "incumbent_share_denominator": ("VARA 85% is data_ms/cycle_ms = 5225/6067 over the "
                                            "FULL cycle; compare it to payload_share_session, "
                                            "NOT payload_share_keyed"),
        },
        "baseline_caveat": (
            "Cycle is inflated by the T1 timeout ceiling (window < reply latency). WS7 targets "
            "cycle <=3 s @ burst 1 and payload share >=70% @ burst >=8 — measure that target "
            "against payload_share_session (full-cycle denominator), the like-for-like vs the "
            "VARA 85% figure; payload_share_keyed is ~2.4x more generous (fixup #7). This "
            "baselines the pre-WS2 cadence the streaming receive must beat."
        ),
        "points": points,
    }


def _cycle_trial(payload: bytes, burst: int, cpu: float, cfg: SweepConfig, seed: int,
                 *, streaming: bool = False) -> dict:
    """One cadence session: median cycle + both payload-share denominators (fixup #7)."""
    a, b = build_stations(payload, max_burst=burst)
    ch = _channel_for(cfg.burst_profile, a.fs, cfg.burst_snr, cfo_hz=8.0, seed=seed,
                      span_s=cfg.max_virtual_s)
    sim = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=cpu),
                       max_keydowns=cfg.max_keydowns, max_virtual_s=cfg.max_virtual_s,
                       streaming=streaming)
    res = sim.run()
    data_air, total_air = _airtime_split(res)
    session_s = res.virtual_duration_s
    share_keyed = (data_air / total_air) if total_air > 0 else 0.0
    share_session = (data_air / session_s) if session_s > 0 else 0.0
    return {
        "median_cycle_s": round(res.median_cycle_s, 3),
        "payload_share_keyed": round(share_keyed, 4),
        "payload_share_session": round(share_session, 4),
        # The WallClockResult's own per-cycle share (the A4 metric, payload airtime / cycle
        # airtime); recorded alongside so a single-mode cycle row carries the VARA-comparable one.
        "payload_share_cycle": round(res.payload_airtime_share_cycle, 4),
        "data_airtime_s": round(data_air, 3), "total_airtime_s": round(total_air, 3),
        "session_s": round(session_s, 3),
        "streaming": bool(res.streaming),
        "initiator_timeouts": res.initiator_timeouts, "collisions": res.collisions,
        "delivered_bytes": len(res.delivered), "wanted_bytes": len(res.wanted),
        "bit_exact": res.bit_exact, "both_done": res.both_done, "keydowns": res.keydowns,
    }


def _cycle_point(burst: int, cpu: float, cfg: SweepConfig, trials: int,
                 per_trial: list[dict]) -> dict:
    """Summarise a cadence seed sweep at one (burst, cpu) point: median + spread (fixup #6, #7)."""
    return {
        "burst": burst, "cpu_factor": cpu,
        "profile": cfg.burst_profile, "snr4k_db": cfg.burst_snr, "trials": trials,
        "median_cycle_s": _spread([p["median_cycle_s"] for p in per_trial]),
        "payload_share_keyed": _spread([p["payload_share_keyed"] for p in per_trial]),
        "payload_share_session": _spread([p["payload_share_session"] for p in per_trial]),
        "bit_exact_rate": round(sum(p["bit_exact"] for p in per_trial) / trials, 3),
        "both_done_rate": round(sum(p["both_done"] for p in per_trial) / trials, 3),
        "per_trial": per_trial,
    }


def _airtime_split(res) -> tuple[float, float]:
    """(DATA-frame airtime, total keyed airtime) read off the timeline's tx events.

    Every ``tx`` event carries ``airtime_s`` and its frame ``types``; a burst is counted as
    DATA airtime when any frame in it is DATA (a burst is control-only or data-only by the
    mixed-burst rule in :meth:`arq.link.AdaptiveLink.transmit`, so this is exact). The share is
    the payload-airtime metric of the WS7 par table.
    """
    data_air = 0.0
    total_air = 0.0
    for ev in res.timeline:
        if ev.kind != "tx":
            continue
        air = float(ev.detail.get("airtime_s", 0.0))
        total_air += air
        if "DATA" in (ev.detail.get("types") or []):
            data_air += air
    return data_air, total_air


# --------------------------------------------------------------------------- #
# Orchestration + runtime estimation.
# --------------------------------------------------------------------------- #
def run_all(cfg: SweepConfig) -> dict:
    """Run all four families under one config and return the combined record.

    Wall-clock timing is captured per family as a **ratio-usable** number (seconds on this box,
    reported only so the orchestrator can extrapolate the full-sweep cost from the smoke leg —
    NEVER read into any delivered goodput/cadence figure, per CLAUDE.md timing discipline)."""
    out: dict = {
        "schema_version": "1.0.0",
        "generated_by": "arq/par_bench.py",
        "label": cfg.label,
        "config": {k: (list(v) if isinstance(v, tuple) else v)
                   for k, v in cfg.__dict__.items()},
        "families": {},
        "wall_seconds_by_family": {},
    }
    for name, fn in (("goodput_vs_snr", goodput_vs_snr),
                     ("establishment_vs_snr", establishment_vs_snr),
                     ("dip_survival", dip_survival),
                     ("cycle_vs_burst", cycle_vs_burst)):
        t0 = time.time()
        out["families"][name] = fn(cfg)
        out["wall_seconds_by_family"][name] = round(time.time() - t0, 2)
    return out


def _family_point_count(cfg: SweepConfig) -> dict[str, int]:
    """How many wall-clock sessions each family runs under ``cfg`` — the extrapolation basis.

    Now includes the per-point seed-sweep multipliers (fixup #6): goodput runs
    ``goodput_trials`` seeds per (profile, SNR, cpu) point, dip ``dip_trials`` per cpu leg,
    cycle ``burst_trials`` per (burst, cpu) point — so the runtime estimate tracks the real cost.
    """
    return {
        "goodput_vs_snr": (len(cfg.profiles) * len(cfg.snr_points) * len(cfg.cpu_factors)
                           * max(1, cfg.goodput_trials)),
        "establishment_vs_snr": len(cfg.est_snr_points) * cfg.est_trials,
        "dip_survival": len(cfg.cpu_factors) * max(1, cfg.dip_trials),
        "cycle_vs_burst": len(cfg.burst_sizes) * len(cfg.cpu_factors) * max(1, cfg.burst_trials),
    }


def estimate_full_runtime_ratio(smoke_record: dict, full_cfg: SweepConfig = FULL,
                                smoke_cfg: SweepConfig = SMOKE) -> dict:
    """Extrapolate the FULL-sweep runtime from a completed SMOKE run, as a **ratio**.

    Per CLAUDE.md ("timing is a ratio, never a budget") the number reported is *how many times
    longer the full sweep is than the smoke leg*, computed from the per-family session counts
    and the smoke leg's measured per-session wall time. The absolute-seconds estimate is a
    convenience for the orchestrator only — labelled host-specific, never a claim about the Pi
    or the port. A full session is also larger (bigger payload, more retries) than a smoke
    one, so this is a **lower bound** on the full cost; that caveat rides the record.
    """
    smoke_pts = _family_point_count(smoke_cfg)
    full_pts = _family_point_count(full_cfg)
    smoke_wall = smoke_record.get("wall_seconds_by_family", {})
    per_family: dict[str, dict] = {}
    total_ratio_num = 0.0
    total_smoke = 0.0
    for fam in smoke_pts:
        s_wall = float(smoke_wall.get(fam, 0.0))
        s_n = max(1, smoke_pts[fam])
        f_n = full_pts[fam]
        per_session = s_wall / s_n
        est_full_s = per_session * f_n
        per_family[fam] = {
            "smoke_sessions": s_n, "full_sessions": f_n,
            "smoke_wall_s": round(s_wall, 2),
            "per_session_wall_s": round(per_session, 3),
            "point_count_ratio": round(f_n / s_n, 2),
            "est_full_wall_s_lower_bound": round(est_full_s, 1),
        }
        total_ratio_num += est_full_s
        total_smoke += s_wall
    return {
        "note": (
            "Ratios and a LOWER-BOUND absolute estimate (full sessions are larger than smoke "
            "ones: bigger payload + more retries). Absolute seconds are host-specific (this "
            "dev container, BLAS pinned); a RATIO per CLAUDE.md, never a Pi/port claim."
        ),
        "per_family": per_family,
        "total_est_full_wall_s_lower_bound": round(total_ratio_num, 1),
        "total_smoke_wall_s": round(total_smoke, 2),
        "overall_ratio_lower_bound": round(total_ratio_num / total_smoke, 2)
        if total_smoke > 0 else None,
    }
