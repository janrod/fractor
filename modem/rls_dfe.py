"""RLS-adapted decision-feedback equalizer — the Phase 1 baseline core.

This is the equalizer the design doc names as the non-iterative baseline
(docs/design.md §4.2 step 2, §7 Phase 1.4): a decision-feedback equalizer with
**recursive-least-squares** adaptation. RLS is chosen over LMS specifically
because it converges fast enough to *track* the Watterson channel's fade rate;
the LMS stub in ``lms_dfe.py`` diverges on a moving channel, which is exactly
the failure mode RLS is meant to fix (docs/design.md §4.2).

It is deliberately still a *hard-decision* DFE. Phase 2 converts it to
soft-output (LLRs) and wraps it in the turbo loop (docs/design.md §7 Phase 2.1);
nothing here should assume hard decisions are the end state.

Structure
---------
A DFE as one linear combiner over an augmented regressor
``u = [ feedforward taps on rx samples ; feedback taps on past decisions ]``:

    out_k = w^H u_k

adapted by complex RLS with an exponential forgetting factor ``lam`` (< 1 so
old data is discounted and the filter can follow a time-varying channel). A
decision delay aligns the output with the symbol centred in the feedforward
window. Training symbols may be supplied both as a leading preamble and, for
tracking a fading channel, as periodic *mid-ambles* (the serial-tone modem
inserts these); wherever a known symbol is available the update is data-aided,
otherwise it is decision-directed.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["RLSDFE", "RLSResult"]


@dataclass
class RLSResult:
    soft: np.ndarray  # equalizer soft outputs (complex, pre-decision)
    bits: np.ndarray  # hard BPSK decisions (real < 0 -> 1)
    mse: np.ndarray  # per-symbol squared a-priori error


@dataclass
class RLSDFE:
    """Symbol-spaced RLS decision-feedback equalizer for BPSK.

    Parameters
    ----------
    n_ff, n_fb:
        Feedforward / feedback tap counts. Sized to span the channel: the
        feedforward filter covers the delay spread (docs/design.md §5 sizes the
        real thing near 30 taps for 8.8 ms at 2400 sps); feedback cancels the
        post-cursor ISI from resolved echoes.
    lam:
        RLS forgetting factor in (0, 1]. Closer to 1 = less noise, slower
        tracking; must be small enough to follow the fade rate. 1.0 is
        growing-memory RLS (best for a static channel, cannot track).
    delta:
        Inverse-correlation-matrix initialiser ``P = delta^-1 I``. Small delta
        (large P) = fast initial convergence; a common robust choice is a small
        fraction of the input power.
    decision_delay:
        Output symbol lag; roughly the feedforward group delay.
    """

    n_ff: int = 21
    n_fb: int = 8
    lam: float = 0.995
    delta: float = 1e-2
    decision_delay: int = 10

    def equalize(
        self,
        r: np.ndarray,
        training: np.ndarray | None = None,
        train_mask: np.ndarray | None = None,
    ) -> RLSResult:
        """Equalize received symbol-rate samples ``r`` (BPSK ±1).

        Parameters
        ----------
        r:
            Received symbol-spaced complex samples (matched-filtered, sampled).
        training:
            Known BPSK symbols (±1), same indexing as the *output* symbol
            stream. Where a symbol is a training symbol (see ``train_mask``) the
            RLS update uses it; elsewhere the update is decision-directed.
        train_mask:
            Boolean array, True where ``training`` holds a known symbol. If
            ``training`` is given but ``train_mask`` is not, the first
            ``len(training)`` non-NaN entries are treated as a leading preamble.
        """
        r = np.asarray(r, dtype=complex)
        n = r.shape[0]
        n_w = self.n_ff + self.n_fb

        if training is not None:
            training = np.asarray(training)
            if train_mask is None:
                train_mask = ~np.isnan(training.astype(float))
        else:
            training = np.full(n, np.nan)
            train_mask = np.zeros(n, dtype=bool)

        w = np.zeros(n_w, dtype=complex)
        w[self.n_ff // 2] = 1.0  # centre feedforward tap = pass-through
        P = np.eye(n_w, dtype=complex) / self.delta

        fb = np.zeros(self.n_fb, dtype=complex)  # past decisions, newest first
        soft = np.full(n, np.nan, dtype=complex)
        bits = np.zeros(n, dtype=int)
        mse = np.full(n, np.nan)

        for k in range(self.n_ff - 1, n):
            ff_in = r[k - self.n_ff + 1 : k + 1][::-1]  # newest first
            u = np.concatenate([ff_in, fb])

            out = np.vdot(w, u)  # w^H u
            out_idx = k - self.decision_delay
            if out_idx < 0:
                continue

            # Desired symbol: training where known, else the hard decision.
            if train_mask[out_idx]:
                d = complex(training[out_idx])
            else:
                d = -1.0 + 0.0j if out.real < 0 else 1.0 + 0.0j

            # --- RLS update ---
            Pu = P @ u
            denom = self.lam + np.vdot(u, Pu)  # lam + u^H P u  (real, >0)
            gain = Pu / denom
            xi = d - out  # a-priori error
            w = w + gain * np.conj(xi)
            P = (P - np.outer(gain, np.conj(u) @ P)) / self.lam

            soft[out_idx] = out
            bits[out_idx] = 1 if out.real < 0 else 0
            mse[out_idx] = abs(xi) ** 2

            fb = np.roll(fb, 1)
            fb[0] = d

        return RLSResult(soft=soft, bits=bits, mse=mse)
