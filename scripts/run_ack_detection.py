"""Detect-not-decode ACK: how short can a known-sequence acknowledgement be? (instrument, `sim`)

Hypothesis (docs/reference/prd_ack_ir_2026-09-29.md): in the common case an ACK carries ~2 bits
({all received, resend, rate change, break}). If it arrives in a KNOWN timing window -- the
reply time a half-duplex protocol can predict (H2) -- the receiver only has to decide WHICH of M
known sequences arrived, not acquire and decode a 96/972-bit block. Energy scales with
information, so the known-sequence ACK should be far shorter than today's 1.99 s (rung 3) and
14-46 s (robust rungs) ACK key-downs. PACTOR's control signals (0.12-0.28 s) are the baseline.

Model: M binary PN sequences of N chips at 2000 chips/s (the coherent family's symbol rate),
complex baseband; channel = two equal-power Rayleigh taps 1 ms apart (ccir_moderate's geometry)
with Jakes-like Doppler spread `fd` (0.5 Hz = moderate), plus a CFO drawn in +-cfo_hz and AWGN at
SNR@4k (Es/N0 = SNR@4k + 10log10(4000/2000)). Detector: for every candidate sequence and every
lag in a +-W window, noncoherent sum over segments of |sum r*conj(c)|^2 (segments short enough
that CFO and fading are ~constant), then argmax. Threshold set on noise-only windows for the
target false-alarm rate. P(detect) counts argmax == transmitted AND above threshold.

Falsifier (written before the run): if the chips needed for P(detect) >= 0.99 at P(fa) 1e-3 at
the family floor exceed 25% of today's ACK airtime, the idea is not worth a wire change.
"""
from __future__ import annotations

import os
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import argparse, json
import numpy as np

RATE = 2000.0


def fading(n, fd, rng):
    """Complex Rayleigh gain sequence with spectral width ~fd (sum of sinusoids)."""
    t = np.arange(n) / RATE
    k = 16
    th = rng.uniform(0, 2 * np.pi, k); ph = rng.uniform(0, 2 * np.pi, k)
    g = np.exp(1j * (2 * np.pi * fd * np.cos(th)[:, None] * t[None, :] + ph[:, None])).sum(0)
    return g / np.sqrt(k)


def trial(codes, m, snr4k, fd, cfo_hz, W, seg, rng, noise_only=False):
    M, N = codes.shape
    L = N + 2 * W + 2
    r = np.zeros(L, complex)
    if not noise_only:
        off = rng.integers(0, 2 * W + 1)
        s = codes[m].astype(complex)
        g1, g2 = fading(N, fd, rng), fading(N, fd, rng)
        x = np.zeros(L, complex)
        x[off:off + N] += s * g1 / np.sqrt(2)
        x[off + 2:off + 2 + N] += s * g2 / np.sqrt(2)      # 1 ms = 2 chips
        cfo = rng.uniform(-cfo_hz, cfo_hz)
        x *= np.exp(2j * np.pi * cfo * np.arange(L) / RATE)
        r += x
    esn0 = 10 ** ((snr4k + 10 * np.log10(4000 / RATE)) / 10)
    r += (rng.standard_normal(L) + 1j * rng.standard_normal(L)) * np.sqrt(0.5 / esn0)
    nseg = N // seg
    best = (-1.0, -1)
    for lag in range(0, 2 * W + 3):
        w = r[lag:lag + nseg * seg].reshape(nseg, seg)
        cc = codes[:, :nseg * seg].reshape(M, nseg, seg)
        stat = (np.abs((w[None] * cc).sum(-1)) ** 2).sum(-1)   # (M,)
        j = int(np.argmax(stat))
        if stat[j] > best[0]:
            best = (float(stat[j]), j)
    return best


def run(N, snr4k, fd, cfo_hz, W, seg, M, trials, seed):
    rng = np.random.default_rng(seed)
    codes = rng.choice([-1.0, 1.0], size=(M, N))
    null = sorted(trial(codes, 0, snr4k, fd, cfo_hz, W, seg, rng, noise_only=True)[0]
                  for _ in range(trials))
    thr = null[int(0.999 * (len(null) - 1))] if len(null) >= 1000 else null[-1]
    ok = 0
    for t in range(trials):
        m = t % M
        s, j = trial(codes, m, snr4k, fd, cfo_hz, W, seg, rng)
        ok += (j == m and s > thr)
    return ok / trials


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snr", type=float, nargs="+", default=[0.0, -20.0])
    ap.add_argument("--chips", type=int, nargs="+", default=[128, 256, 512, 1024, 2048, 4096])
    ap.add_argument("--fd", type=float, default=0.5)
    ap.add_argument("--cfo", type=float, default=5.0)
    ap.add_argument("--window-ms", type=float, default=100.0)
    ap.add_argument("--seg", type=int, default=64)
    ap.add_argument("--M", type=int, default=8)
    ap.add_argument("--trials", type=int, default=1000)
    ap.add_argument("--out", default="results/ack_detection.json")
    a = ap.parse_args()
    W = int(a.window_ms / 1000 * RATE)
    rows = []
    for snr in a.snr:
        for N in a.chips:
            p = run(N, snr, a.fd, a.cfo, W, a.seg, a.M, a.trials, 1)
            rows.append({"snr4k": snr, "chips": N, "seconds": N / RATE, "p_detect": p})
            print(f"SNR {snr:+5.1f} dB@4k  {N:6d} chips = {N/RATE:6.3f} s   P(detect) {p:.3f}", flush=True)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump({"args": vars(a), "rows": rows}, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
