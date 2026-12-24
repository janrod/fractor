"""Two-node sound-card loopback — the staging step between the pure sim and RF.

The validated chain so far is either pure software (WAV files through a simulated
channel, ``scripts/run_wav_loopback.py``) or the still-untested real radio path. This
module is the rung in between: **two real sound cards wired by an audio cable** (node
A line-out → node B line-in, and back), with the channel *injected in software*. It
exercises everything the WAV sim cannot — the real DAC→cable→ADC analog path, two
**independent sample clocks** (the two cards drift ppm apart, exactly as two radios
do), quantisation, DC offset and level/clipping — while keeping the noise controlled
so we can dial a target SNR@4kHz and check the modem closes at depth over real audio,
*before* a radio and its RF impairments enter the picture.

Two nodes, each an ordinary :class:`~radio.hardware.AudioDevice` station (this is the
same station model as ``run_live_station``; a Raspberry Pi 4 with a USB codec is the
intended node — and the project's Phase 3 target, so this doubles as real-platform
bring-up). No radio, so no PTT: a bare cable is always "live", and the half-duplex
turn-taking is the ARQ protocol's job. :class:`NullRig` stands in for the rig.

Noise injection (:func:`inject_snr4k`) adds calibrated AWGN to the *recording* so the
per-symbol SNR at a chosen SNR@4kHz matches the sim and the passband bench — the same
"dB @ 4 kHz" real-audio convention as :mod:`modem.fsk_passband` and :mod:`modem.snr`.
Because a wired loopback is nearly noiseless, essentially all the noise the decoder
sees is what we inject, so the target SNR is what the modem actually experiences.
"""

from __future__ import annotations

import numpy as np

from dataclasses import dataclass

from modem.fsk_floor import REF_BW

from .hardware import Rig

__all__ = ["NullRig", "estimate_burst_power", "inject_snr4k",
           "make_tone", "ToneResult", "analyze_tone",
           "measure_tone_freq", "clock_offset_ppm"]


class NullRig(Rig):
    """A rig that does nothing — for a bare audio-cable loopback (no PTT/CAT).

    A cable carries audio whether or not anyone "keys", so PTT is a no-op here; the
    class exists so the same station code that drives :class:`~radio.hardware.RigctlRig`
    over a radio runs unchanged over a cable.
    """

    def ptt(self, on: bool) -> None:  # noqa: D401 - intentional no-op
        pass


def estimate_burst_power(audio: np.ndarray, sps: int) -> float:
    """Robustly estimate the modem-burst power in a recording that has silence.

    A cable recording is [leading gap | burst | trailing gap]; the gaps would drag a
    plain mean-square down. Split into symbol-length blocks and average the power of
    only the *active* blocks — those above a quarter of the peak block power, which
    cleanly separates the burst from the silence on the near-clean cable recording
    this runs on (before noise injection). Falls back to the plain mean-square for a
    too-short or all-silent recording.
    """
    audio = np.asarray(audio, dtype=float)
    if audio.size < 2 * sps:
        return float(np.mean(audio**2)) if audio.size else 0.0
    nb = audio.size // sps
    blocks = audio[: nb * sps].reshape(nb, sps)
    p = np.mean(blocks**2, axis=1)
    thr = 0.25 * float(p.max())
    active = p[p >= thr]
    return float(np.mean(active)) if active.size else float(np.mean(p))


def inject_snr4k(
    audio: np.ndarray,
    fs: float,
    snr4k_db: float,
    *,
    sps: int | None = None,
    signal_power: float | None = None,
    seed: int | None = None,
) -> tuple[np.ndarray, float]:
    """Add calibrated real-audio AWGN to hit a target SNR @ 4 kHz on a recording.

    Returns ``(noisy_audio, noise_var)``. The noise variance uses the real-audio
    convention (the ``fs/2`` one-sided factor, matching
    :meth:`modem.fsk_passband.FSKPassband.noise_var_for_snr4k` and
    :func:`modem.snr.estimate_snr4k_db`):

        σ² = S · (fs/2) / (ref_bw · 10^(snr/10)),

    with ``S`` the recorded **burst** power (estimated via :func:`estimate_burst_power`
    unless given explicitly). ``noise_var`` is returned so the caller can hand it to
    the floor-mode demod for a correctly-scaled LLR (as the passband bench does).
    """
    audio = np.asarray(audio, dtype=float)
    if signal_power is None:
        signal_power = (estimate_burst_power(audio, sps) if sps
                        else float(np.mean(audio**2)))
    noise_var = signal_power * (fs / 2.0) / (REF_BW * 10 ** (snr4k_db / 10))
    rng = np.random.default_rng(seed)
    noisy = audio + np.sqrt(noise_var) * rng.standard_normal(audio.size)
    return noisy, noise_var


# --------------------------------------------------------------------------- #
# Tone check — the first bench command: is OUT wired to IN, and are levels sane?
# --------------------------------------------------------------------------- #
def make_tone(freq_hz: float, seconds: float, fs: float, amplitude: float = 0.3) -> np.ndarray:
    """A pure sinusoid for the audio-path check. Low default amplitude (−10 dBFS)
    so a hot Digirig output doesn't pin the far-end input on the first try."""
    n = int(round(seconds * fs))
    t = np.arange(n) / fs
    return amplitude * np.sin(2 * np.pi * freq_hz * t)


@dataclass
class ToneResult:
    """What the receiver heard: enough to confirm the wiring and set the gain."""

    peak_hz: float       # frequency of the strongest bin (should ≈ the sent tone)
    level_dbfs: float    # tone amplitude in dBFS (0 = full scale; aim for −20..−6)
    tone_snr_db: float   # tone power vs the rest of the spectrum (path is connected?)
    clipping: bool       # any sample within 1 % of full scale (turn the level down)


def analyze_tone(recording: np.ndarray, fs: float, expected_hz: float | None = None) -> ToneResult:
    """Measure a recorded tone: peak frequency, level (dBFS), and tone-to-rest SNR.

    A connected OUT→IN path with a matching ``peak_hz`` and a healthy ``tone_snr_db``
    means the crossover is right; ``level_dbfs`` and ``clipping`` set the gain (aim
    for roughly −20…−6 dBFS, never clipping). Frequency-domain so a noisy or
    DC-offset path still reads cleanly.
    """
    x = np.asarray(recording, dtype=float)
    x = x - np.mean(x)  # drop DC offset (common on a direct-coupled cable)
    n = x.size
    if n < 8:
        return ToneResult(0.0, -np.inf, -np.inf, False)
    win = np.hanning(n)
    X = np.abs(np.fft.rfft(x * win))
    freqs = np.fft.rfftfreq(n, 1.0 / fs)
    k = int(np.argmax(X))
    # Coherent-gain-corrected amplitude estimate for the peak sinusoid.
    peak_amp = 2.0 * X[k] / np.sum(win)
    level_dbfs = 20.0 * np.log10(peak_amp + 1e-12)
    rest = X.copy()
    lo, hi = max(0, k - 2), min(X.size, k + 3)
    rest[lo:hi] = 0.0  # exclude the tone lobe
    tone_snr_db = 10.0 * np.log10((X[k] ** 2 + 1e-12) / (np.mean(rest ** 2) + 1e-12))
    clipping = bool(np.max(np.abs(recording)) >= 0.99)
    return ToneResult(float(freqs[k]), float(level_dbfs), float(tone_snr_db), clipping)


def measure_tone_freq(recording: np.ndarray, fs: float,
                      approx_hz: float | None = None) -> float:
    """Precise frequency (Hz) of a recorded tone — for the two-card clock-offset check.

    ``analyze_tone``'s ``peak_hz`` is only bin-accurate (fs/N); the sample-clock offset
    between two sound cards is tens of ppm, far finer than a bin. This recovers the tone
    frequency to a small fraction of a bin by **complex demodulation + phase-slope**:
    mix the recording down by ``approx_hz`` and linear-fit the unwrapped phase of the
    baseband — its slope is the residual frequency, so ``f = approx_hz + slope/2π``. With
    ``approx_hz`` unknown, falls back to a parabolic interpolation of the FFT peak.
    """
    x = np.asarray(recording, dtype=float)
    n = x.size
    if n < 16:
        return 0.0
    x = x - np.mean(x)
    if approx_hz is None:
        win = np.hanning(n)
        X = np.abs(np.fft.rfft(x * win))
        k = int(np.argmax(X))
        if 0 < k < X.size - 1:  # parabolic interpolation on the log-magnitude peak
            a, b, c = np.log(X[k - 1] + 1e-12), np.log(X[k] + 1e-12), np.log(X[k + 1] + 1e-12)
            delta = 0.5 * (a - c) / (a - 2 * b + c + 1e-12)
        else:
            delta = 0.0
        return float((k + delta) * fs / n)
    # Complex demod at approx_hz, low-pass by decimating the analytic phase, fit slope.
    from scipy.signal import hilbert  # noqa: PLC0415
    t = np.arange(n) / fs
    bb = hilbert(x) * np.exp(-2j * np.pi * approx_hz * t)  # baseband residual
    # Trim the transient edges; use the central, settled portion.
    lo, hi = n // 10, n - n // 10
    ph = np.unwrap(np.angle(bb[lo:hi]))
    tt = t[lo:hi]
    slope = np.polyfit(tt, ph, 1)[0]  # rad/s
    return float(approx_hz + slope / (2 * np.pi))


def clock_offset_ppm(sent_hz: float, measured_hz: float) -> float:
    """Sample-clock offset (ppm) between the play and record cards, from a tone.

    A tone generated at ``sent_hz`` on card A's DAC and measured at ``measured_hz`` on
    card B's ADC differs by the *combined* fractional rate error of the two clocks (their
    DAC and ADC timebases). ``ppm = (measured/sent − 1)·1e6``. The modem's pilot-aided
    timing tracker is validated to ±1500 ppm (docs/archive/acquisition_progress.md), so a bench
    reading well inside that is comfortably trackable.
    """
    if sent_hz <= 0:
        return 0.0
    return (measured_hz / sent_hz - 1.0) * 1e6
