#!/usr/bin/env python3
"""Higher-order coherent turbo — the throughput ladder above BPSK.

The BPSK :class:`~modem.turbo_link.TurboLink` is the robust/mid-rate coherent mode;
the floor mode owns the deep-SNR fast-fading edge. This script measures the *speed*
end: :class:`~modem.turbo_qam.QAMTurboLink` running QPSK / 8-PSK / 16-QAM (2/3/4
bits per symbol) on the same MMSE soft-IC turbo equalizer, over real Watterson
fading (good / moderate — the good/slow channels where high SNR and easy CSI let
throughput climb). For each constellation it sweeps Es/N0 and reports the info
throughput (bps at 2400 baud) and frame-error rate, so the error-free operating
point of each rung is visible.

Headline (see docs/archive/floor_mode_rethink.md / the gate memo): QPSK is ~free over BPSK
(same threshold, ~1.85× bps); 8-PSK and 16-QAM trade a few dB of SNR for ~2.6× /
~3.2× the BPSK throughput. This is the coherent link's answer to "close the speed
gap toward PACTOR-4."

Usage:
    python scripts/run_qam_ladder.py [--blocks N] [--profiles good moderate] [--seed S]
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
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.turbo_qam import QAMTurboConfig, QAMTurboLink

SYMBOL_RATE = 2400.0

# Per-profile equalizer/frame geometry, matched to delay spread (n_taps, half_window)
# and Doppler (pilot spacing) — the same table as the BPSK breakpoint sweep.
GEOM = {
    "good": dict(n_taps=4, half_window=8, pilot_len=16, data_block=48),
    "moderate": dict(n_taps=6, half_window=10, pilot_len=20, data_block=48),
    "poor": dict(n_taps=8, half_window=12, pilot_len=24, data_block=40),
}

CONSTELLATIONS = ["bpsk", "qpsk", "8psk", "16qam"]

# Lean good-channel geometry (docs/archive/floor_mode_rethink.md "Pushing the ceiling"): sparse
# pilots + short preamble, valid only where the coherence time is long (good / 0.1 Hz).
LEAN_GEOM = dict(n_taps=4, half_window=8, pilot_len=12, data_block=96, preamble_len=60)
# The extra ceiling rungs (constellation, n_kept). n_kept=1620 => rate 3/5 (puncturing).
CEILING = [("bpsk", None), ("qpsk", None), ("8psk", None),
           ("16qam", None), ("16qam", 1620)]


def sweep(constellation, profile, grid, n_blocks, seed, geom=None, n_kept=None,
          preamble_len=200):
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)
    geom = geom or {**GEOM[profile], "preamble_len": preamble_len}
    cfg = QAMTurboConfig(constellation=constellation, n_turbo=8, n_kept=n_kept, **geom)
    link = QAMTurboLink(code, il, dec, cfg)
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
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blocks", type=int, default=6)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--profiles", nargs="*", default=["good", "moderate"])
    ap.add_argument("--ceiling", action="store_true",
                    help="also map the good-channel ceiling: lean framing + rate-3/5 "
                         "puncturing (16-QAM r=3/5), the peak-throughput operating points")
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    args.outdir.mkdir(parents=True, exist_ok=True)
    warnings.filterwarnings("ignore", category=RuntimeWarning)

    grid = list(range(4, 17, 2))
    summary = {"symbol_rate": SYMBOL_RATE, "esn0_db": grid,
               "evidence": "sim", "snr_convention": "transmit_power",
               "blocks_per_point": args.blocks, "fer": {}, "bps": {},
               "threshold_db": {}}
    print(f"QAM throughput ladder, {args.blocks} blocks/pt, Es/N0 grid {grid} dB:")
    for prof in args.profiles:
        print(f"\n=== {prof} ===")
        summary["fer"][prof] = {}
        summary["bps"][prof] = {}
        summary["threshold_db"][prof] = {}
        for cst in CONSTELLATIONS:
            bps, fer = sweep(cst, prof, grid, args.blocks, args.seed)
            thr = next((g for g, f in zip(grid, fer) if f == 0.0), None)
            summary["fer"][prof][cst] = fer
            summary["bps"][prof][cst] = bps
            summary["threshold_db"][prof][cst] = thr
            print(f"  {cst:6s} {bps:6.0f} bps  FER: "
                  + " ".join(f"{f:.2f}" for f in fer)
                  + f"   (error-free ≥ {thr} dB)")

    if args.ceiling:
        # The good-channel ceiling: lean framing (sparse pilots) + rate-3/5 puncturing.
        # Only valid on a low-Doppler path (see docs); a bigger grid to reach 16-QAM r=3/5.
        cgrid = list(range(6, 23, 2))
        print(f"\n=== ceiling (good, lean framing, Es/N0 {cgrid} dB) ===")
        summary["ceiling"] = {"esn0_db": cgrid, "fer": {}, "bps": {}, "threshold_db": {}}
        for cst, nk in CEILING:
            bps, fer = sweep(cst, "good", cgrid, args.blocks, args.seed,
                             geom=LEAN_GEOM, n_kept=nk)
            rate = 972 / (nk if nk else 1944)
            thr = next((g for g, f in zip(cgrid, fer) if f == 0.0), None)
            label = f"{cst} r={rate:.2f}"
            summary["ceiling"]["fer"][label] = fer
            summary["ceiling"]["bps"][label] = bps
            summary["ceiling"]["threshold_db"][label] = thr
            print(f"  {label:12s} {bps:6.0f} bps  FER: "
                  + " ".join(f"{f:.2f}" for f in fer)
                  + f"   (error-free ≥ {thr} dB)")

    (args.outdir / "qam_ladder_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\nSummary written to {args.outdir}/qam_ladder_summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
