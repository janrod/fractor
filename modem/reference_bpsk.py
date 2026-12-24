"""Minimal RRC-shaped BPSK link — a *validation stub*, not the Phase 1 modem.

Purpose (docs/design.md §7 Phase 0.4): give the channel test bench something
to drive so its BER-vs-SNR output can be checked against closed-form theory.
The acceptance criterion is that BER curves produced through this stub match
known references:

  * BPSK over AWGN            ->  0.5 * erfc(sqrt(Eb/N0))
  * BPSK over flat Rayleigh   ->  0.5 * (1 - sqrt(gbar / (1 + gbar)))
    (coherent detection, perfect CSI; gbar = average Eb/N0)

Both are textbook results (Proakis, *Digital Communications*); reproducing
them end-to-end — including through the "dB @ 4 kHz" AWGN calibration — is what
makes the simulator trustworthy before any real modem is built on it.

This is deliberately *not* the MIL-STD-188-110/STANAG-4285 serial-tone modem.
That waveform (2400 sps single carrier, spec'd training sequences, RLS-DFE) is
Phase 1 work; reproducing its published multipath BER curve is a Phase 1
deliverable. See docs/archive/phase0_validation.md for why the Phase 0 acceptance is
argued from the closed-form AWGN + Rayleigh references instead.

Conventions
-----------
BPSK bit->symbol map: bit 0 -> +1, bit 1 -> -1. Root-raised-cosine pulse
shaping at ``sps`` samples/symbol; the RX matched filter is the same RRC, so
the cascade is a raised cosine with zero ISI at symbol instants. The transmit
waveform is scaled to unit average power so SNR bookkeeping is unambiguous.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["root_raised_cosine", "BPSKModem"]


def root_raised_cosine(sps: int, span: int, beta: float) -> np.ndarray:
    """Unit-energy root-raised-cosine pulse.

    Parameters
    ----------
    sps:
        Samples per symbol.
    span:
        One-sided filter span in symbols; the filter has ``2*span*sps+1`` taps
        and a group delay of ``span*sps`` samples.
    beta:
        Roll-off factor in [0, 1].
    """
    if not 0.0 <= beta <= 1.0:
        raise ValueError("beta (roll-off) must be in [0, 1]")
    n = np.arange(-span * sps, span * sps + 1)
    t = n / sps  # time in symbol units (Ts = 1)
    h = np.empty_like(t, dtype=float)

    for i, ti in enumerate(t):
        if ti == 0.0:
            h[i] = 1.0 + beta * (4.0 / np.pi - 1.0)
        elif beta > 0.0 and np.isclose(abs(ti), 1.0 / (4.0 * beta)):
            h[i] = (beta / np.sqrt(2.0)) * (
                (1.0 + 2.0 / np.pi) * np.sin(np.pi / (4.0 * beta))
                + (1.0 - 2.0 / np.pi) * np.cos(np.pi / (4.0 * beta))
            )
        else:
            num = np.sin(np.pi * ti * (1.0 - beta)) + 4.0 * beta * ti * np.cos(
                np.pi * ti * (1.0 + beta)
            )
            den = np.pi * ti * (1.0 - (4.0 * beta * ti) ** 2)
            h[i] = num / den

    h /= np.sqrt(np.sum(h**2))  # unit energy
    return h


@dataclass
class BPSKModem:
    """RRC-shaped BPSK modulator/demodulator at ``sps`` samples/symbol.

    ``symbol_rate`` is carried only so callers can convert to/from Eb/N0 and
    the "dB @ 4 kHz" SNR convention; the DSP itself works in samples.
    """

    sps: int = 4
    span: int = 10
    beta: float = 0.35
    symbol_rate: float = 2400.0

    def __post_init__(self) -> None:
        self._rrc = root_raised_cosine(self.sps, self.span, self.beta)
        self._filter_delay = self.span * self.sps

    @property
    def fs(self) -> float:
        """Baseband sample rate (Hz) = sps * symbol_rate."""
        return self.sps * self.symbol_rate

    @property
    def rrc(self) -> np.ndarray:
        return self._rrc

    # ------------------------------------------------------------------ #
    def modulate_symbols(self, symbols: np.ndarray) -> np.ndarray:
        """Complex ±1 symbols -> unit-average-power RRC-shaped baseband.

        Lower-level than :meth:`modulate`; used when the symbol stream mixes
        data and known (training/midamble) symbols, as in the serial-tone modem.
        """
        symbols = np.asarray(symbols, dtype=complex)
        upsampled = np.zeros(len(symbols) * self.sps, dtype=complex)
        upsampled[:: self.sps] = symbols
        tx = np.convolve(upsampled, self._rrc)
        # Normalise to unit average power over the steady-state region.
        active = tx[self._filter_delay : self._filter_delay + len(symbols) * self.sps]
        return tx / np.sqrt(np.mean(np.abs(active) ** 2))

    def modulate(self, bits: np.ndarray) -> np.ndarray:
        """Bits -> unit-average-power complex-baseband RRC-shaped BPSK."""
        bits = np.asarray(bits).astype(int)
        return self.modulate_symbols(1.0 - 2.0 * bits)  # 0->+1, 1->-1

    def matched_filter_symbols(self, rx: np.ndarray, n_symbols: int) -> np.ndarray:
        """RX matched filter + symbol sampling -> one complex sample/symbol."""
        mf = np.convolve(rx, self._rrc)
        idx = 2 * self._filter_delay + self.sps * np.arange(n_symbols)
        return mf[idx]

    def symbol_sample_indices(self, n_symbols: int) -> np.ndarray:
        """Sample indices of the symbol centres in the *transmit* waveform.

        Useful for extracting genie-aided channel state at symbol instants.
        """
        return self._filter_delay + self.sps * np.arange(n_symbols)

    def demodulate(
        self, rx: np.ndarray, n_symbols: int, csi: np.ndarray | None = None
    ) -> np.ndarray:
        """Matched-filter, symbol-sample, and slice back to bits.

        Parameters
        ----------
        rx:
            Received complex-baseband signal (post-channel, post-noise).
        n_symbols:
            Number of symbols to recover.
        csi:
            Optional per-symbol complex channel gain (genie-aided). When given,
            the decision uses the channel-matched metric real(conj(csi)*y),
            i.e. maximal-ratio combining — the coherent-detection assumption
            behind the flat-Rayleigh closed form. When omitted (AWGN), the
            decision is real(y).
        """
        y = self.matched_filter_symbols(rx, n_symbols)
        if csi is not None:
            metric = np.real(np.conj(csi) * y)
        else:
            metric = np.real(y)
        bits = (metric < 0).astype(int)  # +1 -> bit 0, -1 -> bit 1
        return bits

    # ------------------------------------------------------------------ #
    def ebn0_to_snr4k_db(self, ebn0_db: float, ref_bw: float = 4000.0) -> float:
        """Convert Eb/N0 (dB) to SNR (dB) in a reference bandwidth.

        For this unit-power BPSK link (1 bit/symbol) the average signal power S
        relates to N0 by SNR_ref = S/(N0*ref_bw) and Eb/N0 = (S/Rs)/N0, so

            SNR_ref(dB) = Eb/N0(dB) + 10*log10(Rs / ref_bw).
        """
        return ebn0_db + 10.0 * np.log10(self.symbol_rate / ref_bw)
