"""Fractionally-spaced (T/2) MMSE soft-IC turbo equalizer.

Generalizes the symbol-spaced :class:`modem.turbo_eq.MMSETurboEqualizer` to ``Q`` samples per
symbol (``Q = 2`` is T/2). The motivation is a real limitation of symbol-spaced equalization
found by Fractor's own baud sweep: a symbol-rate equalizer inverts the *symbol-rate-aliased*
channel spectrum, so its performance depends on where the channel's delay falls relative to the
symbol grid. A path at a half-symbol delay folds the root-raised-cosine roll-off band with a
``exp(jπ) = −1`` phase, digging a spectral null the equalizer must invert — which enhances
noise and collapses performance (measured: a 2-path channel at 1.5-symbol delay ran FER 0.50
where the same channel at 1.0/2.0-symbol delay ran ~0.03). A T/2 equalizer sees the signal
*before* symbol-rate aliasing and synthesizes matched-filter + equalizer jointly, so it is
insensitive to that fractional delay / sampling phase.

This is the proven baseline, not a clean-sheet invention: fractionally-spaced equalizers are
standard for high-rate single-carrier modems (Gitlin & Weinstein, *BSTJ* 60(2), 1981 — a
2–3 dB gain over the symbol-spaced equalizer on worst-case excess-bandwidth channels), are used
in HF serial-tone receivers (MIL-STD-188-110B, STANAG 4285), and the fractionally-spaced
*turbo* case was derived by Otnes & Tüchler (EUSIPCO 2004) for exactly the HF waveforms Fractor
copies (docs/reference/comparison.md).

**Polyphase view (how the math stays the same).** With ``Q`` samples/symbol the received stream
splits into ``Q`` symbol-spaced phases ``r_q[n] = r[Q·n + q]``, and each phase sees the ``q``-th
polyphase component of the T/Q channel, ``c_q[Δ] = c[Q·Δ + q]``. So a fractionally-spaced
observation is just a *stacked* ``Q``-branch symbol-spaced observation, and the approximate
time-invariant MMSE soft-IC filter (Tüchler's one-inverse-per-iteration variant) is designed
over the taller stacked channel matrix. The extrinsic-LLR output is one value per symbol,
exactly as in the symbol-spaced case.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from modem.turbo_eq import MMSE_RIDGE, _solve_mmse, _vbar

#: Batched MMSE design (see `equalize_time_varying_fs`). False is the per-block loop, the reference
#: `modem/tests/test_turbo_eq_fs_batched.py` checks the batched design against (decision-identical, 2026-09-29).
_EQ_BATCHED = True
#: The dense rows×rows MMSE solve in the batched path instead of the banded Woodbury form (2026-11-06): the reference
#: `modem/tests/test_eq_banded.py` checks the banded design against.
_EQ_DENSE = False

__all__ = ["MMSEFractionalTurboEqualizer", "equalize_time_varying_fs"]


@dataclass
class MMSEFractionalTurboEqualizer:
    """Static-channel T/Q MMSE soft-IC equalizer, given the polyphase channel branches.

    Parameters
    ----------
    branches:
        The ``Q`` polyphase components of the T/Q channel, ``branches[q]`` being the
        symbol-spaced taps ``c_q`` seen by received phase ``q`` (each length ``L`` symbols).
        ``Q = len(branches)``; ``Q = 1`` reproduces :class:`MMSETurboEqualizer` exactly.
    noise_var:
        Per-sample complex noise power σ² (the same on every phase — white noise before the
        equalizer is white across polyphase branches).
    half_window:
        Feedforward half-window *in symbols*; each branch filter spans ``2·half_window+1``
        samples, so the stacked filter has ``Q·(2·half_window+1)`` taps.
    """

    branches: list
    noise_var: float
    half_window: int = 10

    def __post_init__(self) -> None:
        self.br = [np.asarray(c, dtype=complex) for c in self.branches]
        self.Q = len(self.br)
        self.L = max(c.shape[0] for c in self.br)
        self.nw = int(self.half_window)
        self.nf = 2 * self.nw + 1
        ncol = self.nf + self.L - 1
        # Stacked channel matrix: Q blocks of nf rows, one per polyphase branch. Row i of
        # block q holds branch q's taps at columns i..i+L-1, so column nw is the desired
        # symbol x[n] in every block — the same alignment the symbol-spaced equalizer uses.
        H = np.zeros((self.Q * self.nf, ncol), dtype=complex)
        for q, c in enumerate(self.br):
            for i in range(self.nf):
                H[q * self.nf + i, i : i + c.shape[0]] = c
        self.H = H
        self.s = H[:, self.nw].copy()
        self.HHh = H @ H.conj().T

    def _design(self, vbar: float):
        n = self.Q * self.nf
        f0 = _solve_mmse(vbar * self.HHh + self.noise_var * np.eye(n), self.s)
        a = float(np.real(self.s.conj() @ f0))
        denom = 1.0 + (1.0 - vbar) * a
        return f0 / denom, a / denom

    def equalize(self, r_branches, la: np.ndarray | None = None,
                 xbar_in: np.ndarray | None = None, v_in: np.ndarray | None = None):
        """Extrinsic LLRs (BPSK) or, with ``xbar_in``, the equalized symbol estimate.

        ``r_branches[q]`` is received phase ``q`` (length ``N`` symbols). Returns length-``N``
        extrinsic LLRs. Pass complex ``xbar_in`` (soft symbol means) for higher-order QAM, in
        which case the equivalent-AWGN estimate is returned instead (see the QAM link).
        """
        r = [np.asarray(rq, dtype=complex) for rq in r_branches]
        n = r[0].shape[0]
        if xbar_in is not None:
            xbar = np.asarray(xbar_in, dtype=complex)
            # ``1 − |x̄|²`` is the unconditional-energy shortcut, exact only for a
            # constant-modulus alphabet; QAM callers pass the conditional ``v_in``.
            v = 1.0 - np.abs(xbar) ** 2 if v_in is None else np.asarray(v_in, dtype=float)
        else:
            la = np.zeros(n) if la is None else np.asarray(la, dtype=float)
            xbar = np.tanh(np.clip(la, -30, 30) / 2.0).astype(complex)
            v = 1.0 - np.abs(xbar) ** 2
        vbar = _vbar(v)

        g, mu = self._design(vbar)
        nw, nf = self.nw, self.nf
        gblocks = [g[q * nf : (q + 1) * nf].conj() for q in range(self.Q)]

        def apply(gc, sig):
            return np.convolve(gc, sig)[nw : nw + n]

        ey = np.zeros(n, dtype=complex)
        icf = np.zeros(n, dtype=complex)
        for q in range(self.Q):
            ey += apply(gblocks[q], r[q])
            yhat_q = np.convolve(xbar, self.br[q])[:n]
            icf += apply(gblocks[q], yhat_q)
        xhat = ey - (icf - mu * xbar)

        if xbar_in is not None:
            return xhat, max(mu, 1e-6)
        le = 4.0 * np.real(xhat) / max(1.0 - mu, 1e-6)
        return np.clip(le, -30, 30)


def _block_designs_dense(hb, nf, L, nw, P, noise_var, vbar):
    """Every block's MMSE soft-IC design by the dense rows×rows solve (``_EQ_DENSE = True``, the reference
    the banded form is checked against). ``hb[q]`` is branch ``q``'s taps at each block centre, ``(nb, L)``.
    Returns ``(g, a, den)``: the per-block filters ``(nb, Q·nf)``, ``sᴴ·f0`` and ``1 + (1 − v̄)·a``."""
    Q, nb = len(hb), hb[0].shape[0]
    Hb = np.zeros((nb, Q * nf, nf + L - 1), dtype=complex)
    for q in range(Q):
        for i in range(nf):
            Hb[:, q * nf + i, i: i + L] = hb[q]
    sb = Hb[:, :, nw + P]                                       # (nb, Q*nf)
    HbH = np.conj(np.swapaxes(Hb, 1, 2))
    # tr(M)/rows for the scale-relative ridge, without forming M: tr(H·Hᴴ) is Σ|H|².
    tr = (vbar * np.sum(np.abs(Hb) ** 2, axis=(1, 2)) + Q * nf * noise_var) / (Q * nf)
    eye = np.eye(Q * nf)
    Mb = vbar * (Hb @ HbH) + noise_var * eye
    Mb = Mb + (MMSE_RIDGE * tr)[:, None, None] * eye
    f0b = np.linalg.solve(Mb, sb[:, :, None])[:, :, 0]
    ab = np.real(np.einsum("bi,bi->b", sb.conj(), f0b))
    denb = 1.0 + (1.0 - vbar) * ab
    return f0b / denb[:, None], ab, denb


_BAND_MASKS: dict = {}


def _band_mask(nf: int, L: int) -> np.ndarray:
    """``m[d, l, j] = 1`` when ``conj(h[l])·h[l+d]`` is a term of ``(Hᴴ·H)[j, j+d]`` for one branch's
    ``nf × (nf+L−1)`` convolution matrix: row ``i = j − l`` must lie in ``0 … nf−1``."""
    key = (nf, L)
    if key not in _BAND_MASKS:
        cols = nf + L - 1
        j = np.arange(cols)[None, None, :]
        d = np.arange(L)[:, None, None]
        l = np.arange(L)[None, :, None]
        m = (l >= np.maximum(0, j - nf + 1)) & (l <= np.minimum(L - 1 - d, j))
        _BAND_MASKS[key] = np.ascontiguousarray(m.astype(float))
    return _BAND_MASKS[key]


def _block_designs_banded(hb, nf, L, nw, P, noise_var, vbar):
    """Every block's MMSE soft-IC design through the banded Woodbury system (WS-R, algorithms first, 2026-11-06).

    The design is ``f0 = M⁻¹·s`` with ``M = c·I + v̄·H·Hᴴ`` and ``c = σ² + ridge·tr``. Woodbury gives
    ``f0 = (s − H·w)/c`` with ``A·w = Hᴴ·s`` and ``A = Hᴴ·H + (c/v̄)·I`` (the 2026-10-20 form). ``H`` stacks each
    branch's convolution matrix, so ``Hᴴ·H`` is Hermitian and banded with bandwidth ``L − 1``: its entries are
    the branches' tap correlations ``Σ_q conj(h_q[l])·h_q[l+d]`` over the rows a column pair shares, and
    ``Hᴴ·s`` is its column ``nw + P``. So ``A`` is formed from correlations and solved by a banded
    Cholesky, and no dense ``H`` is built. Exact algebra, a different factorisation: equal to the dense solve
    to ~1e-14 relative (`modem/tests/test_eq_woodbury.py`)."""
    Q, nb = len(hb), hb[0].shape[0]
    cols, p, j0 = nf + L - 1, L - 1, nw + P
    H = np.stack(hb, axis=1)                                    # (nb, Q, L)
    Hc = H.conj()
    prod = np.zeros((L, nb, L), dtype=complex)                  # prod[d, b, l] = Σ_q conj(h_q[l]) h_q[l+d]
    for d in range(L):
        prod[d, :, :L - d] = np.sum(Hc[:, :, :L - d] * H[:, :, d:], axis=1)
    G = np.matmul(prod, _band_mask(nf, L))                      # (L, nb, cols): G[d, b, j] = (HᴴH)[j, j+d]
    # tr(H·Hᴴ) = Σ|H|²: every row of a branch carries all L taps once.
    tr = (vbar * nf * np.sum(np.abs(H) ** 2, axis=(1, 2)) + Q * nf * noise_var) / (Q * nf)
    c = noise_var + MMSE_RIDGE * tr
    gam = c / vbar
    # The lower triangle of A in dense storage, offset by p on each side so every step below is a slice.
    N = cols + 2 * p
    idx = np.arange(cols)
    A = np.zeros((nb, N, N), dtype=complex)
    for d in range(L):
        A[:, p + idx[:cols - d] + d, p + idx[:cols - d]] = np.conj(G[d, :, :cols - d])
    rhs = np.zeros((nb, N), dtype=complex)                      # Hᴴ·s = column j0 of HᴴH
    rhs[:, p:p + cols] = np.where(idx <= j0, np.conj(A[:, p + j0, p:p + cols]), A[:, p:p + cols, p + j0])
    A[:, p + idx, p + idx] = A[:, p + idx, p + idx].real + gam[:, None]
    # Left-looking banded Cholesky A = L·Lᴴ in place, with the forward solve L·y = rhs fused in.
    y = np.zeros((nb, N), dtype=complex)
    dg = np.zeros((nb, cols))
    for jj in range(cols):
        J = p + jj
        row = A[:, J, J - p:J]                                  # L[j, j−p … j−1]
        dj = np.sqrt(A[:, J, J].real - np.einsum("bu,bu->b", row, row.conj()).real)
        dg[:, jj] = dj
        y[:, J] = (rhs[:, J] - np.einsum("bu,bu->b", row, y[:, J - p:J])) / dj
        below = A[:, J + 1:J + L, J - p:J]                      # L[j+s, j−p … j−1]
        A[:, J + 1:J + L, J] = (A[:, J + 1:J + L, J]
                                - np.matmul(below, row.conj()[:, :, None])[:, :, 0]) / dj[:, None]
    w = np.zeros((nb, N), dtype=complex)                        # Lᴴ·w = y
    for jj in range(cols - 1, -1, -1):
        J = p + jj
        w[:, J] = (y[:, J] - np.einsum("bs,bs->b", A[:, J + 1:J + L, J].conj(), w[:, J + 1:J + L])) / dg[:, jj]
    w = w[:, p:p + cols]
    # (H_q·w)[i] = Σ_l h_q[l]·w[i+l], and s[q, i] = h_q[j0 − i] where that tap exists.
    Hw = np.matmul(H, np.lib.stride_tricks.sliding_window_view(w, L, axis=1)[:, :nf, :].transpose(0, 2, 1))
    si = j0 - np.arange(nf)
    sb = np.where((si >= 0) & (si < L), H[:, :, np.clip(si, 0, L - 1)], 0.0).reshape(nb, Q * nf)
    f0b = (sb - Hw.reshape(nb, Q * nf)) / c[:, None]
    ab = np.real(np.einsum("bi,bi->b", sb.conj(), f0b))
    denb = 1.0 + (1.0 - vbar) * ab
    return f0b / denb[:, None], ab, denb


def equalize_time_varying_fs(
    r_branches,
    h_series_branches,
    noise_var: float,
    la: np.ndarray | None = None,
    half_window: int = 12,
    block: int = 16,
    xbar_in: np.ndarray | None = None,
    v_in: np.ndarray | None = None,
    return_estimate: bool = False,
    tap_lead: int = 0,
):
    """Time-varying T/Q MMSE soft-IC equalizer — the fractionally-spaced counterpart of
    :func:`modem.turbo_eq.equalize_time_varying`.

    ``r_branches[q]`` is received phase ``q`` (length ``N``); ``h_series_branches[q]`` is that
    phase's per-symbol polyphase channel taps, shape ``(N, L)``. The MMSE filter is redesigned
    per ``block`` symbols from the stacked channel at the block centre, while the soft-IC
    reconstruction uses the full per-symbol channel on every branch.

    ``tap_lead`` is the symbol-spaced lead ``P`` of :func:`modem.turbo_eq.equalize_time_varying`,
    applied identically here: every polyphase branch's taps are lags ``−P … L−1−P`` in symbols,
    the desired-symbol column moves to ``nw + P``, and the per-branch soft reconstruction shifts
    by ``P``. The branches share one lead because they share one stacked filter. Default ``0``
    reproduces the causal contract exactly.
    """
    r = [np.asarray(rq, dtype=complex) for rq in r_branches]
    hser = [np.asarray(hq, dtype=complex) for hq in h_series_branches]
    Q = len(r)
    n = r[0].shape[0]
    L = hser[0].shape[1]
    nw = int(half_window)
    nf = 2 * nw + 1
    P = int(tap_lead)
    if not 0 <= P < L:
        raise ValueError(f"tap_lead {P} outside [0, L={L})")

    if xbar_in is not None:
        xbar = np.asarray(xbar_in, dtype=complex)
        # ``1 − |x̄|²`` is the unconditional-energy shortcut, exact only for a
        # constant-modulus alphabet; QAM callers pass the conditional ``v_in``.
        v = 1.0 - np.abs(xbar) ** 2 if v_in is None else np.asarray(v_in, dtype=float)
    else:
        la = np.zeros(n) if la is None else np.asarray(la, dtype=float)
        xbar = np.tanh(np.clip(la, -30, 30) / 2.0).astype(complex)
        v = 1.0 - np.abs(xbar) ** 2
    vbar = _vbar(v)

    g_all = np.zeros((n, Q * nf), dtype=complex)   # stacked per-symbol filter bank
    mu = np.zeros(n)
    eye = np.eye(Q * nf)
    # All blocks' MMSE designs at once (2026-09-29 speed pass): the same per-block matrices and
    # the same LAPACK solve, issued as ONE stacked `np.linalg.solve` instead of a Python loop of
    # small ones -- 4368 separate solves in one profiled 0 dB burst decode. Equal to the loop to
    # floating-point rounding (1e-14 relative; the stacked matmul takes another BLAS path), decisions
    # identical over the validation corpus; `_EQ_BATCHED = False` is the loop, the reference.
    starts = np.arange(0, n, block)
    if _EQ_BATCHED and starts.size:
        centres = np.minimum(starts + block // 2, n - 1)
        hb = [hser[q][centres] for q in range(Q)]               # (nb, L) per branch
        design = _block_designs_dense if _EQ_DENSE else _block_designs_banded
        gb, ab, denb = design(hb, nf, L, nw, P, noise_var, vbar)
        # Every symbol of block k uses block k's filter: a repeat, the same values the per-block
        # assignment loop wrote.
        g_all = np.repeat(gb, block, axis=0)[:n]
        mu = np.repeat(ab / denb, block)[:n]
    else:
        for bstart in range(0, n, block):
            bend = min(bstart + block, n)
            centre = min(bstart + block // 2, n - 1)
            H = np.zeros((Q * nf, nf + L - 1), dtype=complex)
            for q in range(Q):
                h_b = hser[q][centre]
                for i in range(nf):
                    H[q * nf + i, i : i + L] = h_b
            # Desired-symbol column: ``nw + P`` (the lead), the same index in every branch
            # block — see modem.turbo_eq.equalize_time_varying for the derivation.
            s = H[:, nw + P]
            f0 = _solve_mmse(vbar * (H @ H.conj().T) + noise_var * eye, s)
            a = float(np.real(s.conj() @ f0))
            denom = 1.0 + (1.0 - vbar) * a
            g_all[bstart:bend] = (f0 / denom)[None, :]
            mu[bstart:bend] = a / denom

    # Soft interference cancellation, then the filter bank: x̂ = Σ_q Σ_i conj(g_qi)·(r_q − ŷ_q)[n + nw − i] + μ·x̄,
    # with ŷ_q[n] = Σ_l h_q[n, l]·x̄[n + P − l]. Each sum is one row-wise contraction against a sliding window of
    # the zero-padded stream (2026-11-06, WS-R algorithms first; was one shifted vector op per tap, ~120 a call).
    # The same terms; r_q − ŷ_q is formed before the filter instead of filtering each and subtracting.
    xbar_c = xbar.astype(complex)
    xp = np.concatenate([np.zeros(L - 1, dtype=complex), xbar_c, np.zeros(P, dtype=complex)])
    xwin = np.lib.stride_tricks.sliding_window_view(xp, L + P)[:n, P:][:, ::-1]      # xwin[n, l] = x̄[n + P − l]
    xhat = mu * xbar
    for q in range(Q):
        dq = r[q] - np.einsum("nl,nl->n", hser[q], xwin)
        dp = np.concatenate([np.zeros(nw, dtype=complex), dq, np.zeros(nw, dtype=complex)])
        dwin = np.lib.stride_tricks.sliding_window_view(dp, nf)[:n, ::-1]            # dwin[n, i] = d_q[n + nw − i]
        xhat = xhat + np.einsum("ni,ni->n", np.conj(g_all[:, q * nf:(q + 1) * nf]), dwin)
    if return_estimate:
        return xhat, np.clip(mu, 1e-6, None)
    le = 4.0 * np.real(xhat) / np.clip(1.0 - mu, 1e-6, None)
    return np.clip(le, -30, 30)
