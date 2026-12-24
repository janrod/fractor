"""Complex constellations for the coherent turbo mode — the throughput ladder.

The turbo equalizer (modem/turbo_eq.py) was written for BPSK: one real ±1 symbol per
coded bit. Its MMSE soft-IC core, however, is constellation-agnostic — conditioned on
the transmitted symbol it produces an estimate ``x̂ ≈ μ·x + CN(0, μ(1−μ))``, an
equivalent AWGN observation of the symbol regardless of the alphabet. This module
supplies the alphabet-specific pieces so the same equalizer carries QPSK, 8-PSK and
16-QAM (2/3/4 bits per symbol) for the high-SNR / good-channel end of the rate ladder,
where PACTOR-4's speed lives (docs/archive/prd_speed_at_the_floor.md is the *floor*; this is the
ceiling).

A :class:`Constellation` provides the three operations turbo equalization needs:

- ``map(bits)`` — Gray-labelled bits → unit-average-energy complex symbols (TX).
- ``soft_symbol(la)`` — a priori bit LLRs → soft symbol mean ``x̄ = E[x]`` and residual
  variance ``v = 1 − |x̄|²`` (fed to the equalizer for interference cancellation and
  filter design).
- ``demap(z, n0, la)`` — the equivalent AWGN observation ``z`` (with noise ``n0``) and a
  priori bit LLRs → per-bit LLRs, the max-log BICM-ID metric that couples the bits
  sharing a symbol (the reason higher-order modulation *needs* the turbo iteration).

LLR sign convention matches the rest of the project: ``LLR > 0 ⇒ bit 0``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["Constellation", "bpsk", "qpsk", "psk8", "qam16", "get"]


@dataclass
class Constellation:
    """A complex constellation with a fixed Gray bit-labelling (unit average energy)."""

    points: np.ndarray  # (M,) complex, mean |point|^2 == 1
    labels: np.ndarray  # (M, b) 0/1 bit labels, MSB first

    def __post_init__(self) -> None:
        self.points = np.asarray(self.points, dtype=complex)
        self.labels = np.asarray(self.labels, dtype=int)
        self.M = self.points.size
        self.b = self.labels.shape[1]
        # index a group of b bits (MSB first) -> point index
        w = 1 << np.arange(self.b - 1, -1, -1)
        keys = self.labels @ w
        self._key2pt = np.zeros(self.M, dtype=int)
        self._key2pt[keys] = np.arange(self.M)
        # per-bit subsets: points whose bit k is 0 / 1
        self._sub0 = [np.where(self.labels[:, k] == 0)[0] for k in range(self.b)]
        self._sub1 = [np.where(self.labels[:, k] == 1)[0] for k in range(self.b)]

    @property
    def bits_per_symbol(self) -> int:
        return self.b

    # ------------------------------------------------------------------ #
    def map(self, bits: np.ndarray) -> np.ndarray:
        """Bits (length multiple of ``b``) -> complex symbols."""
        bits = np.asarray(bits, dtype=int)
        if bits.size % self.b:
            raise ValueError(f"bit count {bits.size} not a multiple of {self.b}")
        g = bits.reshape(-1, self.b)
        w = 1 << np.arange(self.b - 1, -1, -1)
        return self.points[self._key2pt[g @ w]]

    # ------------------------------------------------------------------ #
    def _sym_logpriors(self, la: np.ndarray) -> np.ndarray:
        """Per-symbol log-prior of each constellation point from a priori bit LLRs.

        ``la`` is (n_sym·b,) with ``LLR > 0 ⇒ bit 0``. Returns (n_sym, M).
        log P(bit=x) = −softplus(∓LLR); we drop the common normaliser (max-log-safe).
        """
        la = np.asarray(la, dtype=float).reshape(-1, self.b)
        # log P(bit k = 0) and = 1, up to a per-bit constant (cancels in differences)
        lp0 = -np.logaddexp(0.0, -la)  # = log sigmoid(la)
        lp1 = -np.logaddexp(0.0, la)   # = log sigmoid(-la)
        # symbol log-prior = sum over bits of the matching bit log-prob, accumulated bit by bit in
        # order k = 0 .. b-1 -- the order `sum(axis=1)` of the (n, b, M) selection used, so the result
        # is bit-identical without materialising it (WS-R, algorithms first; 64-QAM: 6 x 64 per symbol)
        zero = self.labels.T == 0  # (b, M)
        out = np.where(zero[0], lp0[:, :1], lp1[:, :1])
        for k in range(1, self.b):
            out += np.where(zero[k], lp0[:, k:k + 1], lp1[:, k:k + 1])
        return out  # (n, M)

    def soft_symbol(self, la: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """A priori bit LLRs -> (soft symbol mean x̄ (n_sym,), residual var v (n_sym,)).

        ``v`` is the *conditional* second moment ``E[|x|²|La] − |x̄|²``, which is
        what the soft-IC equalizer needs. The earlier ``1 − |x̄|²`` used the
        *unconditional* moment ``E[|x|²] = 1``; that is exact only for a
        constant-modulus alphabet (BPSK/QPSK/8-PSK, where every point has
        ``|x|² = 1``) and wrong for QAM, where a symbol's own energy depends on
        which point the priors favour. Measured on 16-QAM with a priori
        ``N(0, 4²)``: max absolute error 0.80, mean ratio 2.68; on 64-QAM 1.32
        and 2.34. The old upper ``clip(..., 0, 1)`` was a second, independent
        error — the true conditional variance reaches 2.26 on 64-QAM and exceeds
        1 for 4–27% of symbols on 16/64-QAM — so there is no upper clip here.
        The lower clamp at 0 stays: it only absorbs round-off in the difference.
        """
        lpr = self._sym_logpriors(la)  # (n, M)
        p = np.exp(lpr - lpr.max(axis=1, keepdims=True))
        p /= p.sum(axis=1, keepdims=True)
        xbar = p @ self.points
        v = np.maximum(p @ (np.abs(self.points) ** 2) - np.abs(xbar) ** 2, 0.0)
        return xbar, v

    def demap(self, z: np.ndarray, n0: np.ndarray | float,
              la: np.ndarray | None = None) -> np.ndarray:
        """Equivalent-AWGN observation ``z ≈ x + CN(0, n0)`` -> per-bit LLRs.

        Max-log BICM(-ID) metric. If ``la`` (a priori bit LLRs) is given, the a priori
        of the *other* bits in each symbol is folded in (extrinsic demapping for the
        turbo loop); the returned LLR already excludes bit k's own a priori.
        """
        z = np.asarray(z, dtype=complex).reshape(-1)
        n = z.size
        n0 = np.broadcast_to(np.asarray(n0, dtype=float).reshape(-1), (n,))
        # metric_m = -|z - s_m|^2 / n0 + log-prior(s_m)   (the a priori part)
        d = -(np.abs(z[:, None] - self.points[None, :]) ** 2) / np.maximum(n0[:, None], 1e-12)
        if la is not None:
            lpr = self._sym_logpriors(la)  # (n, M)
            # exclude each bit's own a priori when it is the bit under test -> handled
            # per-bit below by subtracting that bit's contribution.
            la_r = np.asarray(la, float).reshape(n, self.b)
            m = d + lpr
        else:
            la_r = None
            m = d
        out = np.empty((n, self.b))
        for k in range(self.b):
            best0 = m[:, self._sub0[k]].max(axis=1)
            best1 = m[:, self._sub1[k]].max(axis=1)
            llr = best0 - best1  # a posteriori LLR (LLR>0 => bit 0)
            if la_r is not None:
                llr = llr - la_r[:, k]  # subtract bit k's own prior -> extrinsic
            out[:, k] = llr
        return out.reshape(-1)


# --------------------------------------------------------------------------- #
def _gray(n: int) -> np.ndarray:
    """Gray code sequence for 0..n-1 (n a power of two)."""
    i = np.arange(n)
    return i ^ (i >> 1)


def _bits_msb(vals: np.ndarray, b: int) -> np.ndarray:
    """(k,) integers -> (k, b) bit rows, MSB first."""
    return ((vals[:, None] >> np.arange(b - 1, -1, -1)) & 1).astype(int)


def bpsk() -> Constellation:
    return Constellation(np.array([1.0, -1.0]), np.array([[0], [1]]))


def qpsk() -> Constellation:
    # Gray: bit0 -> I sign, bit1 -> Q sign; unit energy.
    pts, labs = [], []
    for b0 in (0, 1):
        for b1 in (0, 1):
            pts.append(((1 - 2 * b0) + 1j * (1 - 2 * b1)) / np.sqrt(2))
            labs.append([b0, b1])
    return Constellation(np.array(pts), np.array(labs))


def psk8() -> Constellation:
    # 8-PSK, Gray-labelled around the circle.
    k = np.arange(8)
    pts = np.exp(1j * 2 * np.pi * k / 8)
    labels = _bits_msb(_gray(8), 3)  # point k gets Gray label -> adjacent differ 1 bit
    return Constellation(pts, labels)


def qam16() -> Constellation:
    # 16-QAM, Gray on I and Q; unit average energy (normalise the ±1,±3 grid by √10).
    gray2level = {0: -3, 1: -1, 3: 1, 2: 3}  # 2-bit Gray -> amplitude
    pts, labs = [], []
    for i2 in range(4):
        for q2 in range(4):
            I = gray2level[i2]
            Q = gray2level[q2]
            pts.append((I + 1j * Q) / np.sqrt(10.0))
            labs.append([(i2 >> 1) & 1, i2 & 1, (q2 >> 1) & 1, q2 & 1])
    return Constellation(np.array(pts), np.array(labs))


def qam64() -> Constellation:
    # 64-QAM, Gray on I and Q (3 bits/axis); unit average energy (±1,±3,±5,±7 grid,
    # E[|x|^2] = 2·mean{1,9,25,49} = 42, so normalise by √42). This is the speed
    # ceiling's top constellation — 6 bits/symbol, needs high SNR and good CSI, which
    # is exactly the good/slow regime it is gated to.
    # 3-bit Gray -> amplitude: adjacent amplitudes differ in one label bit.
    gray3level = {0: -7, 1: -5, 3: -3, 2: -1, 6: 1, 7: 3, 5: 5, 4: 7}
    pts, labs = [], []
    for i3 in range(8):
        for q3 in range(8):
            I = gray3level[i3]
            Q = gray3level[q3]
            pts.append((I + 1j * Q) / np.sqrt(42.0))
            labs.append([(i3 >> 2) & 1, (i3 >> 1) & 1, i3 & 1,
                         (q3 >> 2) & 1, (q3 >> 1) & 1, q3 & 1])
    return Constellation(np.array(pts), np.array(labs))


_FACTORY = {"bpsk": bpsk, "qpsk": qpsk, "8psk": psk8, "psk8": psk8,
            "16qam": qam16, "qam16": qam16, "64qam": qam64, "qam64": qam64}


def get(name: str) -> Constellation:
    """Constellation by name: 'bpsk', 'qpsk', '8psk', '16qam', '64qam'."""
    key = name.lower()
    if key not in _FACTORY:
        raise ValueError(f"unknown constellation {name!r}; have {sorted(_FACTORY)}")
    return _FACTORY[key]()
