"""Minimal symbol-spaced LMS decision-feedback equalizer — a Phase 0 stub.

This exists only to demonstrate that the channel test bench produces multipath
that an equalizer can actually work against, and to give the acceptance-run a
"reference modem with equalization" to plot (docs/design.md §7 Phase 0.4). It
is explicitly **not** the Phase 1 modem: the real thing is an RLS-adapted DFE
to MIL-STD-188-110/STANAG-4285 spec (docs/design.md §4.2, §7 Phase 1.4). RLS is
chosen there because it converges fast enough to track the Watterson fade rate;
plain LMS (here) tracks only slowly and is used just for the static-channel
demonstration and as a smoke test of the ISI path.

Structure
---------
A DFE modelled as a single linear combiner over an augmented input vector
[feedforward taps on the received samples | feedback taps on past decisions]:

    out_k = c^H · [ r_{k-Nff+1..k} ; d_{k-1..k-Nfb} ]

with complex-LMS weight adaptation ``c += mu * x * conj(e)``. During the
training preamble the desired symbol is known; afterwards it runs
decision-directed. A decision delay aligns the output with the symbol whose
energy is centred in the feedforward window.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

__all__ = ["LMSDFE", "DFEResult"]


@dataclass
class DFEResult:
    soft: np.ndarray  # equalizer soft outputs (complex)
    bits: np.ndarray  # hard-decided bits (BPSK: real<0 -> 1)
    mse: np.ndarray  # per-symbol squared error (training + tracking)


@dataclass
class LMSDFE:
    """Symbol-spaced LMS decision-feedback equalizer for BPSK.

    Parameters
    ----------
    n_ff:
        Number of feedforward taps (on received symbol-rate samples).
    n_fb:
        Number of feedback taps (on past hard decisions).
    mu:
        LMS step size.
    decision_delay:
        Output symbol lag, in symbols. The equalizer estimates symbol
        ``k - decision_delay`` from received samples up to ``k``; should be
        roughly the feedforward group delay plus the channel's delay spread.
    """

    n_ff: int = 11
    n_fb: int = 5
    mu: float = 0.01
    decision_delay: int = 5

    def equalize(
        self,
        r: np.ndarray,
        training: np.ndarray | None = None,
    ) -> DFEResult:
        """Equalize received symbol-rate samples ``r`` (BPSK ±1 constellation).

        Parameters
        ----------
        r:
            Received symbol-spaced complex samples (one per transmitted symbol,
            already matched-filtered and symbol-sampled).
        training:
            Optional known BPSK symbols (±1) for the preamble. Symbols past
            ``len(training)`` run decision-directed.
        """
        r = np.asarray(r, dtype=complex)
        n = r.shape[0]
        n_train = 0 if training is None else len(training)

        c = np.zeros(self.n_ff + self.n_fb, dtype=complex)
        # Initialise the centre feedforward tap to a pass-through.
        c[self.n_ff // 2] = 1.0

        fb = np.zeros(self.n_fb, dtype=complex)  # past decisions
        soft = np.full(n, np.nan, dtype=complex)
        bits = np.zeros(n, dtype=int)
        mse = np.full(n, np.nan)

        for k in range(self.n_ff - 1, n):
            ff_in = r[k - self.n_ff + 1 : k + 1][::-1]  # newest first
            x = np.concatenate([ff_in, fb])
            out = np.vdot(c, x)  # c^H x

            out_idx = k - self.decision_delay
            if out_idx < 0:
                continue

            if out_idx < n_train:
                d = complex(training[out_idx])
            else:
                d = -1.0 + 0.0j if out.real < 0 else 1.0 + 0.0j

            err = d - out
            c += self.mu * x * np.conj(err)

            soft[out_idx] = out
            bits[out_idx] = 1 if out.real < 0 else 0
            mse[out_idx] = abs(err) ** 2

            # Shift decision into the feedback register (newest first).
            fb = np.roll(fb, 1)
            fb[0] = d

        return DFEResult(soft=soft, bits=bits, mse=mse)
