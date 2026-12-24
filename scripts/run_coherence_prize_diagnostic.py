#!/usr/bin/env python3
"""How much is coherence worth at the floor? A genie upper bound (PRD §6).

The M1 result showed the floor is non-coherent-modulation-limited: ~16 dB from AWGN
capacity, of which ~1 dB/doubling of repetition is non-coherent *combining* loss (2 vs
3 dB/doubling). The big remaining lever is coherent detection — but that needs the CSI
bootstrap, the project's hard wall. Before fighting that wall, measure the ceiling: how
many dB does *genie* CSI actually buy for this waveform?

This isolates it at the uncoded level (the code adds ~the same gain to both paths, so
the gap carries over). A bit is sent as R repeated BFSK symbols, each over an
independent flat Rayleigh fade + AWGN (block fading per symbol — the R=repeat,
one-fade-per-symbol regime of the floor mode at baud≈coherence-time). Two receivers:

  * non-coherent square-law combining  — sum |matched-filter|^2 over the R looks
    (what the floor mode does today).
  * genie-coherent MRC                  — coherently combine the R looks using the
    TRUE per-symbol channel (the upper bound a perfect bootstrap could reach).

Reports BER vs Eb/N0 for both and the dB gap at a target BER — the maximum coherence
prize. A small gap ⇒ the floor is genuinely near its limit and the bootstrap is not
worth it; a large gap ⇒ the several dB are real and gated only by CSI.

Usage:
    python scripts/run_coherence_prize_diagnostic.py [--R 40] [--ebn0 4 6 8 10 12]
        [--bits 20000] [--target-ber 1e-3]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SPS = 40  # samples/symbol for the diagnostic tones (fs-agnostic; only the gap matters)


def _tones():
    """Two orthonormal BFSK tones (unit energy), (2, SPS)."""
    t = np.arange(SPS)
    f0, f1 = 4.0 / SPS, 8.0 / SPS  # integer cycles -> orthogonal over the symbol
    tn = np.stack([np.exp(2j * np.pi * f0 * t), np.exp(2j * np.pi * f1 * t)])
    return tn / np.sqrt(SPS)  # ||tone||^2 = 1


def _run(R, ebn0_db, n_bits, rng, pilot_frac=0.0):
    """Return (non-coherent BER, genie-coherent BER, pilot-aided BER).

    ``pilot_frac`` α splits each symbol's energy: (1−α) into the data tone, α into a
    continuous pilot tone that gives a per-symbol channel estimate ĥ = h + noise/√α.
    The pilot-aided receiver derotates + MRC-combines with ĥ (α=0 disables it).
    """
    es_n0 = 10 ** ((ebn0_db - 10 * np.log10(R)) / 10)  # per-symbol Es/N0
    sigma2 = 1.0 / es_n0
    a = pilot_frac
    bits = rng.integers(0, 2, n_bits)
    nc_err = co_err = pa_err = 0
    for b in bits:
        h = (rng.standard_normal(R) + 1j * rng.standard_normal(R)) / np.sqrt(2)
        c = np.zeros((R, 2), dtype=complex)
        noise = np.sqrt(sigma2 / 2) * (rng.standard_normal((R, 2)) + 1j * rng.standard_normal((R, 2)))
        c[:, b] = h * np.sqrt(1.0 - a)  # data tone carries (1−α) of the energy
        c += noise
        d_nc = np.sum(np.abs(c) ** 2, axis=0)
        nc_err += int(np.argmax(d_nc) != b)
        d_co = np.sum(np.real(np.conj(h)[:, None] * c), axis=0)
        co_err += int(np.argmax(d_co) != b)
        if a > 0:
            npil = np.sqrt(sigma2 / 2) * (rng.standard_normal(R) + 1j * rng.standard_normal(R))
            h_est = h + npil / np.sqrt(a)  # pilot carries α of the energy
            d_pa = np.sum(np.real(np.conj(h_est)[:, None] * c), axis=0)
            pa_err += int(np.argmax(d_pa) != b)
    n = n_bits
    return nc_err / n, co_err / n, (pa_err / n if a > 0 else float("nan"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--R", type=int, default=40)
    ap.add_argument("--ebn0", type=float, nargs="+", default=[2, 4, 6, 8, 10, 12, 14])
    ap.add_argument("--bits", type=int, default=20000)
    ap.add_argument("--target-ber", type=float, default=1e-3)
    ap.add_argument("--pilot-frac", type=float, default=0.0,
                    help="energy fraction in a continuous pilot tone (per-symbol phase ref)")
    a = ap.parse_args(argv)
    rng = np.random.default_rng(0)

    pa_on = a.pilot_frac > 0
    print(f"Coherence prize (uncoded BFSK, R={a.R} flat-Rayleigh looks/bit, "
          f"{a.bits} bits/pt{f', pilot α={a.pilot_frac}' if pa_on else ''})")
    hdr = f"  {'Eb/N0':>6} | {'non-coh BER':>12} | {'genie-coh BER':>13}"
    if pa_on:
        hdr += f" | {'pilot-aided':>12}"
    print(hdr)
    nc_curve, co_curve, pa_curve = [], [], []
    for e in a.ebn0:
        nc, co, pa = _run(a.R, e, a.bits, rng, a.pilot_frac)
        nc_curve.append((e, nc)); co_curve.append((e, co)); pa_curve.append((e, pa))
        line = f"  {e:+5.0f}  | {nc:>12.2e} | {co:>13.2e}"
        if pa_on:
            line += f" | {pa:>12.2e}"
        print(line, flush=True)

    def _threshold(curve):
        xs = [e for e, b in curve if b > 0]
        ys = [b for e, b in curve if b > 0]
        if len(xs) < 2:
            return float("nan")
        return float(np.interp(np.log10(a.target_ber), np.log10(ys)[::-1], np.array(xs)[::-1]))

    nc_t, co_t = _threshold(nc_curve), _threshold(co_curve)
    print(f"\n  Eb/N0 at BER {a.target_ber:.0e}:  non-coh {nc_t:+.1f} dB   "
          f"genie-coh {co_t:+.1f} dB")
    print(f"  ==> coherence prize (max, with genie CSI): {nc_t - co_t:+.1f} dB")
    if pa_on:
        pa_t = _threshold(pa_curve)
        print(f"  pilot-aided (α={a.pilot_frac}): {pa_t:+.1f} dB  "
              f"==> captures {nc_t - pa_t:+.1f} dB of the {nc_t - co_t:.1f} dB prize")
    return 0


if __name__ == "__main__":
    sys.exit(main())
