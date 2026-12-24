#!/usr/bin/env python3
"""LDPC codec validation — 802.11n rate-1/2 AWGN waterfall (Phase 2.2).

Validates the standalone NumPy LDPC codec (`fec/`) before it is wired into the
turbo loop: encode random messages, BPSK over AWGN, min-sum decode, and plot the
coded BER/BLER waterfall against the uncoded BPSK reference. A steep waterfall
landing near the code's ~1.3 dB threshold with multi-dB coding gain is the
evidence the encoder + decoder are correct.

Outputs to ``results/``: ldpc_waterfall.png + ldpc_summary.json.

Usage:
    python scripts/run_ldpc_validation.py [--blocks N] [--seed S] [--outdir DIR]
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
from scipy.special import erfc

from fec.bp_decoder import BPDecoder
from fec.ldpc import LDPCCode


def run_point(code, dec, ebn0_db, n_blocks, rng):
    r = code.rate
    esn0 = 10 ** (ebn0_db / 10) * r  # Es/N0 = r * Eb/N0
    sigma = np.sqrt(1 / (2 * esn0))
    bit_err = blk_err = 0
    for _ in range(n_blocks):
        m = rng.integers(0, 2, code.k)
        c = code.encode(m)
        x = 1 - 2 * c.astype(float)  # BPSK: bit 0 -> +1
        y = x + sigma * rng.standard_normal(code.n)
        out = dec.decode(2 * y / sigma**2)
        e = int(np.sum(code.message_bits(out.bits) != m))
        bit_err += e
        blk_err += e > 0
    return bit_err / (n_blocks * code.k), blk_err / n_blocks


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blocks", type=int, default=60, help="codeword blocks per point")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    args.outdir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(args.seed)

    code = LDPCCode.from_802_11n("1/2")
    dec = BPDecoder(code.H, max_iter=50, alpha=0.8)
    print(f"802.11n LDPC: N={code.n} K={code.k} rate={code.rate:.3f}")

    grid = np.arange(0.5, 3.01, 0.25)
    ber, bler = [], []
    for ebn0 in grid:
        b, bl = run_point(code, dec, ebn0, args.blocks, rng)
        ber.append(b)
        bler.append(bl)
        print(f"  Eb/N0={ebn0:4.2f} dB  BER={b:.3e}  BLER={bl:.3e}")

    uncoded = 0.5 * erfc(np.sqrt(10 ** (grid / 10)))

    fig, ax = plt.subplots(figsize=(7, 5))
    for y, label, style in [
        (uncoded, "uncoded BPSK (theory)", "-"),
        (np.array(ber), "LDPC coded BER", "-o"),
        (np.array(bler), "LDPC block error rate", "-s"),
    ]:
        y = np.asarray(y, float).copy()
        y[y <= 0] = np.nan
        ax.semilogy(grid, y, style, label=label, markersize=6)
    ax.set_xlabel("Eb/N0 (dB)")
    ax.set_ylabel("error rate")
    ax.set_title("802.11n rate-1/2 (N=1944) LDPC over AWGN — min-sum, 50 iter")
    ax.grid(True, which="both", alpha=0.3)
    ax.set_ylim(bottom=1e-5)
    ax.legend()
    fig.tight_layout()
    fig.savefig(args.outdir / "ldpc_waterfall.png", dpi=120)
    plt.close(fig)

    summary = {
        "code": {"n": code.n, "k": code.k, "rate": code.rate, "z": code.z},
        "decoder": {"algorithm": "normalized-min-sum", "max_iter": 50, "alpha": 0.8},
        "blocks_per_point": args.blocks,
        "ebn0_db": grid.tolist(),
        "ber": [float(x) for x in ber],
        "bler": [float(x) for x in bler],
        "uncoded_bpsk_ber": [float(x) for x in uncoded],
    }
    (args.outdir / "ldpc_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\nPlot + summary written to {args.outdir}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
