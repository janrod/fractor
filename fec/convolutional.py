"""Low-rate convolutional codes with soft-decision Viterbi decoding.

Why this exists. The deep-SNR floor mode (docs/archive/floor_mode_rethink.md) reaches its
error-free flutter floor with 802.11n LDPC-1/2 + interleaved repetition, and that
recipe *saturates* around −26/−27 dB @ 4 kHz: past full time diversity, more
repetition only adds correlated looks, and the residual wall is the base code's
AWGN sensitivity. Reaching WSPR/JT territory (−28 dB and below) was scoped there as
needing "a fundamental weak-signal code (K=32 convolutional + Fano, or a
purpose-built low-rate LDPC)" — not a bolt-on. This module is the convolutional
half of that: the weak-signal modes (WSPR is literally a constraint-length-32
rate-1/2 convolutional code) get their gain from a long-memory code that spreads
each information bit across many channel symbols, decoded with the full soft
information the non-coherent FSK demod already produces.

What is here. A general feed-forward rate-1/n convolutional encoder (n generator
polynomials, any constraint length K) and a soft-input Viterbi decoder. The code is
**zero-terminated**: K−1 flush bits drive the register back to the all-zero state so
the trellis both starts and ends known (a small rate loss, negligible at the frame
sizes here, in exchange for no tail-biting bookkeeping). Viterbi is exact ML for the
terminated trellis and fully practical for K up to ~13 (2^12 states) in vectorized
NumPy; K=32 would need sequential (Fano/stack) decoding and is out of scope here —
the point is to test whether a genuine low-rate code beats LDPC-1/2 + repetition at
the floor before reaching for the heavier decoder.

LLR convention. ``decode_soft`` takes per-coded-bit LLRs with the project-wide sign
``LLR > 0 ⇒ bit 0`` (matches :meth:`NoncoherentFSK.demodulate_llr` and the LDPC), so
the branch metric of an edge emitting coded bits ``c`` is ``Σ_j (1−2·c_j)·LLR_j``
(maximize over paths). No scaling or noise-variance term is needed — Viterbi is
invariant to a positive scale on the metrics.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .known_bits import KnownBits

__all__ = ["ConvCode", "STANDARD_POLYS"]

#: Path metric assigned to a pruned trellis node. Large enough that no survivor can climb
#: back out (a whole frame's metric is O(1e5)), finite so the arithmetic stays NaN-free, and
#: **assigned rather than added** at every hard-constrained step so a long run of known bits
#: cannot accumulate it.
_FORBIDDEN = -1e18


def _known_arrays(
    known: "KnownBits | None", k: int,
) -> tuple[np.ndarray | None, np.ndarray | None, np.ndarray | None]:
    """Validate a-priori knowledge against the block length; ``None``s if there is none.

    Returns ``(mask, values, llr)`` over the ``k`` message bits, ``llr`` the non-negative
    confidence with ``inf`` marking a hard claim.
    """
    if known is None or known.is_empty():
        return None, None, None
    if known.k != k:
        raise ValueError(
            f"known bits are for a {known.k}-bit block, this trellis carries {k}")
    return known.mask, known.values, known.llr


# Standard / known-good feed-forward generators, as octal tap masks with the
# current-input tap in the most-significant position (MATLAB poly2trellis order).
# The commented free distances are the textbook values; ConvCode.free_distance()
# recomputes them from the trellis, so a wrong or catastrophic generator is caught
# by the tests rather than trusted blindly.
STANDARD_POLYS: dict[str, tuple[int, tuple[int, ...]]] = {
    "k7_r12": (7, (0o171, 0o133)),            # rate 1/2, K=7, dfree=10 (the classic)
    "k9_r12": (9, (0o561, 0o753)),            # rate 1/2, K=9, dfree=12
    "k7_r13": (7, (0o171, 0o133, 0o165)),     # rate 1/3, K=7, dfree=15
    "k9_r13": (9, (0o557, 0o663, 0o711)),     # rate 1/3, K=9, dfree=18
    "k7_r14": (7, (0o135, 0o135, 0o147, 0o163)),  # rate 1/4, K=7, dfree=20
    "k11_r12": (11, (0o2335, 0o3661)),        # rate 1/2, K=11, dfree=14
    "k13_r12": (13, (0o10533, 0o17661)),      # rate 1/2, K=13, dfree=16
    "k15_r12": (15, (0o75063, 0o56711)),      # rate 1/2, K=15, dfree=18
}


@dataclass(frozen=True)
class _Trellis:
    """Precomputed terminated-trellis tables for one code."""

    states: int
    n: int  # output bits per input bit (rate 1/n)
    next_state: np.ndarray  # (states, 2) next state for input 0/1
    out_signs: np.ndarray   # (states, 2, n) as +1 (coded bit 0) / −1 (coded bit 1)
    pred_state: np.ndarray  # (states, 2) the two predecessor states of each state
    pred_input: np.ndarray  # (states, 2) the input on each predecessor edge


class ConvCode:
    """A feed-forward rate-1/n convolutional code with soft Viterbi decoding.

    Parameters
    ----------
    constraint_length:
        K; the shift register holds the current input plus ``K−1`` history bits.
        Decoder cost scales with the ``2^(K−1)`` states.
    polys:
        The ``n`` generator polynomials as octal tap masks, current-input tap in the
        MSB (position ``K−1``). Rate is ``1/n``.
    """

    def __init__(self, constraint_length: int, polys: tuple[int, ...]):
        if constraint_length < 2:
            raise ValueError("constraint_length must be >= 2")
        if len(polys) < 2:
            raise ValueError("need at least 2 generator polynomials (rate <= 1/2)")
        self.K = int(constraint_length)
        self.m = self.K - 1  # memory
        self.polys = tuple(int(p) for p in polys)
        self.n = len(self.polys)
        self.rate = 1.0 / self.n
        self._t = self._build_trellis()

    @classmethod
    def named(cls, name: str) -> "ConvCode":
        """Construct one of :data:`STANDARD_POLYS` by key (e.g. ``"k7_r12"``)."""
        K, polys = STANDARD_POLYS[name]
        return cls(K, polys)

    # ------------------------------------------------------------------ #
    def _build_trellis(self) -> _Trellis:
        m, n, K = self.m, self.n, self.K
        S = 1 << m
        next_state = np.zeros((S, 2), dtype=np.int64)
        out_signs = np.zeros((S, 2, n), dtype=np.float64)
        for s in range(S):
            for u in (0, 1):
                window = (u << m) | s  # K-bit window: input in MSB, history below
                for j, g in enumerate(self.polys):
                    bit = bin(window & g).count("1") & 1
                    out_signs[s, u, j] = 1.0 - 2.0 * bit
                next_state[s, u] = (u << (m - 1)) | (s >> 1)
        # Invert the trellis: each state has exactly two predecessors.
        pred_state = np.full((S, 2), -1, dtype=np.int64)
        pred_input = np.zeros((S, 2), dtype=np.int64)
        fill = np.zeros(S, dtype=np.int64)
        for s in range(S):
            for u in (0, 1):
                ns = next_state[s, u]
                pred_state[ns, fill[ns]] = s
                pred_input[ns, fill[ns]] = u
                fill[ns] += 1
        return _Trellis(S, n, next_state, out_signs, pred_state, pred_input)

    # ------------------------------------------------------------------ #
    def free_distance(self) -> int:
        """Free distance d_free: the minimum Hamming weight of a nonzero codeword.

        By linearity/time-invariance the lightest nonzero codeword is a single
        divergence from the all-zero state and return to it, so d_free is the
        weight of the input-1 edge out of state 0 plus the least-output-weight
        path back to state 0 (Dijkstra over the trellis, edge cost = output
        weight). A catastrophic generator has no finite return path of bounded
        weight and shows up as an anomalously small/degenerate value here.
        """
        import heapq

        t = self._t
        owt = ((1 - t.out_signs) / 2).sum(axis=2).astype(int)  # (S,2) output weights
        s1 = int(t.next_state[0, 1])
        w0 = int(owt[0, 1])
        best = {s1: w0}
        pq = [(w0, s1)]
        while pq:
            d, s = heapq.heappop(pq)
            if s == 0:
                return d
            if d > best.get(s, 1 << 30):
                continue
            for u in (0, 1):
                ns = int(t.next_state[s, u])
                nd = d + int(owt[s, u])
                if nd < best.get(ns, 1 << 30):
                    best[ns] = nd
                    heapq.heappush(pq, (nd, ns))
        raise RuntimeError("no return path to the zero state (catastrophic code?)")

    def is_catastrophic(self) -> bool:
        """True if the code is catastrophic (a finite number of channel errors can
        cause infinitely many decoded-bit errors).

        Test: a catastrophic feed-forward code has a **zero-output cycle through a
        nonzero state** — an all-zero output sequence produced by a nonzero (hence
        infinite-weight) input loop. Search the subgraph of zero-output edges among
        the nonzero states for a cycle (iterative DFS three-colouring). A good
        generator has none, so ``free_distance`` is then a trustworthy quality
        measure; this guards code selection when generators are searched, not looked
        up.
        """
        t = self._t
        owt = ((1 - t.out_signs) / 2).sum(axis=2).astype(int)  # (S,2) output weights
        # zero-output successors of each nonzero state (excluding state 0)
        succ = {}
        for s in range(1, t.states):
            nxt = [int(t.next_state[s, u]) for u in (0, 1)
                   if owt[s, u] == 0 and int(t.next_state[s, u]) != 0]
            succ[s] = nxt
        color = {}  # 0=grey (on stack), 1=black (done)
        for start in succ:
            if start in color:
                continue
            stack = [(start, iter(succ[start]))]
            color[start] = 0
            while stack:
                node, it = stack[-1]
                advanced = False
                for nb in it:
                    if color.get(nb) == 0:
                        return True  # back-edge -> cycle
                    if nb not in color:
                        color[nb] = 0
                        stack.append((nb, iter(succ[nb])))
                        advanced = True
                        break
                if not advanced:
                    color[node] = 1
                    stack.pop()
        return False

    def encoded_len(self, k: int) -> int:
        """Number of coded bits for a ``k``-bit message (includes the flush tail)."""
        return (k + self.m) * self.n

    def encode(self, message: np.ndarray) -> np.ndarray:
        """``k``-bit message -> ``(k+m)·n`` coded bits (zero-terminated).

        The ``m`` flush zeros appended to the message return the register to the
        all-zero state, so the decoder's trellis ends in a known state.
        """
        msg = np.asarray(message, dtype=np.int64).ravel()
        if msg.size and not np.all((msg == 0) | (msg == 1)):
            raise ValueError("message must be 0/1")
        bits = np.concatenate([msg, np.zeros(self.m, dtype=np.int64)])
        state = 0
        out = np.empty((bits.size, self.n), dtype=np.int64)
        # out_signs encodes the coded bits as +/-1; recover bit = (1 - sign)/2.
        for i, u in enumerate(bits):
            out[i] = ((1 - self._t.out_signs[state, u]) / 2).astype(np.int64)
            state = self._t.next_state[state, u]
        return out.reshape(-1)

    # ------------------------------------------------------------------ #
    def decode_soft(
        self, llr: np.ndarray, known: "KnownBits | None" = None,
    ) -> np.ndarray:
        """Soft-input Viterbi: coded-bit LLRs -> the ``k`` decoded message bits.

        ``llr`` is length ``(k+m)·n`` with ``LLR > 0 ⇒ coded bit 0`` (the project
        convention). Returns the ML message for the terminated trellis, with the
        ``m`` flush bits removed.

        ``known`` (:class:`fec.known_bits.KnownBits` over the ``k`` message bits, or
        ``None``) is the receiver's a-priori knowledge of the information bits
        (docs/reference/prior_art_phy.md §4). At a step whose input bit is claimed with a
        finite confidence ``La``, every edge carrying input ``u`` gets ``(1 − 2u)·L_a``
        added to its branch metric, where ``L_a = (1 − 2·value)·La`` is the signed a-priori
        LLR — the same ``2 × log-likelihood`` scale the channel term ``Σ (1 − 2c)·LLR``
        already uses, so a prior and the channel are weighed against each other correctly
        only when the channel LLRs are calibrated (the FSK demod's are, given its noise
        variance). At a step claimed with ``inf`` the other input's edges are **pruned**, so
        the survivor is the ML path *among the sequences that agree with the claim* — the
        mechanism the code's own zero-termination already uses: the ``m`` flush bits are
        known-zero inputs and pinning the terminal state is exactly what pruning their edges
        does. A soft prior can be outvoted by the channel; a hard one cannot.

        Two consequences, both measured rather than assumed. A claim consistent with the
        truth **never** turns a correct decode into a wrong one (the true path stays in the
        search set and gains at least as much metric as any rival — asserted in
        ``fec/tests/test_known_bits.py``). A **violated** hard claim removes the true path and
        the decoder returns the best wrong one; the CRC, not this decoder, is what keeps that
        from being delivered, and forcing CRC-covered bits weakens exactly the filters those
        bits provided (``docs/bench_results/known_bits_rung16_2026-09-27.md``). ``known=None``
        and an empty mask take the unconstrained path, bit-identical to the shipped decode.
        """
        t = self._t
        L = np.asarray(llr, dtype=np.float64).reshape(-1, self.n)
        T = L.shape[0]  # trellis steps = k + m
        if T <= self.m:
            raise ValueError("llr too short for even the flush tail")
        S = t.states
        k = T - self.m
        pm = np.full(S, _FORBIDDEN)
        pm[0] = 0.0
        back_state = np.empty((T, S), dtype=np.int64)  # chosen predecessor per node
        back_input = np.empty((T, S), dtype=np.int64)  # input on the chosen edge

        kn_mask, kn_vals, kn_llr = _known_arrays(known, k)
        # Per-edge prior sign for the two incoming edges of every state: +1 for input 0,
        # −1 for input 1 (the ``1 − 2u`` factor), hoisted out of the step loop.
        in_sign0 = 1.0 - 2.0 * t.pred_input[:, 0]
        in_sign1 = 1.0 - 2.0 * t.pred_input[:, 1]

        # branch metric for every (state, input): out_signs · LLR  (maximize).
        for step in range(T):
            bm = t.out_signs @ L[step]  # (S, 2)
            # Each state has exactly two incoming edges; pick the better path.
            c0 = pm[t.pred_state[:, 0]] + bm[t.pred_state[:, 0], t.pred_input[:, 0]]
            c1 = pm[t.pred_state[:, 1]] + bm[t.pred_state[:, 1], t.pred_input[:, 1]]
            if kn_mask is not None and step < k and kn_mask[step]:
                want = int(kn_vals[step])
                conf = float(kn_llr[step])
                if np.isinf(conf):
                    # Hard a-priori: prune every edge carrying the other input bit.
                    # `_FORBIDDEN` is assigned, never accumulated, so a long known run
                    # cannot drift the metric scale.
                    c0 = np.where(t.pred_input[:, 0] == want, c0, _FORBIDDEN)
                    c1 = np.where(t.pred_input[:, 1] == want, c1, _FORBIDDEN)
                else:
                    # Soft a-priori: ``(1 − 2u)·L_a`` per edge, L_a signed by the claim.
                    la = (1.0 - 2.0 * want) * conf
                    c0 = c0 + in_sign0 * la
                    c1 = c1 + in_sign1 * la
            take1 = c1 > c0
            pm = np.where(take1, c1, c0)
            back_state[step] = np.where(take1, t.pred_state[:, 1], t.pred_state[:, 0])
            back_input[step] = np.where(take1, t.pred_input[:, 1], t.pred_input[:, 0])

        # Traceback from the known terminal state 0.
        inputs = np.empty(T, dtype=np.int64)
        cur = 0
        for step in range(T - 1, -1, -1):
            inputs[step] = back_input[step, cur]
            cur = back_state[step, cur]
        return inputs[: T - self.m]
