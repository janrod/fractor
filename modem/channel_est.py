"""Least-squares symbol-spaced channel estimation from known training.

Bridges Phase 1 and Phase 2: the turbo equalizer (`modem/turbo_eq.py`) needs the
symbol-spaced channel taps, but on the real bench the channel is the *unknown,
time-varying* Watterson channel. The serial-tone frame already carries known
training (preamble + midambles, `modem/serial_tone.py`); this module estimates
the channel from those known symbols by least squares.

Model over a contiguous region of known symbols t[n] passed through an L-tap
channel:

    r[n] = Σ_{l=0}^{L-1} h[l] t[n-l] + w[n]

Stacking the equations where the whole tap window is known gives r = A h + w
with A[k, l] = t[n_k − l]; the LS estimate is ĥ = (Aᴴ A)⁻¹ Aᴴ r. Because the
channel fades, a single estimate over one training cluster is a *snapshot* valid
near that cluster; tracking a fading channel means estimating per cluster
(preamble, each midamble) and interpolating — the block-wise strategy the fading
turbo integration will use.
"""

from __future__ import annotations

import numpy as np

__all__ = ["estimate_channel_ls"]


def estimate_channel_ls(
    r_region: np.ndarray,
    t_region: np.ndarray,
    n_taps: int,
    ridge: float = 0.0,
    lead: int = 0,
) -> np.ndarray:
    """Estimate ``n_taps`` symbol-spaced channel taps from a training region.

    Parameters
    ----------
    r_region:
        Received symbols over a contiguous region, aligned with ``t_region``.
    t_region:
        The known transmitted symbols over the same region (±1 for BPSK). Must
        be at least ``n_taps`` long.
    n_taps:
        Channel length L to estimate (choose ≳ delay spread in symbols).
    ridge:
        Optional Tikhonov regularization added to the normal equations
        (stabilises the solve when the training is short or ill-conditioned).
    lead:
        Tap LEAD ``P``: fit lags ``−P … L−1−P`` instead of ``0 … L−1``, so the
        estimate can hold energy arriving *before* the anchor (``docs/reference/
        prd_tap_alignment_2026-09-22.md`` §2). ``0`` — the default — is the
        strictly causal fit every published result was measured with, and the
        returned array is then byte-identical. With ``lead > 0`` element ``j`` of
        the result is lag ``j − P``, so the reference tap moves to index ``P``;
        every consumer must apply the same ``lead``, which is why it is threaded
        from one config field rather than chosen per call site.

    Returns
    -------
    Complex channel estimate ``ĥ`` of length ``n_taps`` (``ĥ[lead]`` is the
    zero-lag tap; ``ĥ[0]`` with the default ``lead=0``). Returns NaNs if there
    are too few equations.
    """
    r = np.asarray(r_region, dtype=complex)
    t = np.asarray(t_region, dtype=complex)
    L = int(n_taps)
    P = int(lead)
    n = t.shape[0]
    if n < L:
        raise ValueError(f"training region ({n}) shorter than n_taps ({L})")
    if not 0 <= P < L:
        raise ValueError(f"lead {P} outside [0, n_taps={L})")

    # Rows with the whole tap window inside the known region: the most positive lag is
    # L-1-P (so n >= L-1-P) and the most negative is -P (so n+P <= len-1). The equation
    # count is len-L+1 for ANY lead, so the `2L-1` minimum run length every caller gates
    # on is unchanged — a led fit is exactly as determined as a causal one.
    rows = np.arange(L - 1 - P, n - P)
    if rows.size < L:
        return np.full(L, np.nan, dtype=complex)
    A = np.empty((rows.size, L), dtype=complex)
    for k, nk in enumerate(rows):
        A[k, :] = t[nk + P - np.arange(L)]
    b = r[rows]

    AhA = A.conj().T @ A
    if ridge > 0:
        AhA = AhA + ridge * np.eye(L)
    h_hat = np.linalg.solve(AhA, A.conj().T @ b)
    return h_hat
