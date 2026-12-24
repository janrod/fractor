#!/usr/bin/env python3
"""The bench's two-way tone check, analysed: a keyed tone's SNR in dB@4k from a receiving station's capture.

The bench driver keys each rig for ~2.5 s at a ~1.5 kHz audio tone while the other station records ~25 s; this reads
the recording. It replaces the per-bench-folder ``tone_snr4k.py`` (2026-11-24), whose two limits the 2026-12-11 and
2026-12-13 benches recorded: its time finder needed four contiguous 0.25 s blocks over 4x their bin's median and
returned nan on a 2 s tone 20-34x over its bin, and its peak search took the strongest 1400-1600 Hz bin, which on the
IC-7300 is the receiver's own 1472 Hz spur (about -15 dB@4k), so a weaker tone read as the spur.

Method (0.5 s Hann blocks, 2 Hz bins, 1400-1600 Hz, where the bench keys):
1. **Find the tone by its rise, not its power.** Each bin's power over its own median across the capture; a steady
   spur stays near 1. The tone is the bin and time with the largest rise, smoothed over three blocks.
2. **The key-down** is the contiguous run of blocks around that peak whose rise exceeds max(3, 0.25 x peak). A peak
   rise under ``MIN_RISE`` (10), or a key-down shorter than ``MIN_BLOCKS`` (3), means no tone: nan.
3. **The SNR** over the key-down's inner blocks: the tone's power (bins within +-6 Hz of its bin) minus the same bins'
   power outside the key-down (removes a spur or noise under the tone), over the in-band noise density (300-3000 Hz,
   +-60 Hz of the tone and spurs > 5x the median excluded), times the bin width over 4000 Hz.

    python scripts/bench/tone_snr4k.py CAPTURE.npy [CAPTURE.npy ...]
    python scripts/bench/tone_snr4k.py --selftest
"""
from __future__ import annotations

import sys

import numpy as np

FS = 48000
BAND = (1400.0, 1600.0)
MIN_RISE = 10.0
MIN_BLOCKS = 3


def _blocks(x: np.ndarray, fs: int) -> tuple[np.ndarray, np.ndarray]:
    n = fs // 2
    w = np.hanning(n)
    S = np.array([np.abs(np.fft.rfft(x[i:i + n] * w)) ** 2 for i in range(0, len(x) - n + 1, n)])
    return S, np.fft.rfftfreq(n, 1 / fs)


def snr4k(x: np.ndarray, fs: int = FS) -> tuple[float, float, tuple[float, float]]:
    """(tone Hz, SNR dB@4k, (key-down start s, end s)) of the strongest keyed tone in ``x``; nans if none."""
    x = np.asarray(x, float)
    x = x[:, 0] if x.ndim > 1 else x
    S, f = _blocks(x, fs)
    nan = (float("nan"), float("nan"), (float("nan"), float("nan")))
    if len(S) < 6:
        return nan
    band = np.where((f >= BAND[0]) & (f <= BAND[1]))[0]
    R = S[:, band] / np.maximum(np.median(S[:, band], axis=0), 1e-30)
    Rm = np.apply_along_axis(lambda c: np.convolve(c, np.ones(3) / 3, mode="same"), 0, R)
    t, j = np.unravel_index(np.argmax(Rm), Rm.shape)
    if Rm[t, j] < MIN_RISE:
        return nan
    kb = band[j]
    col = S[:, kb - 1:kb + 2].sum(axis=1) / np.median(S[:, kb - 1:kb + 2].sum(axis=1))
    thr = max(3.0, 0.25 * col[t])
    lo = hi = t
    while lo > 0 and col[lo - 1] > thr:
        lo -= 1
    while hi < len(col) - 1 and col[hi + 1] > thr:
        hi += 1
    keyed = np.arange(lo, hi + 1)
    if len(keyed) < MIN_BLOCKS:                            # chance rises are one or two blocks long
        return nan
    inner = keyed[1:-1] if len(keyed) >= 3 else keyed      # the edges hold a partial key-down
    off = np.setdiff1d(np.arange(len(S)), np.arange(max(0, lo - 1), min(len(S), hi + 2)))
    if len(inner) == 0 or len(off) < 3:
        return nan
    P_on = S[inner].mean(axis=0)
    P_off = np.median(S[off], axis=0)
    df = f[1] - f[0]
    tb = np.abs(f - f[kb]) <= 6.0
    tone = float(np.sum(P_on[tb] - P_off[tb]))
    nb = (f >= 300) & (f <= 3000) & (np.abs(f - f[kb]) > 60)
    v = P_on[nb]
    n0 = float(np.mean(v[v < 5 * np.median(v)]))
    if tone <= 0 or n0 <= 0:
        return nan
    return float(f[kb]), float(10 * np.log10(tone / n0 * df / 4000)), (lo * 0.5, (hi + 1) * 0.5)


def synth(snr_db: float, tone_hz: float = 1490.0, t0: float = 5.0, dur: float = 2.0, spur_db: float | None = -15.0,
          seconds: float = 25.0, seed: int = 1, fs: int = FS) -> np.ndarray:
    """White noise with a keyed tone at ``snr_db`` dB@4k and an optional steady spur at 1472 Hz (the IC-7300's)."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * fs)) / fs
    n0 = 1.0 / (fs / 2)                                   # unit-variance real noise: density 1/(fs/2) per Hz
    x = rng.normal(0.0, 1.0, t.size)
    if spur_db is not None:
        x += np.sqrt(2 * 10 ** (spur_db / 10) * n0 * 4000) * np.sin(2 * np.pi * 1472 * t)
    a = np.sqrt(2 * 10 ** (snr_db / 10) * n0 * 4000)
    k = slice(int(t0 * fs), int((t0 + dur) * fs))
    x[k] += a * np.sin(2 * np.pi * tone_hz * t[k])
    return x


def main(argv: list[str]) -> int:
    if argv[:1] == ["--selftest"]:
        for want in (-20.0, -18.0, -15.0, -12.0, -6.0, 0.0, 10.0):
            got = snr4k(synth(want))
            print(f"selftest want {want:+.1f} got {got[1]:+.1f} dB@4k at {got[0]:.0f} Hz, keyed {got[2][0]:.1f}-{got[2][1]:.1f} s")
        print("noise only:", snr4k(synth(-99.0, spur_db=-15.0)))
        return 0
    for fn in argv:
        hz, s, (a, b) = snr4k(np.load(fn))
        print(f"{fn}: tone at {hz:.0f} Hz, {s:+.1f} dB@4k, keyed {a:.1f}-{b:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
