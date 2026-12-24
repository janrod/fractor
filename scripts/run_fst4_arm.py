#!/usr/bin/env python3
"""G1's robust bar, the strict version: an FST4-shaped arm with FST4's EMBEDDED sync (owner gate
2026-10-12, "go do the stricter arm"; `docs/bench_results/g1_robust_bar_2026-10-12.md`).

P9's FST4-shaped arms carried this project's own L192/L384 acquisition preamble; FST4 has none. Its
160 channel symbols are 120 data symbols and 40 sync symbols in five 8-symbol arrays (symbols 0-7,
38-45, 76-83, 114-121, 152-159; words 0132 1023 / 2310 3201 alternating), 4-GFSK at 1/T tone spacing,
Gray-mapped (WSJT-X `fst4` source; Franke/Somerville/Taylor, QEX Jul/Aug 2020). This builds that
frame around the (240,100) QC-LDPC P9 used at FST4's block and rate, at the four symbol times of
FST4-15/30/60/120 (0.060 / 0.140 / 0.324 / 0.683 s), and a receiver of our own: a time x frequency
search on the sync arrays (STFT, hop T/4, bins at baud/4), single-symbol non-coherent tone energies
-> bit LLRs (log-sum-exp over the Gray-mapped tones, energies normalised by the noise level) ->
sum-product BP. Real FST4 adds multi-symbol detection and OSD, so this arm should land BELOW FST4;
the calibration gate below bounds how far.

Scored as G1 scores the robust rungs: FER <= 0.10 sustained crossing on `ccir_moderate` (the crawl
harness's channel and 8 Hz dial, `run_per_rung_preamble._channel`), 1.0 s lead / 0.5 s tail noise,
own acquisition, 77 information bits (FST4's) per key-down, in the arm's own -26 dB bandwidth
(`modem.spectrum.occupied_bandwidth`, nperseg 8192, 20 frames, P9's convention).

Written before any run (2026-10-12):
* gate 1 -- on AWGN at 50% decode, the FST4-60 arm must land within 2.0 dB of FST4-60's published
  -30.14 dB@4k (`prior_art_phy.md` §1.1); otherwise it is not FST4-grade and is not the bar;
* the one free parameter, the LLR scale, is chosen on AWGN only (`--leg awgn`) and frozen;
* the bar is the best arm's % of Shannon on `moderate`; the PRD predicted 13-17%.

    python scripts/run_fst4_arm.py --leg awgn --seeds 64        # gate 1 (and the LLR scale)
    python scripts/run_fst4_arm.py --leg moderate --seeds 64    # the bar
"""
from __future__ import annotations

import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import json
import math
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from scipy.special import erf, logsumexp

_REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

FS = 4000.0
CARRIER_HZ = 1500.0
LEAD_S, TAIL_S = 1.0, 0.5
INFO_BITS = 77                                       # FST4's message (the code's k = 100)
NN, NS, ND = 160, 40, 120
SYNC_STARTS = (0, 38, 76, 114, 152)
SYNC1 = (0, 1, 3, 2, 1, 0, 2, 3)
SYNC2 = (2, 3, 1, 0, 3, 2, 0, 1)
GRAY = (0, 1, 3, 2)                                  # 2 bits (b0 b1) -> tone
BT = 1.0
#: FST4-15/30/60/120 symbol times (nsps 720/1680/3888/8200 at 12 kHz).
ARMS = {"fst4-15": 0.060, "fst4-30": 0.140, "fst4-60": 0.324, "fst4-120": 0.68333}
PUBLISHED_AWGN_DB4K = {"fst4-15": -22.74, "fst4-30": -26.24, "fst4-60": -30.14, "fst4-120": -33.34}
OUT = _REPO / "results" / "fst4_arm_2026-10-12"


def _sync_positions():
    pos, tones = [], []
    for j, s in enumerate(SYNC_STARTS):
        word = SYNC1 if j % 2 == 0 else SYNC2
        pos += list(range(s, s + 8)); tones += list(word)
    return np.array(pos), np.array(tones)


SYNC_POS, SYNC_TONES = _sync_positions()
DATA_POS = np.array(sorted(set(range(NN)) - set(SYNC_POS.tolist())))


_CODE = None


def code():
    global _CODE
    if _CODE is None:
        from fec.qc_ldpc import make_qc_ldpc
        _CODE = make_qc_ldpc(rate="5/12", z=10, n_blocks=24)
        assert _CODE.n == 240, _CODE.n
    return _CODE


def tones_for(bits_cw: np.ndarray) -> np.ndarray:
    """240 code bits -> 160 channel tones (sync + Gray-mapped data)."""
    v = 2 * bits_cw[0::2] + bits_cw[1::2]
    t = np.zeros(NN, dtype=int)
    t[SYNC_POS] = SYNC_TONES
    t[DATA_POS] = np.asarray(GRAY)[v]
    return t


def modulate(tones: np.ndarray, T: float) -> np.ndarray:
    """4-GFSK at 1/T spacing (BT 1), continuous phase, raised-cosine ramps T/8, unit power."""
    sps = int(round(T * FS))
    baud = 1.0 / T
    f = np.repeat(tones.astype(float) * baud, sps)
    sig_t = math.sqrt(math.log(2.0)) / (2.0 * math.pi * BT * baud)
    k = np.arange(-4 * sps, 4 * sps + 1) / FS
    g = np.exp(-k ** 2 / (2 * sig_t ** 2)); g /= g.sum()
    f = np.convolve(np.pad(f, (4 * sps, 4 * sps), mode="edge"), g, mode="same")[4 * sps:-4 * sps]
    ph = 2 * np.pi * np.cumsum(CARRIER_HZ + f) / FS
    x = np.sqrt(2.0) * np.cos(ph)
    r = max(1, sps // 8)
    w = 0.5 - 0.5 * np.cos(np.pi * np.arange(r) / r)
    x[:r] *= w; x[-r:] *= w[::-1]
    return x


def keydown_s(T: float) -> float:
    return NN * int(round(T * FS)) / FS


def receive(y: np.ndarray, T: float, scale: float):
    """Search the sync arrays over time and frequency, then demodulate + decode. -> msg bits | None."""
    from fec.bp_decoder import BPDecoder
    sps = int(round(T * FS)); hop = max(1, sps // 4); nfft = 4 * sps
    n = np.arange(y.size) / FS
    z = y * np.exp(-2j * np.pi * (CARRIER_HZ - 12.0) * n)          # tone 0 nominally at +12 Hz
    frames = (z.size - sps) // hop + 1
    idx = np.arange(sps)[None, :] + hop * np.arange(frames)[:, None]
    P = np.abs(np.fft.fft(z[idx], n=nfft, axis=1)) ** 2               # (frames, nfft) bins of baud/4
    bin_hz = FS / nfft
    # Candidate tone-0 bins: +12 Hz nominal +-20 Hz (the dial offset and any drift), wrapped.
    fbins = np.arange(int(round(-8.0 / bin_hz)), int(round(32.0 / bin_hz)) + 1) % nfft
    step = 4                                                           # tone spacing in bins
    t_max = frames - 4 * (NN - 1) - 1
    if t_max < 1:
        return None
    best = (-np.inf, 0, 0)
    tone_off = SYNC_TONES * step
    for t0 in range(0, t_max):
        rows = t0 + 4 * SYNC_POS
        S = P[rows]                                                    # (40, nfft)
        num = S[np.arange(NS)[:, None], (fbins[None, :] + tone_off[:, None]) % nfft].sum(axis=0)
        den = sum(S[:, (fbins + m * step) % nfft] for m in range(4)).sum(axis=0) + 1e-30
        met = num / den
        j = int(np.argmax(met))
        if met[j] > best[0]:
            best = (float(met[j]), t0, int(fbins[j]))
    _m, t0, fb = best
    # Fine sync (FST4's receiver refines too): the coarse grid is T/4 in time and baud/4 in
    # frequency, and a quarter-tone offset alone leaks ~1 dB out of the matched tone. Search
    # +-1 coarse step on a 1/32 grid, scoring the 40 sync symbols by direct correlation.
    baud = 1.0 / T
    f0 = (fb if fb < nfft // 2 else fb - nfft) * bin_hz                 # tone-0 offset in z
    tt = np.arange(sps) / FS

    def sym_energy(start: int, f: float, pos) -> np.ndarray:
        seg = z[start + sps * np.asarray(pos)[:, None] + np.arange(sps)[None, :]]
        ref = np.exp(-2j * np.pi * (f + np.arange(4)[:, None] * baud) * tt[None, :])   # (4, sps)
        return np.abs(seg @ ref.T) ** 2                                  # (len(pos), 4)

    best_f = (-np.inf, t0 * hop, f0)
    for dt in range(-hop, hop + 1, max(1, sps // 32)):
        st = t0 * hop + dt
        if st < 0 or st + NN * sps > z.size:
            continue
        for df in np.arange(-bin_hz, bin_hz + 1e-9, baud / 32):
            e = sym_energy(st, f0 + df, SYNC_POS)
            met = e[np.arange(NS), SYNC_TONES].sum() / (e.sum() + 1e-30)
            if met > best_f[0]:
                best_f = (met, st, f0 + df)
    _m, st, f = best_f
    E = sym_energy(st, f, DATA_POS)                                      # (120, 4)
    N0 = float(np.median(E)) / math.log(2.0) + 1e-30
    M = scale * E / N0
    llr = np.zeros(240)
    for b in (0, 1):
        ones = [t for t in range(4) if (GRAY.index(t) >> (1 - b)) & 1]
        zeros = [t for t in range(4) if t not in ones]
        llr[b::2] = logsumexp(M[:, zeros], axis=1) - logsumexp(M[:, ones], axis=1)
    c = code()
    out = BPDecoder(c.H, max_iter=100, method="sumproduct").decode(np.clip(llr, -50, 50))
    if not out.success:
        return None
    return np.asarray(c.message_bits(out.bits)).astype(int)


def trial(job):
    arm, chan, snr, seed, scale = job
    from channel_sim.awgn import add_snr4k_noise, tx_power
    T = ARMS[arm]
    c = code()
    msg = np.random.default_rng(7000 + seed).integers(0, 2, c.k)
    x = modulate(tones_for(c.encode(msg)), T)
    p = tx_power(x)
    win = np.concatenate([np.zeros(int(LEAD_S * FS)), x, np.zeros(int(TAIL_S * FS))])
    if chan == "awgn":
        y, _ = add_snr4k_noise(win, p, float(snr), FS, rng=np.random.default_rng(100 + seed))
    else:
        from run_per_rung_preamble import _channel
        y = _channel(float(snr), 100 + seed, FS)(win)
    got = receive(np.asarray(y, float), T, scale)
    return arm, chan, float(snr), int(seed), float(scale), int(got is not None and np.array_equal(got, msg))


def bw26(arm: str) -> float:
    from modem.spectrum import occupied_bandwidth
    c = code(); rng = np.random.default_rng(1)
    x = np.concatenate([modulate(tones_for(c.encode(rng.integers(0, 2, c.k))), ARMS[arm]) for _ in range(20)])
    return float(occupied_bandwidth(x, FS, nperseg=8192)["bw26_hz"])


def capacity_bps(snr4k_db: float, bw_hz: float) -> float:
    s = 10.0 ** (snr4k_db / 10.0) * (4000.0 / bw_hz)
    return bw_hz * math.log2(1.0 + s)


def crossing(pts, level):
    pts = sorted(pts)
    for i in range(len(pts)):
        if all(f <= level for _, f in pts[i:]):
            if i == 0:
                return pts[0][0]
            (s0, f0), (s1, f1) = pts[i - 1], pts[i]
            l0, l1, lt = (math.log10(max(v, 1e-4)) for v in (f0, f1, level))
            return s0 + (lt - l0) * (s1 - s0) / (l1 - l0) if l1 != l0 else s1
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--leg", choices=("smoke", "awgn", "moderate"), required=True)
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--seeds", type=int, default=64)
    ap.add_argument("--scales", default="0.5,1,2", help="awgn leg: LLR scales to compare")
    ap.add_argument("--scale", type=float, default=None, help="moderate leg: the frozen LLR scale")
    ap.add_argument("--jobs", type=int, default=11)
    a = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    arms = a.arms.split(",")
    if a.leg == "smoke":
        for arm in arms:
            r = [trial((arm, "awgn", 0.0, s, 1.0))[-1] for s in range(4)]
            print(arm, "AWGN 0 dB@4k known-good:", sum(r), "/ 4", "key-down", round(keydown_s(ARMS[arm]), 2), "s")
        return 0
    if a.leg == "awgn":
        jobs = []
        for arm in arms:
            p = PUBLISHED_AWGN_DB4K[arm]
            for sc in map(float, a.scales.split(",")):
                for d in (1.0, 2.0, 3.0, 4.0, 5.0, 6.0):
                    jobs += [(arm, "awgn", p + d, s, sc) for s in range(a.seeds)]
    else:
        assert a.scale is not None, "--scale (frozen on the awgn leg) is required"
        jobs = [(arm, "moderate", snr, s, a.scale) for arm in arms
                for snr in np.arange(PUBLISHED_AWGN_DB4K[arm] + 4.0, PUBLISHED_AWGN_DB4K[arm] + 16.01, 1.0)
                for s in range(a.seeds)]
    with Pool(a.jobs, maxtasksperchild=8) as pool:
        rows = pool.map(trial, jobs, chunksize=4)
    path = OUT / f"{a.leg}.json"
    path.write_text(json.dumps(rows))
    agg = {}
    for arm, chan, snr, seed, sc, ok in rows:
        agg.setdefault((arm, sc), {}).setdefault(snr, []).append(ok)
    for (arm, sc), d in sorted(agg.items()):
        pts = [(s, 1 - np.mean(v)) for s, v in d.items()]
        if a.leg == "awgn":
            x50 = crossing(pts, 0.5)
            gap = None if x50 is None else x50 - PUBLISHED_AWGN_DB4K[arm]
            print(f"{arm:<9} scale {sc:<4} 50% decode at {x50 if x50 is None else round(x50, 2)} dB@4k "
                  f"(published {PUBLISHED_AWGN_DB4K[arm]}; gap {None if gap is None else round(gap, 2)} dB)  "
                  + " ".join(f"{s:+.1f}:{f:.2f}" for s, f in sorted(pts)))
        else:
            x10 = crossing(pts, 0.10)
            bw = bw26(arm); kd = keydown_s(ARMS[arm])
            pc = None if x10 is None else 100 * (INFO_BITS / kd) / capacity_bps(x10, bw)
            print(f"{arm:<9} FER<=0.10 from {None if x10 is None else round(x10, 2)} dB@4k  key-down {kd:.1f} s  "
                  f"bw26 {bw:.1f} Hz  % C (key-down) {None if pc is None else round(pc, 2)}  "
                  + " ".join(f"{s:+.1f}:{f:.2f}" for s, f in sorted(pts)))
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
