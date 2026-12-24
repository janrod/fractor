"""Passband real-audio chain for the non-coherent FSK floor mode.

The floor-mode counterpart to :mod:`modem.passband` (which does the same job for
the coherent turbo BPSK waveform). It turns the floor mode's tone stream into a
**real audio signal** a radio's sound card actually plays, and back — the step
that makes "SNR @ 4 kHz" a *measured* quantity for the floor mode rather than an
accounting one, and the last PHY piece before the floor mode can go over the air.

Why this is simpler than the BPSK passband. Non-coherent M-FSK is *already* a
narrowband audio-tone waveform: each symbol is one sinusoid at an audio frequency
inside the SSB channel (``f0 .. f0+(M-1)·spacing``, e.g. 700–2500 Hz). So there is
no RRC pulse shaping and no up/down-conversion to a carrier — "passband" is just:

    TX:  transmit the **real part** of the complex tone stream (a real multi-tone
         burst); the √2 restores unit RMS, since a real cosine carries half the
         power of the unit complex tone.
    RX:  correlate the real audio against the complex tone bank and take energy
         per bin (exactly the non-coherent energy detection the floor mode already
         does). The real signal's negative-frequency image sits at ``−f_i``, far
         from every positive tone, and the complex correlation averages it to zero
         over a symbol — so no explicit image rejection filter is needed.

Power/noise bookkeeping (the reason the floor is preserved). At a target SNR @
4 kHz, the real-audio path and the complex-baseband sim give the *same per-symbol
SNR*: the √2 TX boost lifts the real matched-filter signal energy, and the
real-audio noise convention (``σ² = S·(fs/2)/(ref_bw·10^(snr/10))``, the same one
:mod:`modem.snr` uses to *measure* SNR from a recording) sets the noise so the two
cancel exactly. Passing that real-noise variance straight into
:meth:`NoncoherentFSK.demodulate_llr` makes the per-bin noise-energy scale match
the sim, so the LLRs are correctly calibrated (matters for sum-product) and the
deep-SNR floor comes through unchanged. Verified in
``scripts/run_fsk_passband_validation.py`` (the measured-SNR floor equals the
symbol-rate sim to within a few tenths of a dB).

Scope. I/O + a real/complex bookkeeping layer, nothing else — the FSK detector,
LLRs, LDPC, repetition and interleaving are unchanged. Symbol timing is assumed
known here (a harness/protocol provides the frame start), exactly as
:mod:`modem.passband` was first validated before :mod:`modem.otalink` added
Schmidl-Cox acquisition; folding a shared acquisition preamble (or exploiting
FSK's inherent CFO tolerance) onto the floor mode is the next OTA step.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .fsk_floor import REF_BW, NoncoherentFSK

__all__ = ["FSKPassband"]


@dataclass
class FSKPassband:
    """Real-audio (SSB-passband) wrapper around a :class:`NoncoherentFSK`.

    Parameters
    ----------
    fsk:
        The floor-mode modem, **instantiated at the audio sample rate** (e.g.
        ``NoncoherentFSK(fs=48000, ...)``). Its tones must lie inside the SSB
        channel (roughly 300–2700 Hz); use ``occupied_bw_hz`` to check the fit.
    """

    fsk: NoncoherentFSK

    @property
    def audio_fs(self) -> float:
        return self.fsk.fs

    @property
    def sps(self) -> int:
        return self.fsk.sps

    # ------------------------------------------------------------------ #
    def to_audio(self, bits: np.ndarray) -> np.ndarray:
        """Bits -> real passband audio (unit RMS). Pads to a whole symbol."""
        x = self.fsk.modulate(bits)  # complex unit-power tones
        # Re(unit complex tone) = cos, which has half the power; √2 restores RMS 1.
        return np.sqrt(2.0) * np.real(x)

    def from_audio(
        self, audio: np.ndarray, n_bits: int, noise_var: float, soft: str = "maxlog"
    ) -> np.ndarray:
        """Real passband audio -> per-bit soft LLRs.

        ``noise_var`` is the **real-audio** noise variance (as measured on, or
        injected into, the recording — see :meth:`noise_var_for_snr4k`). The
        complex energy detector's per-bin noise energy has mean ``sps·noise_var``,
        matching the complex-sim convention, so the same value is the correct
        scale for the LLR.
        """
        return self.fsk.demodulate_llr(
            np.asarray(audio, dtype=complex), n_bits, noise_var, soft=soft
        )

    # ------------------------------------------------------------------ #
    def noise_var_for_snr4k(self, snr4k_db: float, signal_power: float) -> float:
        """Real-audio noise variance for a target SNR in the 4 kHz reference band.

        Inverse of :func:`modem.snr.estimate_snr4k_db`: full-band real-audio noise
        of variance ``σ²`` puts a fraction ``ref_bw/(fs/2)`` in the 4 kHz band, so
        for ``SNR@4k = S / (σ²·ref_bw/(fs/2))``,

            σ² = S · (fs/2) / (ref_bw · 10^(snr4k/10)).

        ``signal_power`` is the real-audio signal power ``S`` (mean-square of the
        transmitted/faded audio). Note the ``fs/2`` (real, one-sided) where the
        complex-baseband convention in :meth:`NoncoherentFSK.noise_var_for_snr4k`
        uses ``fs`` — that factor-of-two is the real-vs-complex noise difference.
        """
        return signal_power * (self.audio_fs / 2.0) / (REF_BW * 10 ** (snr4k_db / 10))

    def occupied_bw_hz(self) -> tuple[float, float]:
        """Approximate (low, high) tone-band edges of the audio signal, Hz."""
        lo = self.fsk.f0 - 0.5 * self.fsk.baud
        hi = self.fsk.f0 + (self.fsk.m - 1) * self.fsk.tone_spacing + 0.5 * self.fsk.baud
        return (lo, hi)
