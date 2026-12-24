"""ConvFloorLink — the deep floor with a long convolutional code instead of LDPC.

A drop-in sibling of the floor family's ``FloorLink`` (deleted 2026-10-11) that swaps the 802.11n
LDPC-1/2 base code for a long-constraint-length convolutional code with soft-Viterbi
decoding (:mod:`fec.convolutional`). Everything else — interleaved repetition, the
non-coherent M-FSK waveform, the full-log BICM demod — is identical, so the two are
directly comparable at the same operating point.

Why it exists. The LDPC-1/2 + repetition floor saturates around −26/−27 dB @ 4 kHz
(docs/archive/floor_mode_rethink.md): past full time diversity the base code's behaviour in
the deep-noise tail is what remains, and LDPC's waterfall has a relatively sharp
cliff. A long convolutional code decoded by soft Viterbi degrades far more
gracefully — no error floor, a gentle FER slope — which is exactly what the
fading-outage regime rewards. Measured on 10 Hz flutter over 8.8 ms at the highest-
diversity rungs, a **K=13 rate-1/2** convolutional code beats LDPC-1/2 + repetition
by ~1 dB: error-free flutter floor −26 → −27 dB, and the −28 dB point becomes
ARQ-recoverable (FER ~0.25 vs LDPC's ~0.75). At lighter repetition (higher rate) the
two are a wash; the convolutional code's edge grows with diversity order.

The gain comes from **constraint length**, not code rate: at a fixed rate, dropping
the rate (more generators) leaves the Eb/N0 coding gain essentially unchanged
(rate·dfree ≈ const), which is *why* plain repetition saturates — it is the weakest
possible way to spend bandwidth. A longer register (larger dfree) is what moves the
floor, up to the point where the Viterbi state count (2^(K−1)) becomes the cost
limit; K≈13–14 is the practical ceiling for exact Viterbi, and reaching WSPR's −28
error-free would want K≈32 with sequential (Fano) decoding — future work.

Framing is deterministic from the config (message length, code, repeat, interleaver
seed), so — like ``FloorLink`` was — ``demodulate`` needs no per-frame metadata,
only the noise variance for the LLR scale.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from fec.convolutional import ConvCode
from fec.interleaver import Interleaver
from fec.known_bits import KnownBits

from .fsk_floor import NoncoherentFSK

__all__ = ["ConvFloorLinkConfig", "ConvFloorLink"]


@dataclass(frozen=True)
class ConvFloorLinkConfig:
    """One convolutional-floor operating point.

    Parameters
    ----------
    message_len:
        Information bits per frame (``k``). Unlike the LDPC block (fixed at 972),
        the convolutional code takes any length; the default matches the LDPC frame
        so the two floors compare like-for-like.
    conv_code:
        A key into :data:`fec.convolutional.STANDARD_POLYS` (default ``"k13_r12"``,
        the K=13 rate-1/2 code that wins at the deep rungs).
    repeat:
        Interleaved repetition factor R (time diversity over independent fades).
        Effective rate is ``conv.rate / repeat``.
    m, baud, fs, f0, tone_spacing, soft:
        The M-FSK waveform and BICM demod (see :class:`NoncoherentFSK` /
        :class:`FloorLink`).
    interleaver_seed:
        PN seed for the whole-burst interleaver.
    """

    message_len: int = 972
    conv_code: str = "k13_r12"
    repeat: int = 32
    m: int = 2
    baud: float = 12.0
    fs: float = 8000.0
    f0: float = 1200.0
    tone_spacing: float = 400.0
    soft: str = "full"
    interleaver_seed: int = 99


class ConvFloorLink:
    """The floor mode with a convolutional base code (see module docstring)."""

    def __init__(self, config: ConvFloorLinkConfig | None = None):
        self.cfg = config or ConvFloorLinkConfig()
        self.conv = ConvCode.named(self.cfg.conv_code)
        self.fsk = NoncoherentFSK(
            baud=self.cfg.baud, fs=self.cfg.fs, f0=self.cfg.f0,
            tone_spacing=self.cfg.tone_spacing, m=self.cfg.m,
        )
        self._n_coded_base = self.conv.encoded_len(self.cfg.message_len)  # before repeat
        self._n_coded = self._n_coded_base * self.cfg.repeat  # transmitted coded bits
        self._il = Interleaver(self._n_coded, seed=self.cfg.interleaver_seed)

    # ------------------------------------------------------------------ #
    @property
    def message_bits(self) -> int:
        """Info bits per frame (``k``)."""
        return self.cfg.message_len

    @property
    def info_bps(self) -> float:
        """Net information rate (bits/s): baud · bits/symbol · k / coded-bits-sent."""
        return (self.fsk.effective_baud * self.fsk.bits_per_symbol
                * self.cfg.message_len / self._n_coded)

    @property
    def n_symbols(self) -> int:
        """M-FSK symbols per frame."""
        return int(np.ceil(self._n_coded / self.fsk.bits_per_symbol))

    # ------------------------------------------------------------------ #
    def modulate(self, message: np.ndarray) -> np.ndarray:
        """``k``-bit message -> complex M-FSK tone stream.

        Convolutional-encode (zero-terminated), repeat each coded bit ``R`` times,
        interleave across the burst, then M-FSK modulate.
        """
        return self.fsk.modulate(self.transmitted_bits(message))

    def transmitted_bits(self, message: np.ndarray) -> np.ndarray:
        """``k``-bit message -> the coded, repeated, interleaved bits the M-FSK modulator sends."""
        message = np.asarray(message, dtype=int)
        if message.size != self.cfg.message_len:
            raise ValueError(
                f"message must be {self.cfg.message_len} bits, got {message.size}"
            )
        coded = self.conv.encode(message).astype(int)
        return self._il.interleave(np.repeat(coded, self.cfg.repeat))

    def symbol_tones(self, message: np.ndarray) -> np.ndarray:
        """``k``-bit message -> the tone index of every transmitted symbol (in-burst N0 needs it)."""
        return self.fsk.symbol_indices(self.transmitted_bits(message))

    def demodulate(self, rx: np.ndarray, noise_var: float,
                   known: KnownBits | None = None) -> np.ndarray:
        """Received samples (complex, or real passband audio) -> ``k``-bit message.

        Energy-detect per-bit LLRs, de-interleave, sum the repeats (soft combine),
        soft-Viterbi decode.

        ``known`` is the link layer's a-priori knowledge of the ``k`` message bits
        (:class:`fec.known_bits.KnownBits`), handed straight to the trellis — receiver
        side only, no wire change (docs/reference/prior_art_phy.md §4). ``None``, the
        default, is the shipped decode unchanged.
        """
        return self.decode_llr(self.coded_llr(rx, noise_var), known=known)

    def coded_llr(self, rx: np.ndarray, noise_var: float) -> np.ndarray:
        """Received samples -> the ``(k+m)·n`` combined coded-bit LLRs the trellis sees.

        The demodulation half of :meth:`demodulate`, split out because it is **identical
        across a-priori arms**: known bits change only the decoder, so a paired sweep
        demodulates once per (SNR, seed) and decodes that one LLR vector under every arm.
        That is what makes the arms exactly paired rather than merely seeded alike
        (``modem/tests/test_known_bits_phy.py`` asserts the split is exact).
        """
        llr_tx = self.fsk.demodulate_llr(
            rx, self._n_coded, noise_var, soft=self.cfg.soft
        )
        return self.combine_tx_llr(llr_tx)

    def combine_tx_llr(self, llr_tx: np.ndarray) -> np.ndarray:
        """Transmitted-order coded-bit LLRs -> the combined LLRs the trellis sees: de-interleave,
        then sum each coded bit's ``repeat`` copies. Shared by the non-coherent demodulator and
        the decision-directed coherent one (`modem.split_baud.SplitBaudLink.dd_candidates`)."""
        llr_tx = np.asarray(llr_tx, dtype=float)[: self._n_coded]
        return (self._il.deinterleave(llr_tx)
                .reshape(self._n_coded_base, self.cfg.repeat).sum(axis=1))

    def decode_llr(self, llr: np.ndarray,
                   known: KnownBits | None = None) -> np.ndarray:
        """Combined coded-bit LLRs -> the ``k``-bit message (soft Viterbi)."""
        return self.conv.decode_soft(llr, known=known).astype(int)

    def noise_var_for_snr4k(self, snr4k_db: float, signal_power: float = 1.0) -> float:
        """Complex-baseband noise variance for a target SNR @ 4 kHz."""
        return self.fsk.noise_var_for_snr4k(snr4k_db, signal_power)
