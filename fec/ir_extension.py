"""Incremental redundancy by code EXTENSION — new parity for a frame that was sent in full.

PARKED: (2026-09-30) measured through the station chain and FALSIFIED before wiring — one exact
432-bit increment rescues 0-13% of lost frames against a 45% kill line, because the chain's
losses are outages (~30% first-pass bit errors), not near misses
(``docs/reference/prd_ir_harq_extension_2026-09-30.md``). Nothing the station runs reaches it;
it stays so ``scripts/run_ir_rescue_chain.py`` reproduces the result, and for a turbo-integrated
IR should that ever be designed. Register row ``ir_extension``.

Why this exists rather than :class:`fec.harq.IRScheme`. ``IRScheme`` reveals parity a first
transmission *withheld*: increment 0 is a punctured high-rate subset of a rate-1/2 mother code,
later increments uncover the rest. That fits a ladder that transmits punctured codes. This one
does not: rungs 1-3 transmit the WHOLE rate-1/2 802.11n code and rung 0 a whole rate-3/4 code, so
there is no withheld parity to send (rung v4-1 alone punctures, 1944 -> 1620). A frame that failed
has already received every bit its code has. (Read 2026-09-30 from the ladder's own
``QAMTurboConfig``; ``docs/reference/prd_ir_harq_extension_2026-09-30.md``.)

So an increment here is NEW parity over the same information bits, and the receiver decodes it
jointly with the failed frame's stored soft observation::

            I (k)            P1 (n-k)        E (n-k)
    H1  [ H[:, info]      |  H[:, par]  |      0       ]    the transmitted code
    HE  [ H[:, info] ∘ π  |      0      |   identity   ]    one row per extension bit

Extension bit ``r`` is the parity of row ``r`` of the code's information part applied to a fixed
pseudo-random permutation ``π`` of the message: ``E[r] = H[r, info] · msg[π]``. That is an
LDGM-style extension — each bit is its OWN check over a sparse set (~5-7) of message bits — and
it is chosen over extending with a second copy of the full code for a measured reason: the
802.11n parity part is a staircase, so revealing a subset of a second copy's parity leaves most
of its rows with one unknown parity bit and the exact bits constrain almost nothing (3 rescues
in 55 failures at Eb/N0 0.6 dB with 432 bits, 2026-09-30). With an identity parity part, every
revealed bit is a complete check and every unrevealed one simply drops out.

Increments are the first ``m`` extension bits in a fixed PN ``order``. Their bits reach the
receiver EXACT: in the deployable they ride as ordinary payload in a frame that is itself coded
and CRC-checked, so a decoded increment is known bit-for-bit and enters the joint decoder as a
saturated LLR. This module guarantees the code arithmetic; whether the joint decode rescues
failed frames on the real receiver is a measurement (``scripts/run_ir_rescue_chain.py``).

Sign convention is :class:`fec.bp_decoder.BPDecoder`'s: a positive LLR means bit 0.
"""

from __future__ import annotations

import numpy as np

from fec.bp_decoder import BPDecoder
from fec.ldpc import LDPCCode

__all__ = ["IRExtension", "KNOWN_LLR"]

#: LLR given to an extension bit that arrived exact (inside a CRC-checked frame). Large enough to
#: dominate any channel observation the min-sum decoder sees, small enough that the normalised
#: min-sum arithmetic stays well inside float range.
KNOWN_LLR = 30.0


class IRExtension:
    """New parity over a permutation of the same message, decoded jointly with the old frame.

    Parameters
    ----------
    code:
        The transmitted systematic LDPC code (``H``, ``info_cols``, ``parity_cols``).
    seed:
        Seeds the message permutation ``perm`` and the reveal ``order``. Both ends must use the
        same value; it is a constant of the protocol, not a negotiated one.
    max_iter, alpha:
        The joint min-sum decoder's settings.
    """

    def __init__(self, code: LDPCCode, seed: int = 0x1E7, max_iter: int = 50,
                 alpha: float = 0.8) -> None:
        self.code = code
        n, k = int(code.n), int(code.k)
        info = np.asarray(code.info_cols)
        if info.size != k or np.asarray(code.parity_cols).size != n - k:
            raise ValueError("code must be systematic with k info and n-k parity columns")
        rng = np.random.default_rng(seed)
        #: extension information position j carries message bit perm[j]
        self.perm = rng.permutation(k)
        H = (np.asarray(code.H) & 1).astype(np.uint8)
        m = H.shape[0]
        #: reveal order over the m extension bits (an increment of size s = the first s)
        self.order = rng.permutation(m)
        #: A[r, j] = 1 when extension bit r includes message bit j (in MESSAGE order)
        A = np.zeros((m, k), dtype=np.uint8)
        A[:, self.perm] = H[:, info]
        self._A = A
        Hj = np.zeros((2 * m, n + m), dtype=np.uint8)
        Hj[:m, :n] = H
        # Message bit j sits at codeword position info[j]; extension row r checks A[r] against
        # those positions plus its own extension variable.
        Hj[m:, info] = A
        Hj[m:, n:] = np.eye(m, dtype=np.uint8)
        self.H_joint = Hj
        self._H1 = H
        self.n, self.k, self.n_ext = n, k, m
        self._decoder = BPDecoder(Hj, max_iter=max_iter, alpha=alpha)

    # ------------------------------------------------------------------ #
    def parity(self, message: np.ndarray) -> np.ndarray:
        """All extension bits of ``message``, in row order."""
        msg = (np.asarray(message) & 1).astype(np.uint8)
        if msg.size != self.k:
            raise ValueError(f"message length {msg.size} != k={self.k}")
        return ((self._A.astype(np.int64) @ msg) & 1).astype(np.uint8)

    def increment(self, message: np.ndarray, size: int) -> np.ndarray:
        """The first ``size`` extension bits in reveal order."""
        if not 0 < size <= self.n_ext:
            raise ValueError(f"increment size {size} outside 1..{self.n_ext}")
        return self.parity(message)[self.order[:size]]

    def is_joint_codeword(self, message: np.ndarray) -> bool:
        """Does ``[codeword, extension bits]`` satisfy both parts? (a self-check)"""
        c1 = np.asarray(self.code.encode((np.asarray(message) & 1).astype(np.uint8)))
        x = np.concatenate([c1, self.parity(message)]).astype(np.uint8)
        return not np.any((self.H_joint.astype(np.int64) @ x) & 1)

    def decode(self, channel_llr: np.ndarray, increment_bits: np.ndarray):
        """Jointly decode a stored failed frame with an exact increment.

        ``channel_llr`` is the failed reception's coded-bit LLRs in the transmitted code's column
        order (length ``n``; punctured positions 0), exactly what ``RungRx.channel_llr`` and the
        Chase accumulators hold. ``increment_bits`` are the first ``m`` extension bits.

        Returns ``(success, message_bits)``: ``success`` is the TRANSMITTED code's syndrome check
        on the decoded codeword. Not the joint one: unrevealed extension bits are unknowns the
        frame does not need. The caller still runs the frame CRC and matches the target
        sequence number -- a codeword that is a different frame is what those checks refuse.
        """
        llr = np.asarray(channel_llr, dtype=float)
        if llr.size != self.n:
            raise ValueError(f"channel_llr length {llr.size} != n={self.n}")
        inc = (np.asarray(increment_bits) & 1).astype(np.uint8)
        m = inc.size
        if not 0 < m <= self.n_ext:
            raise ValueError(f"increment size {m} outside 1..{self.n_ext}")
        full = np.zeros(self.n + self.n_ext)
        full[:self.n] = llr
        full[self.n + self.order[:m]] = KNOWN_LLR * (1.0 - 2.0 * inc)
        out = self._decoder.decode(full)
        c1 = (np.asarray(out.bits)[:self.n] & 1).astype(np.uint8)
        ok = not np.any((self._H1.astype(np.int64) @ c1) & 1)
        return bool(ok), np.asarray(self.code.message_bits(c1)).astype(np.uint8)
