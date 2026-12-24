"""SDR IQ capture -> modem passband audio: the RX front end for a real-radio link.

When the receiver is an SDR (RSPdx, AirSpy HF+, RTL-SDR, HackRF) rather than a radio's
headphone jack, the SDR hands us **complex IQ** around a tuned centre frequency. The modem
RX (:class:`modem.otalink.OTALink` / :class:`modem.split_baud.SplitBaudLink`) wants the
**real passband audio** the transmitting SSB radio put on the air. This module bridges them.

The physics: an **SSB (USB)** transmitter sends ``Re{z(t)·e^{j2π f_dial t}}`` where
``z = a + j·â`` is the *analytic* signal of the audio ``a(t)`` (â = Hilbert). So the SDR's
complex baseband of that signal, once the dial is shifted to 0 Hz, **is** ``z(t)`` — and the
audio is simply ``a(t) = Re(z(t))``. LSB is the mirror (conjugate). Any residual radio-LO vs
SDR-LO offset shows up as a small carrier offset in ``a(t)`` — a CFO the modem's own
acquisition removes, so ``tune_hz`` only has to land within the modem's CFO range (tens of Hz).

Pure NumPy/SciPy and hardware-free, so the demod is unit-tested against a synthesized capture;
the operator runs ``rx_sdr``/``airspy_rx``/``rtl_sdr`` to make the ``.iq`` file (see
``scripts/sdr_capture_decode.py`` for the capture commands).
"""
from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

__all__ = ["sdr_iq_to_audio", "read_iq", "read_iq_wav", "gps_timestamps",
           "capture_continuity", "contiguous_runs", "longest_contiguous_run",
           "coarse_tune_hz"]


def sdr_iq_to_audio(iq: np.ndarray, sdr_fs: float, audio_fs: float,
                    tune_hz: float = 0.0, usb: bool = True) -> np.ndarray:
    """SDR complex IQ -> real modem passband audio (SSB demodulation + decimation).

    Parameters
    ----------
    iq:
        Complex baseband from the SDR (centred at the SDR's tuned frequency).
    sdr_fs, audio_fs:
        SDR sample rate and the modem audio rate to resample to (48 kHz turbo / 8 kHz floor).
    tune_hz:
        Frequency of the SSB signal's suppressed carrier (the "dial") relative to the SDR
        centre. Only needs to be within the modem's CFO capture range; the residual is
        removed by the modem's acquisition.
    usb:
        Upper sideband (True) or lower (False).
    """
    from math import gcd  # noqa: PLC0415
    from scipy.signal import resample_poly  # noqa: PLC0415

    iq = np.asarray(iq, dtype=complex)
    t = np.arange(iq.size)
    bb = iq * np.exp(-2j * np.pi * tune_hz * t / sdr_fs)  # dial -> 0 Hz
    if not usb:
        bb = np.conj(bb)  # LSB: the wanted sideband mirrors to [0, +BW)
    # Decimate to the audio rate (the resampler's anti-alias filter is the audio-band LPF).
    a, b = int(round(audio_fs)), int(round(sdr_fs))
    g = gcd(a, b)
    audio_c = resample_poly(bb, a // g, b // g)
    # a(t) = Re(analytic); the passband modem audio the transmitting radio put on the air.
    return np.real(audio_c)


def coarse_tune_hz(iq: np.ndarray, sdr_fs: float, search_hz: float = 4000.0,
                   audio_bw: float = 3000.0) -> float:
    """Estimate the SSB signal's dial offset from the SDR centre (energy-based).

    The SSB signal's energy sits in a one-sided ``audio_bw`` block starting at the dial. Slide a
    one-sided window over the spectrum within ``±search_hz`` and find the block holding the most
    energy — a coarse tune to bring the modem within its own CFO range.

    The window (``audio_bw``≈3 kHz) is deliberately wider than the occupied signal (~2.4 kHz), so a
    *band* of window positions all capture essentially the full energy — a flat plateau, not a sharp
    peak. Returning ``argmax`` picks a noise-dependent point in that plateau (it drifted ~120 Hz
    between constellations and broke 16-QAM acquisition). The plateau **midpoint** centres the window
    on the signal, which is the dial itself — stable across constellations and noise realizations.
    """
    iq = np.asarray(iq, dtype=complex)
    n = iq.size
    if n < 16:
        return 0.0
    P = np.abs(np.fft.fftshift(np.fft.fft(iq * np.hanning(n)))) ** 2
    f = np.fft.fftshift(np.fft.fftfreq(n, 1.0 / sdr_fs))
    df = f[1] - f[0]
    w = max(1, int(round(audio_bw / df)))
    band = np.where(np.abs(f) <= search_hz)[0]
    offs = f[band]
    es = np.array([P[i:i + w].sum() for i in band])
    # The centre of the plateau (window positions within 3% of the peak) is the dial. Take the
    # CONTIGUOUS run around the peak, not all offsets over threshold — a disconnected in-band spur
    # forms a second plateau, and a median over both lands in the empty gap between them (seen as a
    # ~200 Hz mislock). Extend left/right from the argmax while still above threshold, return midpoint.
    peak = int(np.argmax(es))
    thr = 0.97 * es[peak]
    lo = hi = peak
    while lo > 0 and es[lo - 1] >= thr:
        lo -= 1
    while hi < es.size - 1 and es[hi + 1] >= thr:
        hi += 1
    return float(0.5 * (offs[lo] + offs[hi]))


def read_iq(path: str, fmt: str = "cf32") -> np.ndarray:
    """Read a raw interleaved-IQ capture file into complex samples.

    ``fmt``: ``cf32`` (float32 I,Q — rx_sdr/airspy default), ``cs16`` (int16 I,Q — SDRuno /
    rx_sdr CS16, /32768), or ``cu8`` (uint8, RTL-SDR, centred at 127.5).
    """
    if fmt == "cf32":
        a = np.fromfile(path, dtype=np.float32)
        a = a[: a.size // 2 * 2]
        return a[0::2].astype(np.float64) + 1j * a[1::2].astype(np.float64)
    if fmt == "cs16":
        a = np.fromfile(path, dtype=np.int16).astype(np.float64) / 32768.0
        a = a[: a.size // 2 * 2]
        return a[0::2] + 1j * a[1::2]
    if fmt == "cu8":
        a = (np.fromfile(path, dtype=np.uint8).astype(np.float64) - 127.5) / 127.5
        a = a[: a.size // 2 * 2]
        return a[0::2] + 1j * a[1::2]
    raise ValueError(f"unknown IQ format {fmt!r} (cf32|cs16|cu8)")


# --------------------------------------------------------------------------- #
# KiwiSDR capture files (docs/reference/prd_channel_sounding.md §4)
# --------------------------------------------------------------------------- #
def read_iq_wav(path: str | Path) -> tuple[np.ndarray, float]:
    """Read a kiwirecorder IQ .wav as complex IQ, returning ``(iq, fs)``.

    ``kiwirecorder -w`` does NOT write one ``data`` chunk. It writes one
    ``kiwi``+``data`` **pair per block** — a 90 s capture measured here held
    2119 pairs — so a reader that keeps the last ``data`` it sees returns the
    final 512 samples of a million and reports them as the whole record. That
    failure is quiet: the estimators still produce numbers, and a 0.04 s
    "capture" yields a confident Doppler shift.

    So: walk every chunk, concatenate all ``data``, and return the lot. The
    per-block ``kiwi`` chunks carry the GNSS timestamps; :func:`gps_timestamps`
    reads them.
    """
    raw = Path(path).read_bytes()
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError(f"{path} is not a RIFF/WAVE file")
    pos, fmt, blocks = 12, None, []
    while pos + 8 <= len(raw):
        cid, size = struct.unpack_from("<4sI", raw, pos)
        body = raw[pos + 8: pos + 8 + size]
        if cid == b"fmt ":
            # A recorder killed mid-write (or a lying size field) leaves a short fmt body;
            # reject it on the documented ValueError path, not as a struct.error (T9 fuzz).
            if len(body) < 16:
                raise ValueError(f"{path} has a truncated fmt chunk ({len(body)} B < 16)")
            fmt = struct.unpack_from("<HHIIHH", body, 0)
        elif cid == b"data":
            blocks.append(body)
        pos += 8 + size + (size & 1)  # chunks are word-aligned
    if fmt is None or not blocks:
        raise ValueError(f"{path} lacks a fmt or data chunk")
    _tag, channels, rate, _bps, _align, bits = fmt
    if channels != 2 or bits != 16:
        raise ValueError(f"expected 2-channel 16-bit IQ, got {channels}ch/{bits}bit")
    data = b"".join(blocks)
    samples = np.frombuffer(data[: (len(data) // 4) * 4], dtype="<i2").reshape(-1, 2)
    iq = samples[:, 0].astype(np.float64) + 1j * samples[:, 1].astype(np.float64)
    return iq / 32768.0, float(rate)


def gps_timestamps(path: str | Path) -> list[tuple[int, int, int]]:
    """Per-block GNSS stamps from the ``kiwi`` chunks: ``(solution, sec, nsec)``.

    Measured on the first real capture (jp1odj, 90 s, 2119 blocks): 2118 stamps
    populated, the first zero — the stamp before the receiver's first GPS
    solution of the session. Check this before claiming any result that aligns
    one receiver's capture against another's; a Kiwi the directory lists as
    locked can still drop solutions mid-record.
    """
    raw = Path(path).read_bytes()
    pos, out = 12, []
    while pos + 8 <= len(raw):
        cid, size = struct.unpack_from("<4sI", raw, pos)
        # `size >= 10` alone trusted the header: a file truncated inside the final kiwi chunk
        # raised struct.error (T9 fuzz). A stamp the file does not actually hold is skipped.
        if cid == b"kiwi" and size >= 10 and pos + 18 <= len(raw):
            sol, _dummy, sec, nsec = struct.unpack_from("<BBII", raw, pos + 8)
            out.append((sol, sec, nsec))
        pos += 8 + size + (size & 1)
    return out


def contiguous_runs(path: str | Path, fs: float, block: int = 512,
                     tol: float = 1.5) -> list[tuple[int, int]]:
    """Sample ranges over which a capture's GNSS stamps advance uniformly.

    A stalled-and-resumed stream concatenates its blocks with no marker, so the
    record looks continuous while skipping channel. Rather than discard the
    whole capture, this splits it at the stalls: each returned ``(start, stop)``
    is a range whose blocks are consecutive in time, and the longest is usually
    most of the record.

    Observed on a real capture (Philippines, 2026-09-18): 83.7 s of audio
    spanning 93.4 s of wall time, about 10 s lost across 162 small stalls, none
    longer than 0.68 s. Measuring the longest run recovers most of it; measuring
    the concatenation would hand the lag-domain estimators a non-uniform spacing
    and a confident wrong answer.

    ``tol`` is the multiple of the nominal block period above which a step
    counts as a stall.
    """
    stamps = gps_timestamps(path)
    if len(stamps) < 2 or fs <= 0:
        return []
    nominal = block / fs
    runs, start = [], 0
    prev_t = None
    prev_i = 0
    for i, (sol, sec, nsec) in enumerate(stamps):
        if not sol:                         # no fix on this block: not a boundary
            continue
        t = sec + nsec * 1e-9
        if prev_t is not None:
            step = (t - prev_t) / max(1, i - prev_i)
            if step > tol * nominal:
                if i > start:
                    runs.append((start * block, i * block))
                start = i
        prev_t, prev_i = t, i
    runs.append((start * block, len(stamps) * block))
    return [(a, b) for a, b in runs if b > a]


def longest_contiguous_run(path: str | Path, fs: float,
                           block: int = 512) -> tuple[int, int] | None:
    """The largest uniformly-sampled stretch of a capture, or ``None``."""
    runs = contiguous_runs(path, fs, block=block)
    return max(runs, key=lambda r: r[1] - r[0]) if runs else None


def capture_continuity(path: str | Path, fs: float, n_samples: int) -> dict:
    """Do the GNSS stamps say the samples are contiguous in time?

    A stalled-and-resumed stream concatenates its blocks in the WAV with no
    marker, so the record looks continuous while actually skipping seconds of
    channel. The Doppler estimators assume a uniform snapshot spacing; fed a
    record with a hidden gap they return a confident, wrong number.

    The test is whether the wall-clock span the stamps cover matches the amount
    of audio present. Measured on a congested evening link, a capture truncated
    from 45 s to 14.3 s still spanned exactly 14.2 s — it stopped early but lost
    nothing in the middle, which is usable. A span much longer than the data is
    the failure this guards against.

    Per-block stamp jitter of a few hundred ms is normal and is not a gap: the
    known-good 180 s capture shows 89 inter-block deltas above twice nominal,
    max 0.64 s, while its span matches its duration to 0.1 s.
    """
    stamps = [(s, n) for sol, s, n in gps_timestamps(path) if sol]
    data_s = n_samples / fs if fs else 0.0
    if len(stamps) < 2:
        return {"span_s": None, "data_s": data_s, "contiguous": None, "n_stamps": len(stamps)}
    t = [sec + nsec * 1e-9 for sec, nsec in stamps]
    span_s = t[-1] - t[0] + 512.0 / fs
    ratio = span_s / data_s if data_s else float("inf")
    return {
        "span_s": span_s,
        "data_s": data_s,
        "contiguous": bool(0.97 <= ratio <= 1.03),
        "n_stamps": len(stamps),
    }
