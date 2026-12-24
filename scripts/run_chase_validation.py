#!/usr/bin/env python3
"""Is Chase combining worth the plumbing? — the gate for wiring HARQ into the link layer.

`fec/harq.py` has been validated and unused since it was written; `RESULTS.md` claimed the
fast rungs were "ARQ-recovered" when in fact `ArqSession` discards a failed frame and
retransmits it from scratch (docs/archive/capability_audit.md). Before building the receive-path
plumbing to fix that, this measures whether combining actually beats what plain ARQ already
does.

The honest baseline is **best-of-two, not single-shot**: plain retransmission already gives
the receiver two independent attempts at the same codeword, and both columns spend the same
airtime. Chase has to beat that to be worth anything.

Usage:  python scripts/run_chase_validation.py [--trials N]
See docs/RESULTS.md and docs/reference/prd_turn_protocol.md (M4).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from fec.bp_decoder import BPDecoder
from fec.harq import ChaseCombiner
from fec.ldpc import LDPCCode


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trials", type=int, default=40)
    ap.add_argument("--grid", nargs="*", type=float,
                    default=[-4.0, -3.5, -3.0, -2.5, -2.0, -1.5])
    args = ap.parse_args(argv)

    code = LDPCCode.from_802_11n("1/2")
    dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
    info = np.asarray(code.info_cols, dtype=int)
    rng = np.random.default_rng(7)

    def llr_of(bits, esn0_db):
        s = 1.0 - 2.0 * np.asarray(bits)
        sigma2 = 1.0 / (2 * 10 ** (esn0_db / 10))
        y = s + np.sqrt(sigma2) * rng.standard_normal(s.size)
        return 2.0 * y / sigma2

    def delivered(out, m):
        return np.array_equal(np.asarray(out.bits)[info], m)

    print(f"Chase combining vs plain retransmission — rate-1/2 LDPC (n={code.n}), "
          f"BPSK/AWGN, N={args.trials}")
    print("Both columns spend the SAME airtime: two transmissions of one codeword.")
    print("Plain ARQ decodes them independently; Chase adds their channel LLRs.\n")
    print(f"  {'Es/N0':>6} {'1 shot':>9} {'best-of-2':>11} {'Chase-2':>9}")
    print("  " + "-" * 38)

    worst_gap = 0.0
    for esn0 in args.grid:
        f1 = f2 = fc = 0
        for _ in range(args.trials):
            m = rng.integers(0, 2, code.k)
            cw = np.asarray(code.encode(m))
            l1, l2 = llr_of(cw, esn0), llr_of(cw, esn0)
            s1 = delivered(dec.decode(l1), m)
            s2 = delivered(dec.decode(l2), m)
            ch = ChaseCombiner(dec, code.n)
            ch.add("f", l1)
            sc = delivered(ch.add("f", l2), m)
            f1 += (not s1)
            f2 += (not (s1 or s2))
            fc += (not sc)
        print(f"  {esn0:>5.1f} {f1 / args.trials:>9.2f} {f2 / args.trials:>11.2f} "
              f"{fc / args.trials:>9.2f}")
        worst_gap = max(worst_gap, (f2 - fc) / args.trials)

    print()
    print(f"  Largest advantage over plain retransmission: {worst_gap:.0%} of frames")
    print("  Chase costs no extra airtime and needs nothing signalled on the wire — the")
    print("  receiver simply keeps what it already received instead of discarding it.")
    return 0 if worst_gap > 0.5 else 1


if __name__ == "__main__":
    sys.exit(main())
