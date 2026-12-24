"""HackRF IQ helpers — generate a TX test signal, read back an RX capture.

The HackRF's on-the-wire sample format is **interleaved signed 8-bit I,Q** (``int8``,
one byte I then one byte Q, full scale ±127). ``hackrf_transfer -t file.iq`` streams
such a file out; ``-r file.iq`` records one. This module is the bridge between that raw
format and the DSP: build a known CW tone to transmit for the link/level checks, and
turn a recording back into complex samples to measure its power and tone SNR.

Everything here is pure NumPy and hardware-free, so the analysis is unit-tested in the
cloud; the operator runs ``hackrf_transfer`` on the bench hosts (the real bench ran on
Macs at 915 MHz — see ``docs/bench_results/ota_915_hackrf2hackrf_2026-08-22.md``) and
feeds the captured ``.iq`` file back through :func:`analyze_capture`.

Note on levels: a HackRF RX capture is **uncalibrated** — its dBFS is relative to the
ADC full scale, not an absolute dBm. That is fine for what these checks need (is the
link there? what is the tone-to-noise ratio? is the front end clipping?); the *safety*
bound is the computed free-space guarantee in :mod:`radio.hackrf`, never a reading off
the RX. Do not treat capture dBFS as dBm.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = [
    "FULL_SCALE",
    "make_cw_iq",
    "iq_bytes_to_complex",
    "complex_to_iq_bytes",
    "audio_to_iq",
    "iq_to_audio",
    "CaptureStats",
    "analyze_capture",
]

#: HackRF 8-bit sample full-scale magnitude (samples are int8 in [−127, +127]).
FULL_SCALE = 127.0


def make_cw_iq(
    freq_offset_hz: float,
    seconds: float,
    sample_rate: float,
    amplitude: float = 0.25,
) -> bytes:
    """A complex exponential (CW tone) at ``freq_offset_hz`` from the center, as HackRF
    int8 interleaved IQ bytes — the transmit test signal for the level/link checks.

    ``amplitude`` is a fraction of full scale (0–1); keep it modest (≤0.5) so the DAC
    never clips even before the (separate, hardware) TX gain. A single clean tone makes
    the received level and tone-to-noise trivial to read on the far side.
    """
    n = int(round(seconds * sample_rate))
    t = np.arange(n) / sample_rate
    z = np.exp(2j * np.pi * freq_offset_hz * t)
    return complex_to_iq_bytes(np.clip(amplitude, 0.0, 1.0) * z)


def complex_to_iq_bytes(z: np.ndarray) -> bytes:
    """Complex samples in the unit disk → HackRF int8 interleaved IQ bytes.

    Real/imag are scaled by :data:`FULL_SCALE` and rounded to int8. Values outside the
    unit disk are clipped to ±full-scale (a loud sample can't wrap to a small one).
    """
    z = np.asarray(z, dtype=complex)
    iq = np.empty(2 * z.size, dtype=np.int8)
    iq[0::2] = np.clip(np.round(z.real * FULL_SCALE), -127, 127).astype(np.int8)
    iq[1::2] = np.clip(np.round(z.imag * FULL_SCALE), -127, 127).astype(np.int8)
    return iq.tobytes()


def iq_bytes_to_complex(raw: bytes | np.ndarray) -> np.ndarray:
    """HackRF int8 interleaved IQ → complex samples normalised to the unit full scale.

    Inverse of :func:`complex_to_iq_bytes`. An odd-length buffer (a truncated capture)
    drops its dangling final byte rather than raising.
    """
    a = np.frombuffer(raw, dtype=np.int8) if isinstance(raw, (bytes, bytearray)) \
        else np.asarray(raw, dtype=np.int8)
    if a.size % 2:
        a = a[:-1]
    return (a[0::2].astype(np.float64) + 1j * a[1::2].astype(np.float64)) / FULL_SCALE


def _resample(x: np.ndarray, fs_in: float, fs_out: float) -> np.ndarray:
    """Rational resample fs_in -> fs_out (reduced integer up/down), a no-op if equal."""
    if int(round(fs_in)) == int(round(fs_out)):
        return np.asarray(x, dtype=float)
    from math import gcd  # noqa: PLC0415
    from scipy.signal import resample_poly  # noqa: PLC0415

    a, b = int(round(fs_out)), int(round(fs_in))
    g = gcd(a, b)
    return resample_poly(np.asarray(x, dtype=float), a // g, b // g)


def audio_to_iq(
    audio: np.ndarray,
    audio_fs: float,
    sample_rate: float,
    if_offset_hz: float,
    amplitude: float = 0.5,
) -> bytes:
    """Real modem audio -> HackRF int8 IQ, resampled up and shifted to an IF offset.

    The modem's over-the-air waveform is a *real* passband audio burst (FSK tones, or a
    BPSK carrier). To carry it on the complex IQ SDR we (1) resample from the modem rate
    to the HackRF ``sample_rate`` and (2) multiply by ``exp(j2π·if_offset·t)`` so the
    audio sits at a nonzero IF, clear of the HackRF's DC / LO-leakage spike at band
    center. The result is normalised into the unit disk at ``amplitude`` of full scale
    (headroom before the separate hardware TX gain). See :func:`iq_to_audio` for the
    inverse; the ``if_offset`` is a private convention both ends share, unrelated to the
    RF carrier offset between two radios (that is CFO, handled by the modem acquisition).
    """
    up = _resample(audio, audio_fs, sample_rate)
    t = np.arange(up.size) / sample_rate
    z = up * np.exp(2j * np.pi * if_offset_hz * t)
    peak = float(np.max(np.abs(z))) if z.size else 0.0
    if peak > 0:
        z = z * (np.clip(amplitude, 0.0, 1.0) / peak)
    return complex_to_iq_bytes(z)


def iq_to_audio(
    raw: bytes | np.ndarray,
    sample_rate: float,
    audio_fs: float,
    if_offset_hz: float,
) -> np.ndarray:
    """HackRF IQ capture -> real modem audio: shift the IF down, phase-align, resample.

    Inverse of :func:`audio_to_iq`. After shifting the IF band back to baseband the
    signal is ``a(t)·exp(jφ)`` for the *original real* audio ``a`` and a constant carrier
    phase ``φ`` (constant because, with a shared reference, there is no residual carrier
    offset over the burst). Since ``a`` is real, ``φ`` is recovered as
    ``½·angle(Σ z²)`` — the rotation that makes the band maximally real — and removed, so
    the real part is ``a(t)`` up to a sign, with no phase-null. (With an *un*-shared clock
    there is a residual carrier offset here; that is coarse CFO for the modem/acquisition
    to remove, not this function's job.) Finally resample back to the modem rate.
    """
    z = iq_bytes_to_complex(raw)
    if z.size == 0:
        return np.zeros(0)
    t = np.arange(z.size) / sample_rate
    bb = z * np.exp(-2j * np.pi * if_offset_hz * t)
    phi = 0.5 * float(np.angle(np.sum(bb ** 2)))
    a = np.real(bb * np.exp(-1j * phi))
    return _resample(a, sample_rate, audio_fs)


@dataclass(frozen=True)
class CaptureStats:
    """What a recording tells us about the link (all levels relative to full scale)."""

    n_samples: int
    power_dbfs: float       # mean power, dB relative to full scale
    peak_dbfs: float        # peak sample magnitude (dBFS) — clip watch
    clipping: bool          # any sample at/above ~99 % of full scale
    tone_offset_hz: float   # frequency of the strongest bin (baseband offset)
    tone_snr_db: float      # tone power vs the rest of the spectrum (link present?)


def analyze_capture(raw: bytes | np.ndarray, sample_rate: float,
                    expected_offset_hz: float | None = None,
                    search_hz: float = 15000.0) -> CaptureStats:
    """Measure a HackRF RX capture: power, peak/clip, and the received tone SNR.

    A healthy radiated link check shows the transmitted tone as a clear spectral peak
    (high ``tone_snr_db``) at the expected offset, a ``power_dbfs`` comfortably below 0
    (not clipping), and ``clipping`` False. A dead link is broadband noise with no peak
    (``tone_snr_db`` near 0). The absolute dBFS is *not* dBm — see the module note.
    """
    z = iq_bytes_to_complex(raw)
    n = z.size
    if n < 8:
        return CaptureStats(n, -np.inf, -np.inf, False, 0.0, 0.0)
    mag = np.abs(z)
    power_dbfs = 10.0 * np.log10(float(np.mean(mag ** 2)) + 1e-20)
    peak = float(mag.max())
    peak_dbfs = 20.0 * np.log10(peak + 1e-20)
    clipping = bool(peak >= 0.99)
    # Spectrum: full complex FFT (positive and negative offsets are distinct for IQ).
    win = np.hanning(n)
    Z = np.abs(np.fft.fftshift(np.fft.fft(z * win)))
    freqs = np.fft.fftshift(np.fft.fftfreq(n, 1.0 / sample_rate))
    # Exclude the HackRF's DC / LO-leakage spike at band centre (|f| < dc_guard). It is
    # an artifact present in EVERY capture (a strong, sharp peak at 0 Hz even with no
    # transmit), and would masquerade as the received tone — which by design sits at a
    # nonzero IF (+50 kHz), well outside this guard. Without this, a dead link reads as a
    # +80 dB "tone" at 0 Hz (verified on a no-transmit baseline).
    dc_guard_hz = 5000.0
    off_dc = np.abs(freqs) >= dc_guard_hz
    # If we know where our tone should be (a nonzero IF), search ONLY a window around it.
    # The 2.45 GHz ISM band is crowded (WiFi/BT) — a global argmax reports whatever ambient
    # emitter is strongest, not our tone. Restricting to the expected offset makes the check
    # answer the right question: "did *our* +50 kHz tone arrive?"
    if expected_offset_hz is not None:
        off_dc &= np.abs(freqs - expected_offset_hz) <= search_hz
    Zs = np.where(off_dc, Z, 0.0)
    if not off_dc.any():
        return CaptureStats(n, power_dbfs, peak_dbfs, clipping, 0.0, 0.0)
    k = int(np.argmax(Zs))
    tone_offset = float(freqs[k])
    # Noise reference: the searched region (off-DC, or the expected-offset window) minus the
    # tone lobe — a local floor, so a strong ambient emitter elsewhere doesn't skew the SNR.
    rest_mask = off_dc.copy()
    rest_mask[max(0, k - 2):min(rest_mask.size, k + 3)] = False
    denom = float(np.mean(Z[rest_mask] ** 2)) if rest_mask.any() else 0.0
    tone_snr = 10.0 * np.log10((Z[k] ** 2 + 1e-20) / (denom + 1e-20))
    return CaptureStats(n, power_dbfs, peak_dbfs, clipping, tone_offset, float(tone_snr))
