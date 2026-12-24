"""Belief-propagation LDPC decoder (NumPy) — normalized min-sum.

Phase 2 soft-decision stage (docs/design.md §7 Phase 2.2), reimplemented in
NumPy per the Phase 2 decision (research velocity over reusing Codec2's C
decoder; that stays a Phase 3 speed option). It takes channel LLRs and returns
posterior LLRs + hard bits, with syndrome-based early termination.

Algorithm: flooding-schedule normalized min-sum on the Tanner graph. Min-sum is
the standard hardware-friendly approximation to sum-product; the scaling factor
``alpha`` (~0.8) compensates for its overestimate of check-to-variable
reliabilities. Everything is vectorised over the graph's edges, so a full
codeword decodes in a handful of NumPy ops per iteration rather than a Python
loop over 972 checks.

LLR sign convention: L > 0 favours bit 0, L < 0 favours bit 1 (i.e.
L = log P(bit=0)/P(bit=1)); hard decision is ``bit = (L < 0)``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["BPDecoder", "DecodeOutput"]

#: The scatter-free check update (2026-09-29 speed pass, exact); False is the `ufunc.at` form it replaced, the reference
#: a comparison sets in-process.
BP_SCATTER_FREE = True


@dataclass
class DecodeOutput:
    bits: np.ndarray  # hard-decided codeword bits (length N)
    llr: np.ndarray  # posterior LLRs (length N)
    iterations: int  # iterations actually run
    success: bool  # True if a valid codeword (zero syndrome) was reached


class BPDecoder:
    """Normalized min-sum decoder bound to a parity-check matrix.

    Parameters
    ----------
    H:
        Parity-check matrix (M, N) over GF(2).
    max_iter:
        Maximum flooding iterations.
    alpha:
        Min-sum normalization/scaling factor in (0, 1] (``method="minsum"`` only).
    method:
        ``"minsum"`` (default) — fast normalized min-sum. ``"sumproduct"`` — exact
        belief propagation (tanh check-node rule); ~0.3–0.35 dB better near
        threshold (measured, not the ~0.5–1 dB rule of thumb) at roughly 3x the
        cost, the right choice for deep-SNR floor-mode decoding.
    """

    def __init__(self, H: np.ndarray, max_iter: int = 50, alpha: float = 0.8,
                 method: str = "minsum") -> None:
        H = (np.asarray(H) & 1).astype(np.uint8)
        # The dense H is not kept: decoding reads only the edge list built below. Kept, it cost each decoder its
        # code's M x N bytes (8.3 MB on the coherent rungs), and a `--serve` station builds a rung's decoder in every
        # session's link, so a responder carried ~25 of them a session until the cyclic GC ran (stack-sim
        # tracemalloc, 2026-12-13 night: 34 -> 54 -> 88 decoders, 0.28 -> 0.73 GB over sessions 1-4). Decisions are
        # unchanged: nothing read ``self.H``.
        self.m, self.n = H.shape
        self.max_iter = max_iter
        self.alpha = alpha
        if method not in ("minsum", "sumproduct"):
            raise ValueError("method must be 'minsum' or 'sumproduct'")
        self.method = method
        # Edge list (one entry per Tanner-graph edge), grouped implicitly by the
        # check and variable index arrays.
        chk, var = np.nonzero(H)
        self._chk = chk.astype(np.intp)
        self._var = var.astype(np.intp)
        self._n_edges = chk.size
        # Per-check degree, precomputed (H is fixed for the decoder's lifetime).
        # A degree-1 check has no "other" edge, so its extrinsic message is
        # defined to be 0 — the convention ``_check_update`` enforces at the
        # ``isinf`` guard below, and which ``_check_update_sp`` must match.
        self._deg = np.zeros(self.m)
        np.add.at(self._deg, self._chk, 1.0)
        # Scatter-free fast path (2026-09-29 speed pass): `np.nonzero(H)` lists edges row-major, so
        # they are grouped by check and each check's edges are one contiguous segment -- per-check
        # minima become `np.minimum.reduceat` (exact) and per-check counts `np.bincount` (exact),
        # instead of NumPy's slow unbuffered `ufunc.at`. `BP_SCATTER_FREE = False` is the `ufunc.at` reference.
        sorted_ok = bool(chk.size) and bool(np.all(np.diff(self._chk) >= 0))
        self._fast = sorted_ok and np.all(self._deg > 0) and BP_SCATTER_FREE
        if self._fast:
            self._seg = np.flatnonzero(np.r_[True, self._chk[1:] != self._chk[:-1]])
            # Each check's edges are one contiguous run, so a per-check value spreads to its edges
            # by `np.repeat` over the degrees (a copy) rather than a gather through `chk` (WS-R,
            # algorithms first: the same values, ~half the memory traffic).
            self._deg_i = np.diff(np.r_[self._seg, chk.size])

    def decode(self, channel_llr: np.ndarray) -> DecodeOutput:
        """Decode from per-bit channel LLRs (length N)."""
        channel_llr = np.asarray(channel_llr, dtype=float)
        chk, var = self._chk, self._var
        m, n = self.m, self.n

        # Variable->check messages, initialised to the channel LLRs.
        vc = channel_llr[var].copy()
        cv = np.zeros(self._n_edges)

        bits = (channel_llr < 0).astype(np.uint8)
        post = channel_llr.copy()
        success = False
        it = 0
        for it in range(1, self.max_iter + 1):
            # --- check update ---
            cv = (self._check_update_sp(vc) if self.method == "sumproduct"
                  else self._check_update(vc))

            # --- variable update ---
            # total incoming per variable, then exclude self edge.
            if self._fast:
                total = channel_llr + np.bincount(var, weights=cv, minlength=n)
            else:
                total = channel_llr.copy()
                np.add.at(total, var, cv)
            vc = total[var] - cv

            # --- posterior + hard decision + syndrome check ---
            post = total
            bits = (post < 0).astype(np.uint8)
            if self._fast:
                # Per-check parity of the edge bits: XOR over each contiguous run (exact).
                odd = np.logical_xor.reduceat(bits[var].astype(bool), self._seg)
            else:
                syndrome = np.zeros(m, dtype=np.uint8)
                np.add.at(syndrome, chk, bits[var])
                odd = syndrome & 1
            if not np.any(odd):
                # A NaN posterior hard-decides to bit 0 everywhere, and the
                # all-zero vector satisfies every parity check — so a zero
                # syndrome alone is not evidence of a decode. Require the
                # posterior to be finite or ``success`` is a fabricated verdict.
                success = bool(np.all(np.isfinite(post)))
                break

        return DecodeOutput(bits=bits, llr=post, iterations=it, success=success)

    def _check_update(self, vc: np.ndarray) -> np.ndarray:
        """Normalized min-sum check-to-variable messages.

        For each check c and edge e: sign = product of signs of the *other*
        edges' messages, magnitude = min |message| over the *other* edges,
        scaled by alpha.
        """
        if self._fast:
            return self._check_update_runs(vc)
        chk = self._chk
        m = self.m
        mag = np.abs(vc)

        # Per-check parity of negative signs -> product of all signs in check.
        neg = (vc < 0).astype(np.intp)
        negcount = np.zeros(m, dtype=np.intp)
        np.add.at(negcount, chk, neg)
        total_sign = 1 - 2 * (negcount[chk] % 2)  # +1/-1, all edges in check
        # Exclude self: dividing by this edge's sign == multiplying (sign is ±1).
        self_sign = np.where(vc < 0, -1, 1)
        sign_excl = total_sign * self_sign

        # Two smallest magnitudes per check (to exclude the self edge cheaply).
        min1 = np.full(m, np.inf)
        np.minimum.at(min1, chk, mag)
        is_min1 = mag == min1[chk]
        mag_wo_min1 = np.where(is_min1, np.inf, mag)
        min2 = np.full(m, np.inf)
        np.minimum.at(min2, chk, mag_wo_min1)
        cnt_min1 = np.zeros(m)
        np.add.at(cnt_min1, chk, is_min1.astype(float))
        # If a check has two edges tied at min1, the "second min" is min1.
        min2 = np.where(cnt_min1 >= 2, min1, min2)

        mag_excl = np.where(is_min1, min2[chk], min1[chk])
        # Degree-1 checks (no "other" edge) -> min stays inf; treat as no info.
        mag_excl = np.where(np.isinf(mag_excl), 0.0, mag_excl)
        return self.alpha * sign_excl * mag_excl

    def _check_update_runs(self, vc: np.ndarray) -> np.ndarray:
        """:meth:`_check_update` on contiguous per-check runs, bit-identical to the scatter form it replaced
        (`fec/tests/test_bp_runs_exact.py`; the general ``ufunc.at`` form differs from both in the last bit).

        The same values in the same order: the sign parity is an XOR over each run, the two minima
        are ``minimum.reduceat`` as before, and per-check values reach their edges by ``repeat``.
        The product ``alpha * sign * mag`` is formed as ``alpha * mag`` negated where the sign is
        negative, which is the same IEEE result (negation is exact, signed zeros included)."""
        seg, deg = self._seg, self._deg_i
        mag = np.abs(vc)
        neg = vc < 0
        # Sign excluding self: the run's parity XOR this edge's own sign.
        flip = np.repeat(np.logical_xor.reduceat(neg, seg), deg) ^ neg
        min1 = np.minimum.reduceat(mag, seg)
        min1_e = np.repeat(min1, deg)
        is_min1 = mag == min1_e
        min2 = np.minimum.reduceat(np.where(is_min1, np.inf, mag), seg)
        # If a check has two edges tied at min1, the "second min" is min1.
        tied = np.add.reduceat(is_min1, seg, dtype=np.intp) >= 2
        min2 = np.where(tied, min1, min2)
        mag_excl = np.where(is_min1, np.repeat(min2, deg), min1_e)
        # Degree-1 checks (no "other" edge) -> min stays inf; treat as no info.
        mag_excl[np.isinf(mag_excl)] = 0.0
        out = self.alpha * mag_excl
        np.negative(out, out=out, where=flip)
        return out

    def _check_update_sp(self, vc: np.ndarray) -> np.ndarray:
        """Exact sum-product check-to-variable messages (tanh rule).

        cv_e = 2·atanh( ∏_{e'≠e} tanh(vc_{e'}/2) ). The product-excluding-self is
        computed per check from the per-check sum of log|tanh| (divide out the self
        edge) and the parity of signs — numerically robust with clipping.
        """
        chk = self._chk
        m = self.m
        t = np.tanh(np.clip(vc / 2.0, -30.0, 30.0))
        t = np.clip(t, -1.0 + 1e-12, 1.0 - 1e-12)
        # An exactly-zero message (a punctured/zero-padded LLR, or catastrophic
        # cancellation against a saturated ±28.32419 message) gives
        # ``log(0) = -inf``, then ``exp(-inf − -inf) = NaN`` below, and the NaN
        # propagates to the posterior. Clamp to the smallest magnitude that is
        # still representable: ``log(1e-300) = -690.8``, small enough to act as
        # "no information" and far too small to overflow ``logsum`` even on a
        # degree-20 check.
        mag = np.maximum(np.abs(t), 1e-300)

        logsum = np.zeros(m)
        np.add.at(logsum, chk, np.log(mag))
        neg = (t < 0).astype(np.intp)
        negcount = np.zeros(m, dtype=np.intp)
        np.add.at(negcount, chk, neg)
        total_sign = 1 - 2 * (negcount[chk] % 2)
        self_sign = np.where(t < 0, -1, 1)
        sign_excl = total_sign * self_sign

        prod_excl_mag = np.exp(logsum[chk] - np.log(mag))  # product over other edges
        prod_excl = np.clip(sign_excl * prod_excl_mag, -1.0 + 1e-12, 1.0 - 1e-12)
        cv = 2.0 * np.arctanh(prod_excl)
        # Degree-1 check: the product over the "other" edges is empty, which the
        # arithmetic above reads as 1.0 and turns into a fabricated ±28.32419.
        # Carry no information, exactly as ``_check_update`` does.
        return np.where(self._deg[chk] < 2, 0.0, cv)
