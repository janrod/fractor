#!/usr/bin/env python3
"""The speed ceiling vs PACTOR-4 — 64-QAM + purpose-built high-rate LDPC, and compression.

Closes the throughput gap to PACTOR-4 (design.md §4.1: 5512 bps raw @ ~+17 dB AWGN; up to
10,500 bps with PMC compression on text). Two levers, both here:

1. **64-QAM (`modem.constellation.qam64`) + a purpose-built high-rate QC-LDPC
   (`fec.qc_ldpc`).** At a fixed throughput, a lower constellation with a *real* high-rate
   code is more SNR-efficient than a high constellation with a low-rate code — and real
   high-rate codes reach rates where puncturing the rate-1/2 mother code error-floors. This
   sweeps the top rungs on **AWGN** (the channel PACTOR-4's headline speed is quoted on) and
   reports the error-free SNR@4k of each.

2. **Payload compression (`arq.compression`, PACTOR-4's PMC analogue).** The effective
   throughput on text = raw bps × compression ratio; measured on representative ham traffic.

Usage:
    python scripts/run_highrate_ldpc_validation.py [--blocks 16]
"""

from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from arq.compression import compress
from scripts._sweep import (EXIT_OK, EXIT_VACUOUS, VacuousSweep, assert_any_varies, assert_varies,
                            write_result)
from modem.turbo_qam import QAMTurboConfig, build_qam_link

# Sourced from the shipped modem, never re-declared. This was `SR = 2400.0` until
# 2026-09-23 -- a literal left behind by the 2400 -> 2000 narrowing, which made every
# rate in RESULTS.md's "Speed -- the coherent ceiling" section 1.2x high (5554/7005/7881
# where the waveform carries 4629/5838/6568). The SNR thresholds are Es/N0-derived and
# were unaffected; only the bps figures moved. `scripts/tests/test_shipped_symbol_rate.py`
# enumerates the remaining hard-coded copies.
from modem.passband import SHIPPED_SYMBOL_RATE

SR = SHIPPED_SYMBOL_RATE
OFF = 10 * np.log10(SR / 4000.0)  # Es/N0 -> SNR@4k
PACTOR4_BPS, PACTOR4_SNR = 5512.0, 17.0  # design.md §4.1

LEAN = dict(preamble_len=60, pilot_len=12, data_block=96, n_taps=3, half_window=8, n_turbo=10)

# The ceiling ladder: (constellation, code_rate). 64-QAM and the high-rate QC-LDPC codes.
RUNGS = [("16qam", "1/2"), ("16qam", "3/4"), ("64qam", "1/2"),
         ("64qam", "2/3"), ("64qam", "3/4")]

# A realistic mix of *distinct* messages (not one repeated line), so the ratio reflects
# genuine traffic rather than a pathologically compressible sample.
HAM_TEXT = (
    b"From: KJ7ABC To: W1XYZ Subj: Net check-in. Conditions clear, winds NW 15kt, "
    b"pressure 1013 steady, temp 18C. Will check in 1800Z on 14.105. 73\n"
    b"WX report DN17: sky broken 4000ft, vis 10mi, temp 6C dewpoint 2C, altimeter "
    b"30.12 falling. Small craft advisory in effect until 2200 local.\n"
    b"ICS-213: Priority. Request 200 sandbags and two pumps at the north levee by "
    b"0600. Water rising 2in/hr. Contact EOC on 146.520 simplex. K.\n"
    b"Position report: 44.9821N 93.2637W at 1642Z, course 090 speed 5.5kt, all well "
    b"aboard, next sched 2100Z. Barometer 1009 and slowly falling.\n"
    b"Traffic: NR 42 R HXG KJ7ABC 15 Duluth MN 1630Z. Happy birthday stop see you "
    b"at Field Day stop bring the big antenna stop 73 stop\n")


def awgn_floor(cst, rate, grid, n_blocks, seed=2026):
    link = build_qam_link(QAMTurboConfig(constellation=cst, code_rate=rate, **LEAN))
    rng = np.random.default_rng(seed)
    bps = link.code.k / link.frame_symbols() * SR
    fer = []
    for esn0_db in grid:
        esn0 = 10 ** (esn0_db / 10); fe = 0
        for _ in range(n_blocks):
            m = rng.integers(0, 2, link.code.k)
            s, meta = link.modulate(m)
            # NOT an R3 site (review 2026-09-05, re-checked in P1 and REFUTED): `awgn_floor`
            # has no channel, so `s` IS the transmitted stream and mean|s|^2 IS the transmit
            # power. Left as-is deliberately; do not "fix" it to tx_power(s) -- it is the
            # same number -- and do not re-flag it.
            s2 = float(np.mean(np.abs(s) ** 2)) / esn0
            y = s + np.sqrt(s2 / 2) * (rng.standard_normal(len(s)) + 1j * rng.standard_normal(len(s)))
            r = link.demodulate(y, meta, noise_var=s2, true_message=m)
            fe += int(np.any(r.message_bits != m))
        fer.append(fe)
    thr = next((g for g, f in zip(grid, fer) if f == 0), None)
    return bps, fer, (None if thr is None else thr + OFF)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blocks", type=int, default=16)
    ap.add_argument("--out", default="results/highrate_ldpc_validation.json",
                    help="artefact path; '' to skip writing one")
    args = ap.parse_args(argv)
    warnings.filterwarnings("ignore", category=RuntimeWarning)

    grid = list(range(8, 25, 2))
    print(f"=== Speed ceiling on AWGN (N={args.blocks}) — PACTOR-4: {PACTOR4_BPS:.0f} bps "
          f"@ +{PACTOR4_SNR:.0f} dB ===")
    print(f"{'mode':>14} {'bps':>6} {'vs P4':>6} {'err-free SNR@4k':>16}")
    best = None
    rows = []
    for cst, rate in RUNGS:
        bps, fer, snr4k = awgn_floor(cst, rate, grid, args.blocks)
        rel = f"{bps / PACTOR4_BPS:.2f}x"
        snrs = "—" if snr4k is None else f"{snr4k:+.1f} dB"
        print(f"{cst + ' r' + rate:>14} {bps:>6.0f} {rel:>6} {snrs:>16}")
        rows.extend({"rung": f"{cst} r{rate}", "constellation": cst, "code_rate": rate,
                     "info_bps": bps, "esn0_db": g, "snr4k_db": g + OFF,
                     "frame_errors": e, "fer": e / args.blocks,
                     "blocks": args.blocks, "error_free_snr4k_db": snr4k}
                    for g, e in zip(grid, fer))
        # the fastest rung that closes at or below PACTOR-4's own SNR
        if snr4k is not None and snr4k <= PACTOR4_SNR and (best is None or bps > best[0]):
            best = (bps, snr4k, cst, rate)

    # Non-vacuity (review R5): if NO rung's frame-error count moves across a 16 dB
    # Es/N0 sweep the noise never reached the decoder. One flat rung beside varying
    # ones is a waterfall outside the swept range -- reported, not fatal.
    try:
        flat = assert_any_varies("esn0_db", {
            f"{cst} r{rate}": [r["fer"] for r in rows if r["rung"] == f"{cst} r{rate}"]
            for cst, rate in RUNGS})
    except VacuousSweep as exc:
        print(f"VACUOUS: {exc}")
        return EXIT_VACUOUS
    for name in flat:
        print(f"NOTE: {name} is flat across the swept range -- its waterfall was not located.")

    print("\n=== Compression (effective throughput on text — PACTOR-4 PMC analogue) ===")
    ratio = len(HAM_TEXT) / len(compress(HAM_TEXT))
    print(f"ham text {len(HAM_TEXT)} B -> {len(compress(HAM_TEXT))} B  ratio {ratio:.2f}x")

    print("\n=== Verdict ===")
    if best:
        bps, snr4k, cst, rate = best
        print(f"At PACTOR-4's +{PACTOR4_SNR:.0f} dB we run {cst} r{rate} = {bps:.0f} bps "
              f"({bps / PACTOR4_BPS:.2f}x PACTOR-4's {PACTOR4_BPS:.0f}), closing error-free "
              f"at {snr4k:+.1f} dB.")
        print(f"With text compression ({ratio:.1f}x) that is ~{bps * ratio:.0f} bps effective "
              f"(PACTOR-4 with PMC: 10,500 bps).")

    if args.out:
        write_result(args.out, {
            "task": "high-rate QC-LDPC speed ceiling on AWGN: FER vs Es/N0 per rung",
            # AWGN only: `awgn_floor` has no channel, so mean|s|^2 IS the transmit
            # power (this site was flagged in review R3 and REFUTED -- see the
            # comment at the noise line).
            "snr_convention": "transmit_power",
            "operating_point": {
                "symbol_rate": SR, "esn0_to_snr4k_db": OFF, "channel": "AWGN",
                "blocks_per_point": args.blocks, "geometry": LEAN,
                "pactor4_reference_bps": PACTOR4_BPS,
                "pactor4_reference_snr_db": PACTOR4_SNR,
            },
            "axes": {"rung": [f"{c} r{r}" for c, r in RUNGS], "esn0_db": grid},
            "rows": rows,
            "compression": {"corpus_bytes": len(HAM_TEXT),
                            "compressed_bytes": len(compress(HAM_TEXT)),
                            "ratio": ratio},
            "best_at_pactor4_snr": (
                None if best is None else
                {"info_bps": best[0], "error_free_snr4k_db": best[1],
                 "constellation": best[2], "code_rate": best[3]}
            ),
            "vacuity": {"checked_axes": ["esn0_db"], "pass": True},
        }, evidence="sim")
        print(f"wrote {args.out}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
