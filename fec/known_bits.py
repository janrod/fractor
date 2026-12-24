"""KnownBits — what the receiver already knows about a block before it decodes it.

Why this exists (docs/reference/prior_art_phy.md §4, "a priori (known-bit) decoding").
WSJT-X's AP decoding is a first-class decoder mode in FT4/FT8/FST4/Q65, and its authors
measure it at **1.9 dB on AWGN and 3.3 dB on the ITU channel whose parameters are
``ccir_moderate``'s**, rising to 10.3 dB at 10 Hz spread. Their mechanism is stated
numerically: at maximum AP the decoder knows **62 of 77 message bits** and "the decoder's
task can be reduced to determining the remaining 15 bits."

Fractor's position differs from theirs in one way that matters. FT8 *hypothesises*
callsigns and pays a false-decode budget per hypothesis; our known bits fall in two
classes. Some are known **exactly** — the frame-format version is a build constant, and a
frame that fits a 96-bit block cannot carry a 10-bit ``length`` above 1 — so for those
there is no hypothesis to check. Others are *predictable* rather than known (``seq``,
``ack_seq``, the peer's SNR report), and a **violated** assumption steers the decoder away
from the truth. That is the risk this type exists to make explicit and measurable, not to
hide: each claim carries a confidence, ``inf`` for a hard claim the trellis must obey and
a finite a-priori LLR magnitude for a soft one it may outvote.

The layering, deliberately narrow. This is **receiver-side knowledge about a frame the
receiver is already expecting**: no wire field, no handshake, no waveform change. One value
type crosses the link -> PHY boundary:

    arq (what the session expects)  ->  KnownBits(mask, values, llr)  ->  fec decoder

and every decoder entry point takes it as an optional keyword defaulting to ``None``, which
reproduces the shipped decode bit-for-bit. Positions index the **information block** the
PHY carries (the ``k``-bit frame block for the convolutional crawl family).

Evidence: what this is worth on Fractor's own waveforms is measured, not inherited —
``docs/bench_results/known_bits_2026-09-23.md`` (the placement finding: 0.02 dB on the
972-bit block, 0.83 dB on the 96-bit crawl block with the whole header known) and
``docs/bench_results/known_bits_rung16_2026-09-27.md`` (the certain set through the station
chain, and the false-accept cost of forcing CRC-covered bits).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["KnownBits"]


@dataclass(frozen=True, eq=False)
class KnownBits:
    """A-priori knowledge of some bits of one ``k``-bit block.

    Parameters
    ----------
    mask:
        Boolean array of length ``k``; ``True`` where the receiver claims to know the bit.
    values:
        ``0``/``1`` array of length ``k``. Only positions where ``mask`` is ``True`` are
        read; the rest are ignored (and forced to 0 on construction, so two instances
        that assert the same thing compare equal).
    llr:
        Non-negative a-priori LLR **magnitude** per position, on the same scale as the
        channel LLRs the decoder sees (``LLR > 0 ⇒ bit 0`` is the project convention, so
        the signed prior at a claimed position is ``(1 − 2·value)·llr``). ``inf`` is a
        hard claim: the trellis prunes every path that disagrees. Positions outside the
        mask are forced to 0. Omitted means ``inf`` everywhere the mask is set.

    Construct with the classmethods rather than the raw triple — they validate lengths and
    values, which is the whole point of having a type here instead of loose arrays.
    """

    mask: np.ndarray
    values: np.ndarray
    llr: np.ndarray | None = None

    def __post_init__(self) -> None:
        mask = np.asarray(self.mask, dtype=bool).ravel()
        values = np.asarray(self.values).ravel()
        if values.size != mask.size:
            raise ValueError(
                f"mask ({mask.size}) and values ({values.size}) must be the same length")
        values = values.astype(np.int8, copy=True)
        if values.size and not np.all((values == 0) | (values == 1)):
            raise ValueError("values must be 0/1")
        values[~mask] = 0
        if self.llr is None:
            llr = np.where(mask, np.inf, 0.0)
        else:
            llr = np.asarray(self.llr, dtype=np.float64).ravel().copy()
            if llr.size != mask.size:
                raise ValueError(f"llr ({llr.size}) must be the block length ({mask.size})")
            if np.any(np.isnan(llr)) or np.any(llr < 0):
                raise ValueError("llr must be a non-negative magnitude (inf for a hard claim)")
            llr[~mask] = 0.0
        object.__setattr__(self, "mask", mask)
        object.__setattr__(self, "values", values)
        object.__setattr__(self, "llr", llr)

    def __eq__(self, other: object) -> bool:
        """Two claims are equal when they assert the same bits at the same confidence — the
        dataclass default cannot say so for arrays, and the arrays are the whole content."""
        if not isinstance(other, KnownBits):
            return NotImplemented
        return (np.array_equal(self.mask, other.mask)
                and np.array_equal(self.values, other.values)
                and np.array_equal(self.llr, other.llr))

    # ------------------------------------------------------------------ #
    @classmethod
    def empty(cls, k: int) -> "KnownBits":
        """Know nothing — the control arm, and what ``None`` means at every decoder."""
        return cls(np.zeros(int(k), dtype=bool), np.zeros(int(k), dtype=np.int8))

    @classmethod
    def from_positions(cls, k: int, positions, values, confidence=np.inf) -> "KnownBits":
        """Know the bits at ``positions`` (indices into the ``k``-bit block).

        ``confidence`` is the a-priori LLR magnitude: a scalar for all positions or one per
        position; ``inf`` (default) is a hard claim.
        """
        k = int(k)
        pos = np.asarray(positions, dtype=np.int64).ravel()
        val = np.asarray(values, dtype=np.int64).ravel()
        if pos.size != val.size:
            raise ValueError("positions and values must be the same length")
        if pos.size and (pos.min() < 0 or pos.max() >= k):
            raise ValueError(f"positions must lie in [0, {k})")
        if np.unique(pos).size != pos.size:
            raise ValueError("duplicate position")
        conf = np.broadcast_to(np.asarray(confidence, dtype=np.float64), pos.shape)
        mask = np.zeros(k, dtype=bool)
        vals = np.zeros(k, dtype=np.int8)
        llr = np.zeros(k, dtype=np.float64)
        mask[pos] = True
        vals[pos] = val
        llr[pos] = conf
        return cls(mask, vals, llr)

    @classmethod
    def from_prefix(cls, k: int, bits, confidence=np.inf) -> "KnownBits":
        """Know the leading ``len(bits)`` bits — where a frame header actually sits.

        ``arq.frame.Frame.to_bits`` packs header-then-payload-then-CRC MSB-first, so a
        whole-header expectation is a **prefix** of the block. Whether that placement helps
        a convolutional decoder is a measurement, not an assumption: it is the least useful
        place (``known_bits_2026-09-23.md``, placement dominates count 3.6×).
        """
        bits = np.asarray(bits, dtype=np.int64).ravel()
        if bits.size > int(k):
            raise ValueError(f"prefix ({bits.size}) longer than the block ({k})")
        return cls.from_positions(k, np.arange(bits.size), bits, confidence)

    # ------------------------------------------------------------------ #
    @property
    def k(self) -> int:
        """Block length this knowledge is about."""
        return int(self.mask.size)

    @property
    def count(self) -> int:
        """How many bits are claimed known (hard or soft)."""
        return int(self.mask.sum())

    @property
    def fraction(self) -> float:
        """Known fraction of the block (FT8's maximum-AP figure is 62/77 = 0.81)."""
        return self.count / self.k if self.k else 0.0

    @property
    def is_hard(self) -> bool:
        """True when every claim is a hard (``inf``) constraint — the prune path."""
        return bool(np.all(np.isinf(self.llr[self.mask]))) if self.count else True

    def is_empty(self) -> bool:
        """True when nothing is claimed — decoding is then bit-identical to shipped."""
        return self.count == 0

    def signed_llr(self) -> np.ndarray:
        """The a-priori LLR per block position, signed by the project convention
        (``> 0 ⇒ bit 0``); 0 where nothing is claimed, ``±inf`` on a hard claim."""
        return np.where(self.mask, (1.0 - 2.0 * self.values) * self.llr, 0.0)

    def merged_with(self, other: "KnownBits") -> "KnownBits":
        """Union of two claims over the same block; a position claimed by both must agree
        and keeps the larger confidence. Raises on a contradiction rather than picking."""
        if other.k != self.k:
            raise ValueError(f"cannot merge claims over {self.k} and {other.k} bits")
        both = self.mask & other.mask
        if np.any(self.values[both] != other.values[both]):
            raise ValueError("the two claims contradict each other")
        mask = self.mask | other.mask
        values = np.where(self.mask, self.values, other.values)
        llr = np.maximum(self.llr, other.llr)
        return KnownBits(mask, values, llr)

    def agrees_with(self, message) -> bool:
        """True when every claimed bit matches ``message`` — i.e. the assumption held.

        The measurement hook for the risk arm: a violated assumption is not a decoder
        error, it is the receiver having been wrong about the sender, and the question it
        raises is whether the decode can still pass CRC with the wrong content.
        """
        msg = np.asarray(message).ravel()
        if msg.size != self.k:
            raise ValueError(f"message is {msg.size} bits, expected {self.k}")
        if not self.count:
            return True
        return bool(np.all(msg[self.mask] == self.values[self.mask]))
