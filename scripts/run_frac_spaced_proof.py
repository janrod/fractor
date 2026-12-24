"""Proof: a T/2 equalizer is insensitive to fractional delay; a symbol-spaced one is not.

Fractor's baud sweep found a symbol-grid resonance — a 2-path channel whose second path lands
at a half-symbol delay collapsed the symbol-spaced equalizer (FER 0.50) while the same channel
at an integer-symbol delay ran fine (FER ~0.03). This isolates and confirms the mechanism, and
that the fractionally-spaced equalizer (modem.turbo_eq_fs) removes it.

Method: RRC-shaped BPSK (β=0.35) at 2 samples/symbol, through a 2-path channel [1, a·z^{-d}]
with d swept in symbols, received at 2 samples/symbol with common noise. The *same* received
waveform is decoded two ways — symbol-spaced (even phase only) vs T/2 (both phases) — with each
channel estimated from a training preamble by least squares. We report post-equalizer BER vs d.
Both are single-pass (no turbo iteration) so the equalizer, not the code, is on trial.

SNR axis — INSTANTANEOUS **received** Es/N0, not a link curve (P1, review 2026-09-05 R3)
----------------------------------------------------------------------------------------
`received()` scales the noise from the power of the signal *after* the 2-path sum, so the
axis is the **received** Es/N0 and it already contains the deterministic array gain of the
echo: at the default a = 0.8, `1 + a^2` is **+2.15 dB** the transmitter never sent. That is
the right convention for this script — the question is a paired one (the same waveform
decoded two ways, so the arms share frames and noise, and the array gain is common to both)
— but the number on the axis must not be compared to a ladder floor or to any
transmit-referenced SNR@4k curve elsewhere in the repo (`channel_sim.awgn.tx_power`).
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np

from modem.reference_bpsk import root_raised_cosine
from modem.channel_est import estimate_channel_ls
from modem.turbo_eq import MMSETurboEqualizer
from modem.turbo_eq_fs import MMSEFractionalTurboEqualizer

SPS = 2
SPAN = 8
BETA = 0.35
RRC = root_raised_cosine(SPS, SPAN, BETA)
FILT_DELAY = SPAN * SPS       # RRC group delay in samples


def received(x, delay_symbols, a, esn0_db, rng):
    """RRC-shape x at 2 sps, pass a 2-path channel, sample at 2 sps with noise."""
    up = np.zeros(x.size * SPS, dtype=complex)
    up[::SPS] = x
    tx = np.convolve(up, RRC)
    idx = np.arange(tx.size)
    d = delay_symbols * SPS
    delayed = (np.interp(idx - d, idx, tx.real) + 1j * np.interp(idx - d, idx, tx.imag))
    faded = tx + a * delayed
    # INSTANTANEOUS convention, deliberate (P1 D-3): the reference is the RECEIVED power,
    # so the axis carries the echo's array gain (+2.15 dB at a=0.8). Paired arms share it.
    espsym = np.mean(np.abs(faded) ** 2) * SPS          # energy per symbol (2 samples)
    n0 = espsym / (10 ** (esn0_db / 10))
    noise = np.sqrt(n0 / 2) * (rng.standard_normal(faded.size) + 1j * rng.standard_normal(faded.size))
    return faded + noise


def sample_branches(r, n_sym):
    """Two symbol-spaced phases from the 2-sps stream, aligned to the RRC group delay.

    The second phase is taken a half-symbol *before* the centre (``base-1``), not after, so
    both phases are causal in the current symbol x[n]: a sample after the centre depends on
    the future symbol x[n+1], which a causal L-tap channel estimate cannot represent.
    """
    base = FILT_DELAY + SPS * np.arange(n_sym)
    return r[base], r[base - 1]        # (centre phase, half-symbol-early phase)


def ber_symbol_spaced(x, r0, train, L, noise_var):
    h = estimate_channel_ls(r0[:train], x[:train], L, ridge=1e-3)
    le = MMSETurboEqualizer(h, noise_var, half_window=10).equalize(r0)
    return np.mean((le[train:] < 0).astype(int) != (x[train:] < 0).astype(int))


def ber_fractional(x, r0, r1, train, L, noise_var):
    c0 = estimate_channel_ls(r0[:train], x[:train], L, ridge=1e-3)
    c1 = estimate_channel_ls(r1[:train], x[:train], L, ridge=1e-3)
    eq = MMSEFractionalTurboEqualizer([c0, c1], noise_var, half_window=10)
    le = eq.equalize([r0, r1])
    return np.mean((le[train:] < 0).astype(int) != (x[train:] < 0).astype(int))


def main():
    n_sym, train, a, esn0 = 4000, 400, 0.8, 12.0
    L = 6
    rng = np.random.default_rng(20260827)
    x = (1 - 2 * rng.integers(0, 2, n_sym)).astype(complex)
    print("SNR axis: instantaneous received Es/N0 (per-frame power normalisation, "
          "includes the echo's +2.15 dB array gain at a=0.8) — not a link curve")
    print(f"2-path channel [1, {a}·z^-d], RRC β={BETA}, Es/N0={esn0} dB, {n_sym} sym, L={L}")
    print("Post-equalizer BER vs second-path delay (in symbols):\n")
    print(f"  {'delay':>6} {'sym-spaced':>12} {'T/2 (frac)':>12}")
    for d in [1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5]:
        r = received(x, d, a, esn0, np.random.default_rng(int(d * 1000) + 7))
        nvar = 1.0  # relative; the design uses it only for regularization scale
        r0, r1 = sample_branches(r, n_sym)
        nvar = float(np.mean(np.abs(r0) ** 2)) * 0.1
        bss = ber_symbol_spaced(x, r0, train, L, nvar)
        bfs = ber_fractional(x, r0, r1, train, L, nvar)
        flag = "  <-- half-symbol" if abs(d - round(d) - 0.5) < 1e-6 or abs(d*2-round(d*2))<1e-9 and round(d*2)%2==1 else ""
        print(f"  {d:6.2f} {bss:12.4f} {bfs:12.4f}{'  <- half-symbol' if abs((d%1)-0.5)<1e-6 else ''}")


if __name__ == "__main__":
    main()
