#!/usr/bin/env python3
"""Incremental-redundancy hybrid ARQ (IR-HARQ) — the soft form of PACTOR's Memory ARQ.

Plain ARQ resends a whole frame on a NAK. IR-HARQ (`fec/harq.py`) instead sends the codeword
in rate-compatible increments: a high-rate first shot, then only the *extra* parity the channel
needs, the receiver combining all receptions. The code rate adapts to the channel automatically.

This measures the payoff on AWGN — throughput efficiency = k / (bits transmitted per delivered
message) — for three strategies at each Eb/N0:

- **fixed r1/2**   — always transmit the full rate-1/2 codeword once (no adaptivity).
- **Chase**        — transmit rate-1/2, and on failure resend + combine (up to 3 rounds).
- **IR-HARQ**      — transmit rate-2/3 first, add the parity increment on failure to reach r1/2.

IR matches the others where they work and beats them wherever the channel can carry a higher
rate — it spends exactly the redundancy each frame needs and no more.

Usage:
    python scripts/run_harq_demo.py [--blocks 120]
"""

from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from fec.bp_decoder import BPDecoder
from fec.harq import IRReceiver, IRScheme
from fec.ldpc import LDPCCode


def _llr(bits, ebn0_db, rng):
    n0 = 1.0 / (2 * 10 ** (ebn0_db / 10))  # per info-bit Eb/N0, unit-energy BPSK
    y = (1 - 2 * bits.astype(float)) + np.sqrt(n0) * rng.standard_normal(bits.size)
    return 2 * y / n0


def run(mode, code, sch, dec, ebn0_db, n_blocks, seed=1):
    rng = np.random.default_rng(seed)
    bits_used, delivered = 0, 0
    for _ in range(n_blocks):
        m = rng.integers(0, 2, code.k)
        cw = code.encode(m)
        ok = False
        if mode == "fixed":
            out = dec.decode(_llr(cw, ebn0_db, rng))
            ok = np.array_equal(code.message_bits(out.bits), m)
            bits_used += code.n
        elif mode == "chase":
            acc = np.zeros(code.n); seen = 0
            for _r in range(3):
                acc += _llr(cw, ebn0_db, rng); seen += code.n
                if np.array_equal(code.message_bits(dec.decode(acc).bits), m):
                    ok = True; break
            bits_used += seen
        else:  # ir
            rx = IRReceiver(sch, dec)
            for inc in range(sch.n_increments):
                rx.add(inc, _llr(sch.transmit(cw, inc), ebn0_db, rng))
                if np.array_equal(code.message_bits(rx.decode().bits), m):
                    ok = True; break
            bits_used += rx.bits_seen
        delivered += ok
    eff = code.k * delivered / bits_used if bits_used else 0.0
    return delivered / n_blocks, eff


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blocks", type=int, default=120)
    args = ap.parse_args(argv)
    warnings.filterwarnings("ignore", category=RuntimeWarning)

    code = LDPCCode.from_802_11n("1/2")
    dec = BPDecoder(code.H, max_iter=50, alpha=0.8)
    sch = IRScheme(code, rates=(2 / 3, 0.5), seed=7)

    print(f"IR-HARQ throughput efficiency (k·delivered / bits sent), N={args.blocks}/pt")
    print(f"increments: {[int(i.size) for i in sch.increments]} bits (rates {sch.rates})\n")
    print(f"{'Eb/N0':>6} | {'fixed r1/2':>18} | {'Chase r1/2':>18} | {'IR-HARQ':>18}")
    print(f"{'(dB)':>6} | {'deliv  eff':>18} | {'deliv  eff':>18} | {'deliv  eff':>18}")
    for ebn0 in [0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0]:
        df, ef = run("fixed", code, sch, dec, ebn0, args.blocks)
        dc, ec = run("chase", code, sch, dec, ebn0, args.blocks)
        di, ei = run("ir", code, sch, dec, ebn0, args.blocks)
        print(f"{ebn0:>6.1f} | {df:>10.2f}  {ef:.3f} | {dc:>10.2f}  {ec:.3f} | "
              f"{di:>10.2f}  {ei:.3f}")
    print("\nIR matches r1/2 on weak channels and beats it (up to ~+33%) where the channel "
          "carries rate 2/3 — spending only the parity each frame needs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
