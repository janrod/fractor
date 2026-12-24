#!/usr/bin/env python3
"""Turbo-equalization validation (docs/design.md §7 Phase 2.1/2.3).

Demonstrates the turbo loop (MMSE soft-IC equalizer ↔ 802.11n LDPC decoder,
interleaved) on a severe static ISI channel, and quantifies the turbo gain: BER
vs Eb/N0 for one-shot (single pass) vs several turbo iterations, against the
ISI-free LDPC waterfall (the best achievable if the ISI were removed for free).

This is a *mechanism* validation on a known static channel — the last piece
before integrating with the fading Watterson channel + channel estimation, which
is what the −20 dB breakpoint sweep (§7 Phase 2.5/2.6, the go/no-go gate) needs.

Default channel: Proakis B [0.407, 0.815, 0.407] — a classic deep-spectral-null
turbo-equalization benchmark.

Outputs to ``results/``: turbo_waterfall.png, turbo_convergence.png,
turbo_summary.json.

Usage:
    python scripts/run_turbo_validation.py [--blocks N] [--seed S] [--outdir DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.turbo_eq import turbo_equalize_decode

PROAKIS_B = np.array([0.407, 0.815, 0.407], dtype=complex)


def _bpsk(ci):
    return (1.0 - 2.0 * ci.astype(np.float64)).astype(complex)


def run(code, il, dec, h, ebn0_db, n_turbo, n_blocks, rng):
    """Return per-iteration message BER (list length n_turbo)."""
    r = code.rate
    sigma2 = 1.0 / (r * 10 ** (ebn0_db / 10))
    per_iter = np.zeros(n_turbo)
    for _ in range(n_blocks):
        m = rng.integers(0, 2, code.k)
        c = code.encode(m)
        ci = il.interleave(c)
        y = np.convolve(_bpsk(ci), h)[: code.n] + np.sqrt(sigma2 / 2) * (
            rng.standard_normal(code.n) + 1j * rng.standard_normal(code.n)
        )
        res = turbo_equalize_decode(
            y, h, sigma2, code, il, dec, n_iter=n_turbo, true_message=m
        )
        hist = res.ber_history
        # If it converged early, hold the last BER for the remaining iterations.
        hist = hist + [hist[-1]] * (n_turbo - len(hist))
        per_iter += np.array(hist)
    return (per_iter / n_blocks).tolist()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blocks", type=int, default=12)
    ap.add_argument("--seed", type=int, default=20)
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    args.outdir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(args.seed)

    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)
    n_turbo = 6
    h = PROAKIS_B

    grid = np.arange(4.0, 9.01, 1.0)
    print(f"Turbo equalization on Proakis B, rate-1/2 LDPC, {args.blocks} blocks/pt")
    curves = {}  # iteration -> [BER over grid]
    for ebn0 in grid:
        per_iter = run(code, il, dec, h, ebn0, n_turbo, args.blocks, rng)
        for it in range(n_turbo):
            curves.setdefault(it, []).append(per_iter[it])
        print(f"  Eb/N0={ebn0:4.1f}  " + " ".join(f"{b:.2e}" for b in per_iter))

    # ISI-free LDPC bound (h=[1], single pass).
    bound = []
    for ebn0 in grid:
        b = run(code, il, dec, np.array([1.0 + 0j]), ebn0, 1, args.blocks, rng)[0]
        bound.append(b)

    # --- Waterfall: one-shot vs turbo vs bound ---
    fig, ax = plt.subplots(figsize=(7, 5))
    for it, style in [(0, "-s"), (2, "-^"), (n_turbo - 1, "-o")]:
        y = np.array(curves[it], float).copy()
        y[y <= 0] = np.nan
        ax.semilogy(grid, y, style, label=f"turbo it{it+1}", markersize=6)
    yb = np.array(bound, float).copy()
    yb[yb <= 0] = np.nan
    ax.semilogy(grid, yb, "--", color="gray", label="ISI-free LDPC bound")
    ax.set_xlabel("Eb/N0 (dB)")
    ax.set_ylabel("message BER")
    ax.set_title("Turbo equalization on Proakis B — one-shot vs turbo vs bound")
    ax.grid(True, which="both", alpha=0.3)
    ax.set_ylim(bottom=1e-5)
    ax.legend()
    fig.tight_layout()
    fig.savefig(args.outdir / "turbo_waterfall.png", dpi=120)
    plt.close(fig)

    # --- Convergence at a representative SNR (in the threshold region) ---
    conv_ebn0 = 6.0
    conv = run(code, il, dec, h, conv_ebn0, n_turbo, max(args.blocks, 16), rng)
    fig, ax = plt.subplots(figsize=(7, 5))
    yc = np.array(conv, float).copy()
    yc[yc <= 0] = np.nan
    ax.semilogy(np.arange(1, n_turbo + 1), yc, "-o")
    ax.set_xlabel("turbo iteration")
    ax.set_ylabel("message BER")
    ax.set_title(f"Turbo convergence on Proakis B @ Eb/N0={conv_ebn0:.0f} dB")
    ax.grid(True, which="both", alpha=0.3)
    fig.tight_layout()
    fig.savefig(args.outdir / "turbo_convergence.png", dpi=120)
    plt.close(fig)

    summary = {
        "channel": "Proakis B [0.407,0.815,0.407]",
        "code": {"n": code.n, "k": code.k, "rate": code.rate},
        "n_turbo": n_turbo,
        "blocks_per_point": args.blocks,
        "ebn0_db": grid.tolist(),
        "ber_by_iteration": {str(it + 1): curves[it] for it in range(n_turbo)},
        "isi_free_ldpc_bound": bound,
        "convergence_at_6dB": conv,
    }
    (args.outdir / "turbo_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\nPlots + summary written to {args.outdir}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
