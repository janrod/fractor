"""Measured occupied bandwidth and PAPR of a transmitted passband signal.

What a waveform *occupies* is the number this project has to defend. Fractor deliberately
chose more spectrum than VARA (`docs/archive/project_tracker.md`), so every spectral-efficiency claim
rests on a bandwidth figure, and a bandwidth figure derived from a formula is not a
measurement. ``symbol_rate * (1 + beta)`` describes an *untruncated* root-raised cosine; the
link transmits one truncated to a finite span (:class:`modem.passband.PassbandModem`), driven
by real data, through a real up-conversion. This module measures the signal instead.

Three conventions are reported because the incumbents do not agree on one, and a bandwidth
claim without its convention cannot be checked: −26 dB (what VARA and ARDOP quote, so the one
to compare against them), 99% power, and −3 dB.

The −3 dB figure doubles as a correctness check on the measurement itself. An RRC has
``|H(1/2T)| = 1/sqrt(2)`` by construction, so its −3 dB bandwidth is the symbol rate *for
every roll-off* — a closed-form limit the measured value must reproduce. See
``modem/tests/test_spectrum.py``; this project's test convention is to validate against a
closed-form limit rather than against "does it run", because a plausible-but-wrong number is
the worst outcome (CLAUDE.md).
"""

from __future__ import annotations

import numpy as np
from scipy import signal

__all__ = ["occupied_bandwidth", "papr_db"]


def occupied_bandwidth(audio: np.ndarray, fs: float, nperseg: int = 4096) -> dict[str, float]:
    """Occupied bandwidth of a real passband signal, in Hz, by three conventions.

    Parameters
    ----------
    audio:
        Real passband samples, as :meth:`modem.passband.PassbandModem.to_audio` produces.
    fs:
        Sample rate of ``audio``, Hz.
    nperseg:
        Welch segment length. Sets the frequency resolution (``fs / nperseg``) and, with the
        signal length, how many segments are averaged. Too few averages bias the widths
        *narrow*: the estimated peak rides high on PSD noise, which pushes every threshold
        crossing inward. Give it a long signal — tens of thousands of symbols — rather than
        trusting a short one.

    Returns
    -------
    dict with ``bw26_hz`` (−26 dB), ``bw99_hz`` (99% power) and ``bw3_hz`` (−3 dB).
    """
    audio = np.asarray(audio, dtype=float)
    f, pxx = signal.welch(audio, fs=fs, nperseg=min(nperseg, audio.size), scaling="density")
    peak = pxx.max()

    def width_at(db_down: float) -> float:
        idx = np.flatnonzero(pxx >= peak * 10 ** (-db_down / 10))
        return float(f[idx[-1]] - f[idx[0]]) if idx.size else 0.0

    # Cumulative power, then the 0.5% and 99.5% points — the central 99% of the power.
    c = np.concatenate([[0.0], np.cumsum((pxx[1:] + pxx[:-1]) / 2 * np.diff(f))])
    total = c[-1]
    lo = float(np.interp(0.005 * total, c, f))
    hi = float(np.interp(0.995 * total, c, f))
    return {"bw26_hz": width_at(26.0), "bw99_hz": hi - lo, "bw3_hz": width_at(3.0)}


def papr_db(audio: np.ndarray) -> float:
    """Peak-to-average power ratio in dB — the backoff an SSB transmitter must give.

    Reported alongside bandwidth because a narrower spectrum bought with a higher PAPR is not
    a free gain. The transmitter has to back off to keep peaks inside the PA's linear range,
    which costs average power and therefore SNR at the far end, in the same dB the narrower
    filter was supposed to win.
    """
    p = np.asarray(audio, dtype=float) ** 2
    return float(10 * np.log10(p.max() / p.mean()))
