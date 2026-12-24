"""MMSE soft-interference-cancellation turbo equalizer (Tüchler–Singer).

The Phase 2 core (docs/design.md §4.2, §7 Phase 2.1/2.3) — "the actual novel/hard
work." A soft-in soft-out (SISO) equalizer that accepts *a priori* LLRs from the
LDPC decoder, cancels inter-symbol interference using soft symbol estimates, and
returns *extrinsic* LLRs; iterating equalizer↔decoder is turbo equalization.

Model (symbol-spaced, channel h known here — channel estimation from training is
the next integration step):

    y[n] = Σ_l h[l] x[n-l] + w[n],   w ~ CN(0, σ²),   x ∈ {+1,-1} (BPSK)

Per turbo iteration, from a priori LLRs L_a on the coded bits:

    x̄[n] = tanh(L_a[n]/2),   v[n] = 1 - x̄[n]²,   v̄ = mean(v)

A time-invariant approximate MMSE filter is designed once per iteration using
the average residual variance v̄ (Tüchler's low-complexity variant — one matrix
inverse per iteration instead of one per symbol):

    K0 = (v̄ · H Hᴴ + σ² I)⁻¹,   f0 = K0 s,   a = sᴴ f0
    μ  = a / (1 + (1-v̄) a),     g  = f0 / (1 + (1-v̄) a)

where s is the desired-symbol column of the channel matrix H. The estimate of
x[n] cancels the soft mean of every *other* symbol (soft IC) and applies g:

    x̂[n] = gᴴ y_win[n] - gᴴ H x̄_win[n]  with the desired symbol's mean excluded

Conditioned on x[n], x̂[n] ≈ μ x[n] + CN(0, μ(1-μ)), giving the extrinsic LLR

    L_e[n] = 4·Re(x̂[n]) / (1 - μ)

which is extrinsic in x[n] because x[n]'s own a priori mean was excluded from
the IC. Validated against three limits (see tests / scripts): iteration 0 (no a
priori) equals a plain MMSE-LE; a no-ISI channel recovers the AWGN LLRs; and
perfect a priori drives x̂ → x.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

__all__ = ["MMSETurboEqualizer", "TurboResult", "turbo_equalize_decode"]


@dataclass
class MMSETurboEqualizer:
    """Time-invariant approximate MMSE soft-IC equalizer for a known channel.

    Parameters
    ----------
    h:
        Symbol-spaced complex channel taps (h[0] is the main tap).
    noise_var:
        Complex noise power σ² = E|w|².
    half_window:
        Feedforward half-window; the filter spans ``2*half_window+1`` samples.
        Should comfortably cover the channel length.
    """

    h: np.ndarray
    noise_var: float
    half_window: int = 10

    def __post_init__(self) -> None:
        self.h = np.asarray(self.h, dtype=complex)
        self.L = self.h.shape[0]
        self.nw = int(self.half_window)
        self.nf = 2 * self.nw + 1  # observation window length
        # Channel matrix H (nf x (nf+L-1)): row i has h at cols i..i+L-1.
        ncol = self.nf + self.L - 1
        H = np.zeros((self.nf, ncol), dtype=complex)
        for i in range(self.nf):
            H[i, i : i + self.L] = self.h
        self.H = H
        # Desired-symbol column: symbol x[n] aligned so its main tap sits at the
        # window centre. Column index of offset-0 symbol is nw (see module math).
        self.desired_col = self.nw
        self.s = H[:, self.desired_col].copy()
        self.HHh = H @ H.conj().T  # nf x nf

    def _design(self, vbar: float):
        """Design the per-iteration filter g and gain μ for average variance vbar."""
        nf = self.nf
        f0 = _solve_mmse(vbar * self.HHh + self.noise_var * np.eye(nf), self.s)
        a = float(np.real(self.s.conj() @ f0))
        denom = 1.0 + (1.0 - vbar) * a
        g = f0 / denom
        mu = a / denom
        return g, mu

    def equalize(self, y: np.ndarray, la: np.ndarray | None = None) -> np.ndarray:
        """Return extrinsic LLRs for the coded BPSK bits given received ``y``.

        Parameters
        ----------
        y:
            Received symbol-rate samples (length N = number of transmitted
            symbols; ``y[n] = Σ_l h[l] x[n-l] + w[n]``).
        la:
            A priori LLRs on the coded bits (length N). None/zeros on the first
            iteration.
        """
        y = np.asarray(y, dtype=complex)
        n = y.shape[0]
        if la is None:
            la = np.zeros(n)
        la = np.asarray(la, dtype=float)

        xbar = np.tanh(np.clip(la, -30, 30) / 2.0)  # soft symbol means (real)
        # BPSK is constant-modulus, so 1 − |x̄|² IS the conditional variance here.
        v = 1.0 - xbar**2
        vbar = _vbar(v)

        g, mu = self._design(vbar)
        nw, L, nf = self.nw, self.L, self.nf

        # Feedforward filter applied to the window y_win[i] = y[n+nw-i] (the
        # order the channel matrix H is built in). With that convention
        #   ey[n] = gᴴ y_win = Σ_i conj(g[i]) y[n+nw-i] = conv(conj(g), y)[n+nw].
        # The same filter is applied to the *soft reconstruction* ŷ = conv(x̄,h)
        # so the two share alignment exactly; ey - icf cancels every symbol's
        # soft-mean contribution, and the desired symbol's own mean (combined
        # gain μ) is added back so its a priori LLR is excluded -> extrinsic.
        gconj = g.conj()

        def _apply(sig):
            return np.convolve(gconj, sig)[nw : nw + n]

        ey = _apply(y)
        yhat = np.convolve(xbar.astype(complex), self.h)[:n]
        icf = _apply(yhat)
        xhat = ey - (icf - mu * xbar)

        le = 4.0 * np.real(xhat) / max(1.0 - mu, 1e-6)
        return np.clip(le, -30, 30)



# Ridge on the MMSE normal equations, relative to the matrix's own scale so it costs
# nothing at any signal level. It exists for the genie callers that pass
# ``noise_var = 0`` (scripts/run_outage_diagnosis.py's perfect-CSI bound), where
# ``vbar·HHᴴ`` alone can be singular and ``np.linalg.inv`` returns garbage or raises.
#
# Sized by measurement, not by taste. At the proposed 1e-10 the perturbation is large
# enough to flip a knife-edge decode: `test_turbo_robust_acq.py::
# test_full_chain_decodes_over_audio` (spread_factor 8, SNR@4k 8 dB, seed 2 — a draw
# that test's own docstring records as marginal, 4 of 8 seeds decoding) fails at 1e-10
# and passes at 1e-11 and below. 1e-12 keeps two orders of margin under that boundary
# while still lifting an exactly-singular matrix off zero. A ridge is a safety net, so
# it belongs as far below the signal as it can while still being one.
MMSE_RIDGE = 1e-12


def _solve_mmse(M: np.ndarray, s: np.ndarray) -> np.ndarray:
    """``(M + eps·I)^-1 s`` with a scale-relative ridge; ``solve``, not ``inv``."""
    nf = M.shape[0]
    eps = MMSE_RIDGE * float(np.real(np.trace(M))) / nf
    return np.linalg.solve(M + eps * np.eye(nf), s)


def _vbar(v: np.ndarray) -> float:
    """Mean residual symbol variance, clamped to the alphabet's legitimate range.

    The upper clamp is the largest ``|point|²`` the constellation carries, not a
    flat 1.0: on 16/64-QAM the *conditional* variance (see
    ``Constellation.soft_symbol``) legitimately reaches 2.26, and clipping the
    mean back to 1.0 would half-undo that correction. For a constant-modulus
    alphabet — the BPSK ``tanh`` path here — ``v = 1 − |x̄|² ≤ 1`` already, so
    the clamp is inert and every existing result is unchanged. The lower clamp
    keeps the MMSE design well posed when the priors are saturated.
    """
    v = np.asarray(v, dtype=float)
    ceiling = max(1.0, float(np.max(v))) if v.size else 1.0
    return min(max(float(np.mean(v)), 1e-6), ceiling)

def _shift(a: np.ndarray, s: int) -> np.ndarray:
    """Return ``out`` with ``out[n] = a[n+s]`` (zero-filled out of range)."""
    n = a.shape[0]
    out = np.zeros(n, dtype=a.dtype)
    lo, hi = max(0, -s), min(n, n - s)
    if lo < hi:
        out[lo:hi] = a[lo + s : hi + s]
    return out


def equalize_time_varying(
    y: np.ndarray,
    h_series: np.ndarray,
    noise_var: float,
    la: np.ndarray | None = None,
    half_window: int = 12,
    block: int = 16,
    xbar_in: np.ndarray | None = None,
    v_in: np.ndarray | None = None,
    return_estimate: bool = False,
    tap_lead: int = 0,
) -> np.ndarray | tuple[np.ndarray, np.ndarray]:
    """MMSE soft-IC equalizer for a *time-varying* channel.

    Returns the extrinsic LLRs, or ``(xhat, mu)`` when ``return_estimate=True``.

    Same math as :class:`MMSETurboEqualizer` but the channel changes across the
    frame. The MMSE filter is redesigned per ``block`` symbols using the channel
    at the block centre (valid because Watterson coherence time ≫ a short block —
    e.g. ~80 symbols at 30 Hz / 2400 sps vs a block of 16), while the soft-IC
    reconstruction ``ŷ[n] = Σ_l h[n,l]·x̄[n-l]`` uses the full per-symbol channel.

    Parameters
    ----------
    y:
        Received symbol-rate samples, length N.
    h_series:
        Per-symbol channel taps, shape (N, L) (``h_series[n]`` are the taps seen
        by symbol n). A constant channel broadcast to (N, L) reproduces the
        static equalizer exactly.
    noise_var, la, half_window:
        As in :class:`MMSETurboEqualizer`.
    block:
        Symbols per filter redesign.
    tap_lead:
        Tap LEAD ``P``: ``h_series[n, j]`` is lag ``j − P`` rather than lag ``j``, i.e. the
        channel model becomes ``y[n] = Σ_j h[n,j]·x[n + P − j]`` and the first ``P`` taps
        hold energy arriving BEFORE the anchor (``docs/reference/
        prd_tap_alignment_2026-09-22.md`` §2). Two things change and nothing else: the
        desired-symbol column of the channel matrix moves from ``nw`` to ``nw + P``, and
        the soft-IC reconstruction shifts by ``P``. ``0`` — the default — is the strictly
        causal contract every published result was measured with, and the output is then
        bit-identical. The *estimator* must use the same lead
        (:func:`modem.channel_est.estimate_channel_ls`'s ``lead``); a mismatch
        mis-equalizes silently, which is why it is one config field, not two.
    """
    y = np.asarray(y, dtype=complex)
    h_series = np.asarray(h_series, dtype=complex)
    n = y.shape[0]
    L = h_series.shape[1]
    nw = int(half_window)
    nf = 2 * nw + 1
    P = int(tap_lead)
    if not 0 <= P < L:
        raise ValueError(f"tap_lead {P} outside [0, L={L})")

    # Soft symbol means x̄ and average residual variance v̄. BPSK derives them from
    # the a priori LLR (tanh); higher-order constellations pass complex ``xbar_in``
    # (and ``v_in``) precomputed by modem.constellation.soft_symbol.
    #
    # Known approximation, deliberately not fixed here: v̄ is a single scalar averaged
    # over the WHOLE frame, pilots and preamble included. Those positions are known, so
    # their residual variance is 0, which pulls v̄ below the data symbols' own value and
    # scales the extrinsic LLRs accordingly — measured ~8% at v̄ 1.0 → 0.30, i.e. well
    # under 0.5 dB and inside the r1/2 code's tolerance. A per-block (windowed) v̄ is a
    # redesign with its own cost and its own gate, not a hygiene fix.
    if xbar_in is not None:
        xbar = np.asarray(xbar_in, dtype=complex)
        # ``1 − |x̄|²`` is the *unconditional*-energy shortcut and is exact only for a
        # constant-modulus alphabet; a QAM caller must pass the conditional ``v_in``
        # from ``Constellation.soft_symbol`` (QAMTurboLink now does).
        v = 1.0 - np.abs(xbar) ** 2 if v_in is None else np.asarray(v_in, dtype=float)
        vbar = _vbar(v)
    else:
        if la is None:
            la = np.zeros(n)
        xbar = np.tanh(np.clip(np.asarray(la, float), -30, 30) / 2.0)
        vbar = _vbar(1.0 - xbar**2)

    # Per-block filter design -> per-symbol filter bank g_all (N, nf) and gain mu.
    g_all = np.zeros((n, nf), dtype=complex)
    mu = np.zeros(n)
    eye = np.eye(nf)
    for bstart in range(0, n, block):
        bend = min(bstart + block, n)
        centre = min(bstart + block // 2, n - 1)
        h_b = h_series[centre]
        H = np.zeros((nf, nf + L - 1), dtype=complex)
        for i in range(nf):
            H[i, i : i + L] = h_b
        # Column ``c`` of H multiplies x[n + nw − c + P] (the +P from the lead), so the
        # desired symbol x[n] sits at column ``nw + P``. That single index IS the lead as
        # far as the filter design is concerned — the matrix itself is unchanged, which is
        # why a led equalizer is not a new equalizer.
        s = H[:, nw + P]
        f0 = _solve_mmse(vbar * (H @ H.conj().T) + noise_var * eye, s)
        a = float(np.real(s.conj() @ f0))
        denom = 1.0 + (1.0 - vbar) * a
        g_all[bstart:bend] = (f0 / denom)[None, :]
        mu[bstart:bend] = a / denom

    # ey[n] = Σ_i conj(g_all[n,i]) y[n+nw-i]  (per-symbol filter correlation).
    ey = np.zeros(n, dtype=complex)
    for i in range(nf):
        ey += np.conj(g_all[:, i]) * _shift(y, nw - i)

    # ŷ[n] = Σ_l h_series[n,l] x̄[n+P-l]  (time-varying convolution; P = tap_lead, so
    # tap l is lag l−P and the default P=0 is the causal x̄[n−l]).
    yhat = np.zeros(n, dtype=complex)
    xbar_c = xbar.astype(complex)
    for l in range(L):
        yhat += h_series[:, l] * _shift(xbar_c, P - l)

    # icf[n] = Σ_i conj(g_all[n,i]) ŷ[n+nw-i]  (same filter as ey).
    icf = np.zeros(n, dtype=complex)
    for i in range(nf):
        icf += np.conj(g_all[:, i]) * _shift(yhat, nw - i)

    xhat = ey - (icf - mu * xbar)
    if return_estimate:
        # Equivalent-AWGN symbol estimate: x̂ ≈ μ·x + CN(0, μ(1−μ)); the caller
        # forms z = x̂/μ ≈ x + CN(0, (1−μ)/μ) and demaps against its constellation.
        return xhat, np.clip(mu, 1e-6, None)
    le = 4.0 * np.real(xhat) / np.clip(1.0 - mu, 1e-6, None)
    return np.clip(le, -30, 30)


@dataclass
class TurboResult:
    """Outcome of a turbo equalize/decode run."""

    message_bits: np.ndarray  # decoded message bits (length K)
    iterations: int  # turbo iterations actually run
    converged: bool  # decoder reached a valid codeword
    ber_history: list[float] = field(default_factory=list)  # optional per-iter msg BER


def turbo_equalize_decode(
    y: np.ndarray,
    channel_h: np.ndarray,
    noise_var: float,
    code,
    interleaver,
    decoder,
    n_iter: int = 6,
    half_window: int = 12,
    true_message: np.ndarray | None = None,
) -> TurboResult:
    """Run the turbo loop: MMSE soft-IC equalizer <-> LDPC decoder.

    The transmitter is assumed to be: message -> ``code.encode`` -> interleave ->
    BPSK (bit 0 -> +1) -> ``channel_h`` -> AWGN. Each iteration the equalizer
    produces extrinsic LLRs on the interleaved coded bits; these are
    deinterleaved into the decoder, whose extrinsic output is re-interleaved
    back as the equalizer's a priori for the next pass (docs/design.md §7 Phase
    2.3). Stops early when the decoder reaches a valid codeword.

    ``code``/``interleaver``/``decoder`` are duck-typed (``code.n``,
    ``code.message_bits``; ``interleaver.interleave/deinterleave``;
    ``decoder.decode`` returning an object with ``.llr`` and ``.success``), so
    this module needs no hard dependency on :mod:`fec`.

    Pass ``true_message`` to record a per-iteration message BER history (for
    diagnostics/plots); it is never used to influence decoding.
    """
    y = np.asarray(y, dtype=complex)
    n = code.n
    eq = MMSETurboEqualizer(channel_h, noise_var, half_window=half_window)

    la_eq = np.zeros(n)
    result = TurboResult(message_bits=np.zeros(code.k, dtype=int), iterations=0,
                         converged=False)
    for it in range(1, n_iter + 1):
        le_eq = eq.equalize(y, la_eq)  # extrinsic on interleaved coded bits
        la_dec = interleaver.deinterleave(le_eq)  # -> coded-bit order
        out = decoder.decode(la_dec)
        result.message_bits = np.asarray(code.message_bits(out.bits)).astype(int)
        result.iterations = it
        result.converged = bool(out.success)
        if true_message is not None:
            result.ber_history.append(
                float(np.mean(result.message_bits != true_message))
            )
        if out.success:
            break
        # Decoder extrinsic -> re-interleave -> equalizer a priori.
        la_eq = interleaver.interleave(out.llr - la_dec)
    return result
