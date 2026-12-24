"""Robust low-rate spread mode — the path to a low-SNR floor.

The Phase 2 gate memo showed the validated turbo link is a *mid-rate* mode; a
PACTOR-4-class **floor mode** (link holding down toward −20 dB @ 4 kHz) needs
spreading. This module provides the spreading mechanism and the SNR-convention
accounting, and documents the real barrier (see docs/archive/robust_mode_analysis.md).

Key fact (validated in tests): direct-sequence spreading with coherent combining
**conserves Eb/N0** — it does not change the BER-vs-Eb/N0 curve. What it changes
is the channel SNR at which a given Eb/N0 is reached: spreading by ``R`` lowers
the required **SNR @ 4 kHz** by 10·log₁₀(R), because the same energy-per-bit is
spread over ``R``× the bandwidth/time (lower PSD). So −20 dB @ 4 kHz is reachable
by choosing ``R`` (≈100 → ~12 bps, PACTOR-4-floor territory); the FEC/equalizer
thresholds are unchanged.

The real barrier is therefore **not** processing gain but *channel estimation at
the resulting very low per-chip SNR on a fading path* — which is limited by the
coherence time (you cannot coherently integrate pilots longer than the channel
stays constant). That is quantified in docs/archive/robust_mode_analysis.md.
"""

from __future__ import annotations

import numpy as np

__all__ = [
    "pn_sequence",
    "spread",
    "despread_llr",
    "snr4khz_from_ebn0_db",
    "ebn0_from_snr4khz_db",
    "spread_factor_for_snr4khz",
]


def pn_sequence(length: int, seed: int) -> np.ndarray:
    """Deterministic ±1 pseudo-noise spreading sequence."""
    rng = np.random.default_rng(seed)
    return (1 - 2 * rng.integers(0, 2, length)).astype(float)


def spread(symbols: np.ndarray, factor: int, seed: int = 0x5EED) -> np.ndarray:
    """Direct-sequence spread ±1 ``symbols`` by ``factor`` chips/symbol.

    Each symbol is repeated ``factor`` times and multiplied by a PN chip
    sequence (the PN whitens the spread spectrum; for AWGN it is equivalent to
    repetition, but it decorrelates the chips over multipath/interference).
    """
    symbols = np.asarray(symbols)
    chips = np.repeat(symbols, factor)
    pn = pn_sequence(chips.shape[0], seed)
    return chips * pn


def despread_llr(chip_llr: np.ndarray, factor: int, seed: int = 0x5EED) -> np.ndarray:
    """Coherently combine chip LLRs back to per-symbol LLRs (maximal-ratio).

    De-spreads by the same PN and sums each group of ``factor`` chip LLRs — the
    matched combination for BPSK on an (equalized) channel.
    """
    chip_llr = np.asarray(chip_llr, dtype=float)
    pn = pn_sequence(chip_llr.shape[0], seed)
    return (chip_llr * pn).reshape(-1, factor).sum(axis=1)


# --------------------------------------------------------------------------- #
# SNR-convention accounting (docs/design.md §4.1; docs/archive/phase2_gate_memo.md)
# --------------------------------------------------------------------------- #
def snr4khz_from_ebn0_db(
    ebn0_db: float,
    code_rate: float,
    spread_factor: int,
    chip_rate: float = 2400.0,
    ref_bw: float = 4000.0,
) -> float:
    """Channel SNR @ ``ref_bw`` (dB) for a given info-bit Eb/N0.

    SNR@ref = Es_chip/N0 · (chip_rate/ref_bw), and
    Eb/N0 = Es_chip/N0 · (spread_factor / code_rate) (chips per info bit), so

        SNR@ref(dB) = Eb/N0(dB) + 10·log10(code_rate/spread_factor)
                                + 10·log10(chip_rate/ref_bw).
    """
    return (
        ebn0_db
        + 10.0 * np.log10(code_rate / spread_factor)
        + 10.0 * np.log10(chip_rate / ref_bw)
    )


def ebn0_from_snr4khz_db(
    snr4khz_db: float,
    code_rate: float,
    spread_factor: int,
    chip_rate: float = 2400.0,
    ref_bw: float = 4000.0,
) -> float:
    """Inverse of :func:`snr4khz_from_ebn0_db`."""
    return (
        snr4khz_db
        - 10.0 * np.log10(code_rate / spread_factor)
        - 10.0 * np.log10(chip_rate / ref_bw)
    )


def spread_factor_for_snr4khz(
    target_snr4khz_db: float,
    ebn0_threshold_db: float,
    code_rate: float,
    chip_rate: float = 2400.0,
    ref_bw: float = 4000.0,
) -> float:
    """Spreading factor R needed to put ``ebn0_threshold`` at ``target_snr4khz``.

    Solving ``snr4khz_from_ebn0_db(ebn0_threshold, ..., R) = target`` for R.
    Returns a real number; use ``ceil`` for an integer chip count.
    """
    # target = ebn0 + 10log10(rate/R) + 10log10(chip/ref)
    # => 10log10(R) = ebn0 + 10log10(rate) + 10log10(chip/ref) - target
    log10_r = (
        ebn0_threshold_db
        + 10.0 * np.log10(code_rate)
        + 10.0 * np.log10(chip_rate / ref_bw)
        - target_snr4khz_db
    ) / 10.0
    return float(10.0**log10_r)
