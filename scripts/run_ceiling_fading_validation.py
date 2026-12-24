#!/usr/bin/env python3
"""Do the high-rate ceiling rungs survive *fading*? — the gate for putting them in the ladder.

The speed-ceiling results (`run_highrate_ldpc_validation.py`: 16-QAM r3/4, 64-QAM r2/3,
64-QAM r3/4 on the purpose-built QC-LDPC codes) are **AWGN** measurements. Every coherent
rung in `arq.rate_control.DEFAULT_LADDER` carries an error-free floor measured on a real
Watterson *fading* channel. Those are not the same number and must not be mixed: dropping an
AWGN floor into a fading ladder would make the rate controller select a rung the channel
cannot hold, which is exactly the plausible-but-wrong failure this project's test discipline
exists to prevent.

So before any ceiling rung enters the ladder, it needs its floor measured here, the same way
the rungs already there were measured: lean good-channel framing, real Watterson fading,
error-free (FER = 0) threshold over N blocks.

Usage:
    python scripts/run_ceiling_fading_validation.py [--blocks N] [--profiles good moderate]
See docs/RESULTS.md and docs/reference/prd_turn_protocol.md.
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from channel_sim import get_profile
from channel_sim.awgn import tx_power
from channel_sim.watterson import WattersonChannel
from modem.turbo_qam import QAMTurboConfig, build_qam_link

SYMBOL_RATE = 2400.0
# Es/N0 -> SNR@4k, the units the rate ladder and RESULTS.md use.
OFF_DB = 10 * np.log10(SYMBOL_RATE / 4000.0)

# The same lean good-channel geometry the AWGN ceiling run uses, so the only variable
# between that measurement and this one is the channel.
LEAN = dict(preamble_len=60, pilot_len=12, data_block=96, n_taps=4, half_window=8, n_turbo=10)

# (constellation, code_rate, n_kept). The rungs the ladder does not currently contain.
CEILING_RUNGS = [
    ("16qam", "1/2", 1620),   # rate 3/5 by puncturing — already in the ladder, as control
    ("16qam", "3/4", None),
    ("64qam", "1/2", None),
    ("64qam", "2/3", None),
    ("64qam", "3/4", None),
]


def sweep(constellation, code_rate, n_kept, profile, grid, n_blocks, seed):
    """Error-free threshold of one rung on one fading profile."""
    cfg = QAMTurboConfig(constellation=constellation, code_rate=code_rate,
                         n_kept=n_kept, **LEAN)
    link = build_qam_link(cfg)
    code = link.code
    P = get_profile(profile)
    rng = np.random.default_rng(seed)
    bps = code.k / link.frame_symbols() * SYMBOL_RATE
    fer = []
    for esn0_db in grid:
        esn0 = 10 ** (esn0_db / 10)
        ferr = 0
        for _ in range(n_blocks):
            m = rng.integers(0, 2, code.k)
            stream, meta = link.modulate(m)
            # SNR reference = the TRANSMIT power, measured before the channel
            # (review 2026-09-05 R3): the faded power renormalises each frame to its
            # own fade and divides the flat-fading outage out of the curve (7.6 dB at
            # FER 0.05, rung 3, `good`, 2400 sps, N=200). The Es/N0 axis is unchanged.
            p_tx = tx_power(stream)
            faded = WattersonChannel(P, fs=SYMBOL_RATE, rng=rng).apply(stream)
            s2 = p_tx / esn0
            y = faded + np.sqrt(s2 / 2) * (
                rng.standard_normal(len(stream)) + 1j * rng.standard_normal(len(stream)))
            res = link.demodulate(y, meta, noise_var=s2, true_message=m)
            ferr += int(np.any(res.message_bits != m))
        fer.append(ferr / n_blocks)
    return bps, fer


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blocks", type=int, default=8)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--profiles", nargs="*", default=["good", "moderate"])
    ap.add_argument("--grid", nargs="*", type=int, default=list(range(8, 31, 2)))
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    args.outdir.mkdir(parents=True, exist_ok=True)
    warnings.filterwarnings("ignore", category=RuntimeWarning)

    print(f"Ceiling rungs on FADING — {args.blocks} blocks/pt, Es/N0 grid {args.grid} dB")
    print(f"(SNR@4k = Es/N0 {OFF_DB:+.2f} dB)\n")
    summary = {"symbol_rate": SYMBOL_RATE, "esn0_db": args.grid,
               "evidence": "sim", "snr_convention": "transmit_power",
               "blocks_per_point": args.blocks, "offset_db": OFF_DB, "rungs": {}}

    for prof in args.profiles:
        print(f"=== {prof} ===")
        print(f"  {'rung':<20} {'bps':>6} {'err-free Es/N0':>15} {'= SNR@4k':>10}   FER curve")
        for cst, rate, n_kept in CEILING_RUNGS:
            bps, fer = sweep(cst, rate, n_kept, prof, args.grid, args.blocks, args.seed)
            thr = next((g for g, f in zip(args.grid, fer) if f == 0.0), None)
            name = f"{cst} r{rate}" + (f" p{n_kept}" if n_kept else "")
            snr4k = None if thr is None else thr + OFF_DB
            t = "none" if thr is None else f"{thr:+d} dB"
            s = "  —  " if snr4k is None else f"{snr4k:+.1f} dB"
            print(f"  {name:<20} {bps:>6.0f} {t:>15} {s:>10}   "
                  + " ".join(f"{f:.2f}" for f in fer))
            summary["rungs"][f"{prof}/{name}"] = {
                "bps": bps, "fer": fer, "threshold_esn0_db": thr, "threshold_snr4k_db": snr4k}
        print()

    out = args.outdir / "ceiling_fading_summary.json"
    out.write_text(json.dumps(summary, indent=2))
    print(f"Summary written to {out}")
    print("\nA rung with no error-free point on this grid does NOT belong in the rate ladder.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
