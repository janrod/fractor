"""AWGN injection calibrated to the "dB @ 4 kHz" convention.

SCS quotes PACTOR-4's low-SNR floor as "−20 dB @ 4 kHz" (docs/design.md §4.1):
the signal-to-noise ratio measured with the noise power integrated over a
4 kHz reference bandwidth, regardless of the signal's own bandwidth. To make a
later comparison fair (docs/design.md §7 Phase 0.3), this module adds noise
referenced to that same convention rather than to the per-sample or
signal-bandwidth SNR a naïve implementation would use.

Convention / model
------------------
Signals here are **complex baseband** sampled at ``fs``; the representable
(two-sided) bandwidth is therefore ``fs``. White noise of one-sided-equivalent
PSD ``N0`` (power per Hz) added across that band has total power ``N0 · fs``.
The SNR "@ ``ref_bandwidth``" is

    SNR_ref = S / (N0 · ref_bandwidth)

with ``S`` the measured average signal power. So for a requested SNR_ref:

    N0            = S / (ref_bandwidth · 10**(SNR_dB/10))
    noise power   = N0 · fs                      (spread across the whole band)

Because the noise is white, its power inside any 4 kHz slice is ``N0 · 4000``
independent of ``fs`` — which is exactly what "dB @ 4 kHz" means, and what the
unit tests check.

``ref_bandwidth`` may exceed ``fs``. The "@ 4 kHz" label is a **noise density**
statement — "the density that, integrated over 4 kHz, gives this SNR" — and a
density is well defined however narrow the simulation's band is. The symbol-rate
sweeps run at fs = 2400 < 4000 and are the reason this module once raised there;
that guard is what pushed sixteen harnesses into rolling their own noise line
(engineering review 2026-09-05 R3). ``run_monkey_sweep._sigma2`` had the density
reading right all along: ``sigma2 = S·(SR/REF)/snr``.

The two bands
-------------
One convention, two representable bandwidths:

    var = sig_power / 10**(snr4k_db/10) · (B / ref_bw)
    B = fs       complex baseband (two-sided; ``var`` is total E[|n|²])
    B = fs / 2   real audio       (one-sided; ``var`` is the per-sample σ²)

Getting ``B`` wrong on real audio at 48 kHz costs 7.78 dB (10·log10(24000/4000))
— the error that "once produced a clean, confident, meaningless null result"
(docs/LESSONS.md). :func:`snr4k_noise_var` makes ``band`` a required keyword so the
choice is made, not defaulted.

The reference power is the TRANSMIT power
-----------------------------------------
Noise is scaled from the signal power measured **before** the channel, never
from the faded output — see :func:`tx_power`. ``radio.tnc.make_hf_channel`` and
``arq.par_bench`` are the in-repo precedent for that ordering.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
from numpy.random import Generator, default_rng

__all__ = [
    "add_awgn",
    "noise_power_for_snr",
    "measure_band_snr",
    "PACTOR4_REF_BW",
    "tx_power",
    "snr4k_noise_var",
    "add_snr4k_noise",
    "measure_snr4k_real_from_powers",
]

# SCS's reference bandwidth for PACTOR-4 SNR figures (docs/design.md §4.1).
PACTOR4_REF_BW = 4000.0


def noise_power_for_snr(
    signal_power: float,
    snr_db: float,
    fs: float,
    ref_bandwidth: float = PACTOR4_REF_BW,
) -> float:
    """Total complex-noise power to add for a target SNR referenced to a band.

    Returns E[|n|²] for the complex noise samples (power spread across the full
    ``fs`` band), such that the resulting in-band SNR over ``ref_bandwidth``
    equals ``snr_db``.

    A thin delegation to :func:`snr4k_noise_var` (``band="complex"``) since the
    P1 consolidation — one implementation of the convention, so the two cannot
    drift. ``ref_bandwidth > fs`` no longer raises (see the module docstring).
    """
    return snr4k_noise_var(
        signal_power, snr_db, fs, band="complex", ref_bw=ref_bandwidth
    )


def add_awgn(
    signal: np.ndarray,
    snr_db: float,
    fs: float,
    ref_bandwidth: float = PACTOR4_REF_BW,
    rng: Generator | None = None,
) -> np.ndarray:
    """Add complex AWGN at ``snr_db`` referenced to ``ref_bandwidth``.

    Parameters
    ----------
    signal:
        Complex-baseband signal. Its measured average power sets the reference.
    snr_db:
        Target SNR in dB, noise integrated over ``ref_bandwidth``.
    fs:
        Complex-baseband sample rate (= representable bandwidth), Hz.
    ref_bandwidth:
        Noise reference bandwidth, Hz. Defaults to the 4 kHz PACTOR-4 convention.
    rng:
        Optional :class:`numpy.random.Generator` for reproducibility.
    """
    if rng is None:
        rng = default_rng()
    signal = np.asarray(signal, dtype=complex)
    sig_power = float(np.mean(np.abs(signal) ** 2))
    noise_power = noise_power_for_snr(sig_power, snr_db, fs, ref_bandwidth)

    # Split power equally between real and imaginary parts.
    sigma = np.sqrt(noise_power / 2.0)
    noise = sigma * (
        rng.standard_normal(signal.shape) + 1j * rng.standard_normal(signal.shape)
    )
    return signal + noise


def measure_band_snr(
    signal: np.ndarray,
    noise: np.ndarray,
    fs: float,
    ref_bandwidth: float = PACTOR4_REF_BW,
) -> float:
    """Measure realised SNR (dB) of ``signal`` vs ``noise`` over a band.

    Estimates the noise power spectral density from ``noise`` and scales it to
    ``ref_bandwidth``. Used by the tests to confirm :func:`add_awgn` calibrates
    to the requested "dB @ ref_bandwidth" figure. Because the injected noise is
    white, integrating its PSD over any sub-band is equivalent to scaling the
    total power by ``ref_bandwidth / fs``.
    """
    sig_power = float(np.mean(np.abs(signal) ** 2))
    noise_power_total = float(np.mean(np.abs(noise) ** 2))
    noise_power_in_band = noise_power_total * (ref_bandwidth / fs)
    return 10.0 * np.log10(sig_power / noise_power_in_band)


# --------------------------------------------------------------------------- #
# The P1 consolidation: one power reference, one band conversion, one call.
# Engineering review 2026-09-05 R3 — sixteen sweep harnesses each open-coded
# `s2 = np.mean(np.abs(faded)**2) / esn0`, referencing the noise to the *faded*
# power. That divides the flat-fading outage out of the very curve the sweep is
# measuring: on `good` (0.5 ms / 0.1 Hz) at 2400 sps, rung 3, the transmit- and
# faded-referenced FER curves are 7.6 dB apart at FER 0.05 (N = 200), and the
# gap grows with SNR, so no single offset relabels one into the other.
# --------------------------------------------------------------------------- #
#: The shortest run of exact zeros that is silence rather than waveform (`tx_power`): every rung's frame has only
#: single-sample zeros inside it (2026-12-05, BACKLOG 2m), and keying silence runs hundreds of samples.
SILENCE_MIN_SAMPLES = 8


def tx_power(x: np.ndarray) -> float:
    """Average power of the signal **as transmitted** — call this BEFORE the channel.

    The reference power for an SNR label is the transmit power, not the realised
    post-fade power. Normalising per frame to the fade divides out flat-fading
    outage, which on a slow path *is* the error mechanism: measured 7.6 dB at
    FER 0.05 (rung 3, ``good``, 2400 sps, N = 200; engineering review
    2026-09-05 R3). A frame that faded 10 dB down is a frame the receiver has to
    survive, not a frame the harness should quietly hand more signal to.

    Silence is excluded (``|x| > 1e-9``), matching :func:`radio.tnc.make_hf_channel`
    and :func:`channel_sim.profiles._active_power`: a keyed frame is bracketed
    with lead/trail silence, and diluting the reference with it reads the SNR
    optimistic — 23.2% silence on the anchor burst is worth **1.15 dB**. For a
    silence-free symbol stream this is exactly the mean power.

    Silence is a run of at least :data:`SILENCE_MIN_SAMPLES` exact zeros (lead, trail, or a gap between bursts); a
    shorter run is part of the waveform and counts. Every rung's frame carries single-sample zeros (rung 3 one in
    sixteen, rung 4 5178 in a frame; no run longer than one sample on any rung, 2026-12-05), and dropping them read the
    label high: rungs 3 and 10 by 1/(1 - 1/16), +0.28 dB, so every simulated rung-3 frame ran 0.28 dB under its label
    (BACKLOG 2m, `label_power_2m_2026-12-01.md`; the estimator was right).

    Works on real or complex arrays; ``|x|²`` is the same quantity either way.
    """
    a = np.asarray(x)
    p = np.abs(a) ** 2
    quiet = np.abs(a) <= 1e-9
    if not quiet.any():
        return float(np.mean(p))
    edges = np.diff(np.concatenate(([0], quiet.astype(np.int8), [0])))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    silent = np.zeros(a.size, dtype=bool)
    for s0, e0 in zip(starts, ends):
        if e0 - s0 >= SILENCE_MIN_SAMPLES:
            silent[s0:e0] = True
    keyed = p[~silent]
    return float(np.mean(keyed)) if keyed.size else float(np.mean(p))


def snr4k_noise_var(
    sig_power: float,
    snr4k_db: float,
    fs: float,
    *,
    band: Literal["complex", "real"],
    ref_bw: float = PACTOR4_REF_BW,
) -> float:
    """Noise variance for ``snr4k_db`` referenced to ``ref_bw``.

        var = sig_power / 10**(snr4k_db/10) · (B / ref_bw)
        B = fs        complex baseband  → var is the total E[|n|²]
        B = fs / 2    real audio        → var is the per-sample σ²

    ``band`` is required, with no default: the two differ by 3.01 dB and every
    wrong choice in this repo's history was a defaulted one. It is identical to
    :func:`channel_sim.profiles.awgn4k_sigma2` term for term at ``band="real"``,
    and to ``run_monkey_sweep._sigma2`` at ``band="complex"``.

    Cites docs/design.md §4.1 (the "dB @ 4 kHz" convention) and docs/LESSONS.md
    "Gotchas" (the 7.78 dB trap at fs = 48 kHz).
    """
    if band == "complex":
        b = float(fs)
    elif band == "real":
        b = float(fs) / 2.0
    else:
        raise ValueError(f"band must be 'complex' or 'real', not {band!r}")
    if ref_bw <= 0.0:
        raise ValueError("ref_bw must be positive")
    return (float(sig_power) / 10.0 ** (float(snr4k_db) / 10.0)) * (b / float(ref_bw))


def add_snr4k_noise(
    faded: np.ndarray,
    tx_power: float,
    snr4k_db: float,
    fs: float,
    rng: Generator | None = None,
    *,
    band: Literal["complex", "real"] | None = None,
    ref_bw: float = PACTOR4_REF_BW,
) -> tuple[np.ndarray, float]:
    """Add ``ref_bw``-referenced AWGN to ``faded``, scaled from the PRE-fade power.

    ``tx_power`` is the second **positional** parameter on purpose: omitting it
    is a ``TypeError``, and writing ``np.mean(np.abs(faded)**2)`` there reads
    visibly wrong against the parameter name. That ergonomics *is* the fix for
    R3 — a keyword with a default would let the defect back in.

    ``band`` is inferred from ``faded``'s dtype (complex → ``"complex"``, real →
    ``"real"``), which is right at every site in the repo; pass it explicitly for
    a complex array that models real audio.

    Returns ``(y, noise_var)``. The variance comes back because every caller has
    to hand the same number to the demodulator's ``noise_var=`` — computing it
    twice is how the two drift.
    """
    if rng is None:
        rng = default_rng()
    y = np.asarray(faded)
    is_complex = np.iscomplexobj(y)
    if band is None:
        band = "complex" if is_complex else "real"
    var = snr4k_noise_var(tx_power, snr4k_db, fs, band=band, ref_bw=ref_bw)

    if is_complex:
        # Split the total power equally between the real and imaginary parts.
        sigma = np.sqrt(var / 2.0)
        noise = sigma * (
            rng.standard_normal(y.shape) + 1j * rng.standard_normal(y.shape)
        )
        return y + noise, var
    return np.asarray(y, dtype=float) + np.sqrt(var) * rng.standard_normal(y.shape), var


def measure_snr4k_real_from_powers(
    sig_p: float,
    noise_p: float,
    fs: float,
    ref_bw: float = PACTOR4_REF_BW,
) -> float:
    """Realised SNR@4k (dB) for **real audio** from two measured powers.

    The measurement dual of :func:`snr4k_noise_var` at ``band="real"``: white
    noise of total power ``noise_p`` across the one-sided band ``fs/2`` puts
    ``noise_p · ref_bw/(fs/2)`` into the reference slice. Taking the
    complex-baseband dual (``ref_bw/fs``, :func:`measure_band_snr`) on real audio
    instead reads **3.01 dB optimistic**.

    Single-sourced here because the injection and the measurement drifting apart
    is the same defect class as R3: ``run_acq_gate_field_regression.py`` computed
    its own ``cur_snr`` with a ``4000/2400`` factor on 48 kHz audio.
    """
    if sig_p <= 0.0 or noise_p <= 0.0:
        raise ValueError("powers must be positive to take a ratio in dB")
    n_in_band = float(noise_p) * (float(ref_bw) / (float(fs) / 2.0))
    return 10.0 * float(np.log10(float(sig_p) / n_in_band))
