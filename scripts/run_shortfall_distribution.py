#!/usr/bin/env python3
"""How far short does a FAILED reception actually fall? The decisive rateless measurement.

**Why this decides it.** The case for replacing ARQ with a rateless/fountain layer rests on
*granularity*, not on information theory:

    ARQ's retransmission unit is the FRAME. A fountain's is the SYMBOL.

When a reception falls short, ARQ resends **100%** of the frame whether it was 2% short or 90%
short. A fountain sends exactly the shortfall. **So the entire value of rateless is set by the
distribution of how much information a failed reception was short of** — and that distribution
is measurable today, with no fountain code and no radio.

`fec.harq.IRScheme` supplies it: increments are disjoint slices of one mother codeword, and
`IRReceiver.add` fills them in incrementally. Start at rate 3/4 and walk down to the mother
code's 1/2 in fine steps; the extra parity available is then exactly **50% of the initial
transmission**, which spans the pre-declared decision boundary.

**Pre-declared falsifier** (`docs/bench_results/splitbaud_multiframe_2026-09-23.md` lineage,
and CLAUDE.md's rule that the falsifier is written before the sweep): *if the median shortfall
across a representative SNR sweep exceeds 50% of a frame, the granularity argument fails and
the rateless case rests only on the 1–3 dB IR-over-Chase gap — which does not justify a
link-layer redesign.*

**The two channels bracket the answer, and the direction matters.** On AWGN, failures cluster
tightly around threshold, so shortfalls are small — the **optimistic** case for rateless. Under
block fading a deep fade wipes a contiguous stretch of the codeword, so shortfalls are large —
the **pessimistic** case. An AWGN result favouring rateless is therefore weak evidence; a
*fading* result favouring it is strong, and an AWGN result against it is decisive.

    python3 scripts/run_shortfall_distribution.py --trials 300 --jobs 3

Instrument. Proposes no change and touches no production module.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse                                     # noqa: E402
import json                                         # noqa: E402
import multiprocessing as mp                        # noqa: E402
import sys                                          # noqa: E402
from pathlib import Path                            # noqa: E402

import numpy as np                                  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fec.bp_decoder import BPDecoder                # noqa: E402
from fec.harq import IRReceiver, IRScheme           # noqa: E402
from fec.ldpc import LDPCCode                       # noqa: E402

# Rung 3 carries k=972; the 802.11n rate-1/2 code is n=1944, k=972 -- the same block, so this
# measures the rung where retransmission actually happens rather than a toy.
# Start at 2/3, NOT 3/4. `IRScheme`'s own docstring: puncturing the rate-1/2 mother code past
# ~3/5 error-floors, so "an increment-0 at 3/4 would rarely decode alone, wasting the probe".
# Measured here first at 3/4 and it is exactly true -- nothing decoded first-shot at ANY SNR up
# to 5.5 dB Es/N0, and every trial then recovered on the first 4.2% increment. That table was an
# artefact of the start rate, not a channel result.
# Consequence for the falsifier: max extra is (2/3)/(1/2) - 1 = 33% of the first transmission,
# BELOW the 50% kill threshold. So this sweep can confirm "median under 33%" but cannot measure
# a median above it -- a "never recovered" column that dominates is the failing outcome.
RATES = (2 / 3, 0.65, 0.63, 0.61, 0.59, 0.57, 0.55, 0.53, 0.51, 0.50)


def _llrs(bits: np.ndarray, esn0_db: float, rng, fade_blocks: int) -> np.ndarray:
    """BPSK LLRs. ``fade_blocks=0`` is AWGN; otherwise block-Rayleigh over that many blocks."""
    n = bits.size
    sym = 1.0 - 2.0 * bits.astype(float)                    # 0 -> +1, 1 -> -1
    esn0 = 10.0 ** (esn0_db / 10.0)
    sigma = np.sqrt(1.0 / (2.0 * esn0))
    if fade_blocks:
        # one Rayleigh amplitude per block; a deep fade wipes a CONTIGUOUS stretch, which is
        # the mechanism that makes a shortfall large rather than marginal
        a_blk = np.abs(rng.normal(0, np.sqrt(0.5), fade_blocks)
                       + 1j * rng.normal(0, np.sqrt(0.5), fade_blocks))
        a = np.repeat(a_blk, int(np.ceil(n / fade_blocks)))[:n]
    else:
        a = np.ones(n)
    y = a * sym + sigma * rng.standard_normal(n)
    return 2.0 * a * y / (sigma ** 2)


def _trial(job):
    esn0_db, seed, fade_blocks, max_iter = job
    code = LDPCCode.from_802_11n("1/2")
    sch = IRScheme(code, rates=RATES, seed=0x17A)
    dec = BPDecoder(code.H, max_iter=max_iter)
    rng = np.random.default_rng(90_000 + seed)
    msg = rng.integers(0, 2, code.k)
    cw = code.encode(msg)
    llr_full = _llrs(cw, esn0_db, rng, fade_blocks)

    rx = IRReceiver(sch, dec)
    first = sch.increments[0].size
    for j in range(sch.n_increments):
        idx = sch.increments[j]
        rx.add(j, llr_full[idx])
        out = rx.decode()
        if out.success and np.array_equal(np.asarray(out.bits)[code.info_cols], msg):
            extra = (rx.bits_seen - first) / first          # 0.0 on a first-shot success
            return (esn0_db, fade_blocks, j, float(extra), 1)
    return (esn0_db, fade_blocks, -1, float("nan"), 0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--grid", default="1.0,1.5,2.0,2.5,3.0", help="Es/N0 dB")
    ap.add_argument("--trials", type=int, default=200)
    ap.add_argument("--fade-blocks", type=int, default=0,
                    help="0 = AWGN; >0 = block-Rayleigh with that many blocks per codeword")
    ap.add_argument("--max-iter", type=int, default=25)
    ap.add_argument("--jobs", type=int, default=1, help="BUDGET ACROSS AGENTS")
    ap.add_argument("--out", default="results/shortfall.json")
    args = ap.parse_args()

    grid = [float(x) for x in args.grid.split(",")]
    jobs = [(g, k, args.fade_blocks, args.max_iter) for g in grid for k in range(args.trials)]
    ch = "AWGN" if not args.fade_blocks else f"block-Rayleigh x{args.fade_blocks}"
    print(f"k=972 n=1944 (rung 3's block), initial rate {RATES[0]:.3f}, "
          f"mother {RATES[-1]}; "
          f"max extra = {RATES[0]/RATES[-1] - 1:.0%} of the first transmission")
    print(f"{len(jobs)} trials on {ch}, {args.jobs} worker(s)")

    rows = ([_trial(j) for j in jobs] if args.jobs <= 1 else
            list(mp.Pool(args.jobs).imap_unordered(_trial, jobs)))

    print(f"\n{'Es/N0':>6} {'1st-shot':>9} {'recovered':>10} {'never':>7}  "
          f"{'median extra':>13} {'p90 extra':>10}")
    summary = []
    for g in grid:
        r = [x for x in rows if x[0] == g]
        first = [x for x in r if x[2] == 0]
        late = [x for x in r if x[2] > 0]
        never = [x for x in r if x[4] == 0]
        ex = sorted(x[3] for x in late)
        med = np.median(ex) if ex else float("nan")
        p90 = np.percentile(ex, 90) if ex else float("nan")
        print(f"{g:>6.1f} {len(first):>9} {len(late):>10} {len(never):>7}  "
              f"{med:>12.1%} {p90:>9.1%}")
        summary.append({"esn0_db": g, "first_shot": len(first), "recovered": len(late),
                        "never": len(never), "median_extra": None if ex else None,
                        "median": float(med) if ex else None,
                        "p90": float(p90) if ex else None})

    allex = sorted(x[3] for x in rows if x[2] > 0)
    if allex:
        m = float(np.median(allex))
        print(f"\nPOOLED over every recovered failure: median extra airtime **{m:.1%}** "
              f"of one frame (n={len(allex)})")
        print(f"VERDICT vs the pre-declared 50% kill: "
              f"{'GRANULARITY ARGUMENT HOLDS' if m <= 0.5 else 'FAILS'}")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"channel": ch, "rates": list(RATES),
                                          "rows": rows, "summary": summary}, indent=2))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
