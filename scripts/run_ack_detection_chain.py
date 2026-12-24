"""Detect-not-decode ACK through the passband chain (instrument, `passband-sim`).

Second leg of `docs/reference/prd_ack_ir_2026-09-29.md`. The first leg (`run_ack_detection.py`,
`sim`) used an idealised chip-rate channel and a ±50 ms window. This one keeps the detector and
changes everything around it to what the station sees:

* the ACK is M binary PN sequences shaped by the shipped `modem.passband.PassbandModem`
  (2000 Bd, RRC β 0.35, 1500 Hz carrier) at 48 kHz real audio;
* the channel is `channel_sim.profiles.make_profile` (ccir_moderate Watterson, analytic passband)
  plus the campaign's 8 Hz dial offset, exactly as `run_surface_through_chain.chain_audio` does;
* the ACK lands at a uniform random offset inside a **±0.25 s window** — the bench reply jitter
  measured 2026-09-28 (0.30–0.83 s reply latency) — and AWGN is referenced to the keyed samples'
  power at SNR@4k (the surface convention);
* the receiver downconverts with the modem's own `from_audio` path at each half-chip timing phase,
  then searches every chip lag in the window, noncoherent over 64-chip segments.

Threshold per point from noise-only windows at the stated false-alarm rate. Falsifier (carried
from leg 1): fails if P(detect) ≥ 0.99 needs more than 25% of today's ACK airtime.
"""
from __future__ import annotations

import os
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import argparse, json, sys
from functools import partial
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modem.passband import PassbandModem  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from channel_sim.profiles import compose, dial_offset_hz, make_profile  # noqa: E402

FS = 48000.0
PB = PassbandModem()          # shipped geometry: 2000 Bd, 48 kHz, 1500 Hz carrier
SPS = PB.sps                  # 24 samples/chip
CFO_HZ = 8.0


def code_spectra(codes, W_chips, seg):
    """conj(FFT) of every code segment, shape (M, nseg, nfft) — computed once per point.

    Segment k of code m only ever meets r[k*seg + lag + n] for lag in the window, so each segment
    needs a correlation of length W_chips + seg, not of the whole window. This is the same
    statistic as a full-length correlation per segment at O(nseg * nfft) instead of O(nseg * L):
    the first version of this harness did the latter and cost N^2 (hours at 32768 chips).
    """
    M, N = codes.shape
    nseg = N // seg
    nfft = 1 << int(np.ceil(np.log2(W_chips + seg)))
    segs = codes[:, :nseg * seg].reshape(M, nseg, seg)
    return np.conj(np.fft.fft(segs, nfft, axis=2)), nfft


def detect(audio, codes, W_chips, seg, spectra):
    """Best (stat, code) over both half-chip phases and every chip lag in the window."""
    M, N = codes.shape
    nseg = N // seg
    Cc, nfft = spectra
    best = (-1.0, -1)
    n_sym = audio.size // SPS - PB.span * 2 - 2
    for phase in (0, SPS // 2):
        r = PB.from_audio(audio[phase:], n_sym)          # complex chip-rate samples
        need = (nseg - 1) * seg + nfft
        if r.size < need:
            r = np.concatenate([r, np.zeros(need - r.size, complex)])
        win = np.lib.stride_tricks.sliding_window_view(r, nfft)[::seg][:nseg]   # (nseg, nfft)
        R = np.fft.fft(win, axis=1)
        corr = np.fft.ifft(R[None] * Cc, axis=2)[:, :, :W_chips]             # (M, nseg, W)
        stat = (np.abs(corr) ** 2).sum(axis=1)                               # (M, W)
        j = np.unravel_index(np.argmax(stat), stat.shape)
        if stat[j] > best[0]:
            best = (float(stat[j]), int(j[0]))
    return best


def make_window(codes, m, snr, win_s, rng, noise_only, seed):
    N = codes.shape[1]
    tx = PB.to_audio(codes[m].astype(complex))
    p_tx = tx_power(tx)
    win_n = int(round((N / PB.symbol_rate + 2 * win_s + 0.2) * FS))
    window = np.zeros(win_n)
    if not noise_only:
        fading = compose(make_profile("ccir_moderate", FS, snr4k_db=None, seed=seed, single_shot=True),
                         partial(dial_offset_hz, fs=FS, offset_hz=CFO_HZ))
        faded = fading(tx)
        faded = np.real(faded) if np.iscomplexobj(faded) else faded
        off = int(rng.integers(0, int(2 * win_s * FS)))
        window[off:off + faded.size] = faded[: win_n - off]
    noisy, _ = add_snr4k_noise(window, p_tx, float(snr), FS, rng=rng)
    return noisy


def point(N, snr, win_s, seg, M, trials, pfa):
    rng = np.random.default_rng(1)
    codes = rng.choice([-1.0, 1.0], size=(M, N))
    W_chips = int(2 * win_s * PB.symbol_rate) + 4 * PB.span + 8
    spectra = code_spectra(codes, W_chips, seg)
    null = [detect(make_window(codes, 0, snr, win_s, rng, True, 0), codes, W_chips, seg, spectra)[0]
            for _ in range(trials)]
    thr = float(np.quantile(null, 1 - pfa))
    ok = 0
    for t in range(trials):
        m = t % M
        s, j = detect(make_window(codes, m, snr, win_s, rng, False, 1000 + t), codes, W_chips,
                      seg, spectra)
        ok += (j == m and s > thr)
    return ok / trials


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snr", type=float, nargs="+", default=[0.0])
    ap.add_argument("--chips", type=int, nargs="+", default=[256, 512])
    ap.add_argument("--window-s", type=float, default=0.25, help="half-width of the timing window")
    ap.add_argument("--seg", type=int, default=64)
    ap.add_argument("--M", type=int, default=8)
    ap.add_argument("--trials", type=int, default=400)
    ap.add_argument("--pfa", type=float, default=0.01)
    ap.add_argument("--out", default="results/ack_detection_chain.json")
    a = ap.parse_args()
    rows = []
    for snr in a.snr:
        for N in a.chips:
            p = point(N, snr, a.window_s, a.seg, a.M, a.trials, a.pfa)
            rows.append({"snr4k": snr, "chips": N, "seconds": N / PB.symbol_rate, "p_detect": p})
            print(f"SNR {snr:+5.1f} dB@4k  {N:6d} chips = {N/PB.symbol_rate:6.3f} s  "
                  f"P(detect) {p:.3f}  (window ±{a.window_s} s, P(fa) {a.pfa})", flush=True)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump({"args": vars(a), "rows": rows}, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
