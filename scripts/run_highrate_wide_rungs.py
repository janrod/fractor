#!/usr/bin/env python3
"""The three wide high-rate coherent rungs — are they real ladder rungs, not just constructible?

The FER surface (`arq.fer_surface.FER_SURFACE`) measures `wide-16qam-r45/r56/r78` as the
goodput winners on the `good` channel at high SNR, but they are candidates only until two
things are shown on the flying PHY, at their operating point:

1. **No error floor.** On AWGN the high-rate QC-LDPC codes (`fec.qc_ldpc.make_qc_ldpc`, via
   `modem.turbo_qam.get_code`) must fall to FER 0 and stay there — a punctured mother code
   would floor at these rates, which is exactly what a *real* high-rate code buys
   (docs/archive/floor_mode_rethink.md). This is the AWGN leg.
2. **A well-behaved fading FER.** On `good` Watterson (0.5 ms / 0.1 Hz) none of them is ever
   error-free — the flat-fading outage leaves a floor ~0.08–0.13 — which is precisely why the
   ladder carries them as `goodput_only`, not error-free, rungs. This leg reproduces the
   surface's `good` rows on the same PHY so a reader can see they agree in shape.

Geometry is `_turbo_good`'s (arq.rate_control): 16-QAM, `n_taps=6/half_window=20` wide
equalizer, `preamble_len=60/pilot_len=12/data_block=96/n_turbo=8`. The three rungs differ only
in code rate — 4/5, 5/6, 7/8 — realising k = 1539/1620/1701 (block_bits) and 5863/6171/6480
info bps at 2400 sps.

Both legs use the **transmit-power** SNR convention (`channel_sim.awgn`): the noise is
referenced to the power measured BEFORE the channel, never the faded output — normalising to
the fade divides the flat-fading outage out of the curve (7.6 dB at FER 0.05; engineering
review 2026-09-05 R3). The AWGN leg has no channel, so there the transmit power simply IS
`mean|s|^2` (see the noise line's comment) — the same number, not an R3 renormalisation.

Evidence class: `sim`. Every number carries its operating point.

Usage:
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
        python scripts/run_highrate_wide_rungs.py [--blocks 16] [--out results/....json]
See docs/RESULTS.md, arq.fer_surface, and the Lane A design spec.
"""

from __future__ import annotations

# Pin the BLAS thread pools to 1 BEFORE importing numpy: the sweep is single-process here,
# but NumPy's own pool otherwise fights the shared cloud box (CLAUDE.md measurement
# discipline — 2.4x on an identical workload). Mirrors every scripts/run_*.py.
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from arq.fer_surface import FER_SURFACE, SNR_GRID_DB
from channel_sim import get_profile
from channel_sim.awgn import add_snr4k_noise, tx_power
from channel_sim.watterson import WattersonChannel
from modem.turbo_qam import QAMTurboConfig, build_qam_link, get_code
from modem.passband import SHIPPED_SYMBOL_RATE
from scripts._sweep import (EXIT_OK, EXIT_VACUOUS, VacuousSweep, assert_any_varies,
                            write_result)

# Follows the shipped waveform: these rungs are FER-surface keys
# (`wide-16qam-r45/r56/r78`), whose documented reopening condition is a re-measure
# through the station chain -- which must happen at the rate we transmit, not 2400.
SR = SHIPPED_SYMBOL_RATE
OFF = 10 * np.log10(SR / 4000.0)  # Es/N0 -> SNR@4k (== -2.22 dB)

# The three wide high-rate coherent rungs: (code_rate, fer_key). 16-QAM, good-channel
# geometry; the only variable between them is the code rate.
RUNGS = [("4/5", "wide-16qam-r45"),
         ("5/6", "wide-16qam-r56"),
         ("7/8", "wide-16qam-r78")]


def _cfg(code_rate: str) -> QAMTurboConfig:
    """`_turbo_good`'s geometry, verbatim (arq.rate_control._turbo_good).

    16-QAM, the wide receiver-only equalizer (n_taps=6, half_window=20 — bit-identical
    stream to the old 4/8), 60/12/96 framing, 8 turbo passes. Only ``code_rate`` varies.
    """
    return QAMTurboConfig(constellation="16qam", code_rate=code_rate,
                          preamble_len=60, pilot_len=12, data_block=96,
                          n_taps=6, half_window=20, n_turbo=8)


def awgn_leg(code_rate: str, snr4k_grid, n_blocks: int, seed: int):
    """FER vs SNR@4k on AWGN — proves the high-rate code has no error floor.

    Returns ``(k, info_bps, fer_counts, err_free_snr4k)``. ``fer_counts`` is the raw
    frame-error count per point (0..n_blocks). The sweep axis is SNR@4k; internally each
    point converts to an Es/N0 to size the noise, so the two legs share one grid.
    """
    link = build_qam_link(_cfg(code_rate))
    rng = np.random.default_rng(seed)
    bps = link.code.k / link.frame_symbols() * SR
    fer = []
    for snr4k_db in snr4k_grid:
        esn0 = 10 ** ((snr4k_db - OFF) / 10)  # SNR@4k -> Es/N0 -> linear
        fe = 0
        for _ in range(n_blocks):
            m = rng.integers(0, 2, link.code.k)
            s, meta = link.modulate(m)
            # NOT an R3 site (review 2026-09-05, re-checked in P1 and REFUTED): this leg
            # has no channel, so `s` IS the transmitted stream and mean|s|^2 IS the transmit
            # power. Left as-is deliberately; do not "fix" it to tx_power(s) -- it is the
            # same number -- and do not re-flag it.
            s2 = float(np.mean(np.abs(s) ** 2)) / esn0
            y = s + np.sqrt(s2 / 2) * (
                rng.standard_normal(len(s)) + 1j * rng.standard_normal(len(s)))
            r = link.demodulate(y, meta, noise_var=s2, true_message=m)
            fe += int(np.any(r.message_bits != m))
        fer.append(fe)
    thr = next((g for g, f in zip(snr4k_grid, fer) if f == 0), None)
    return link.code.k, bps, fer, thr


def good_leg(code_rate: str, snr4k_grid, n_blocks: int, seed: int):
    """FER vs SNR@4k on `good` Watterson (0.5 ms / 0.1 Hz) — the fading floor the surface claims.

    Transmit-power convention: the noise is referenced to ``tx_power(s)`` measured BEFORE the
    fade (R3-correct), fed to the demodulator as ``noise_var``. Returns ``(k, info_bps, fer)``
    with FER as a fraction (0..1) per point.
    """
    link = build_qam_link(_cfg(code_rate))
    P = get_profile("good")
    rng = np.random.default_rng(seed)
    bps = link.code.k / link.frame_symbols() * SR
    fer = []
    for snr4k_db in snr4k_grid:
        fe = 0
        for _ in range(n_blocks):
            m = rng.integers(0, 2, link.code.k)
            s, meta = link.modulate(m)
            p_tx = tx_power(s)  # reference power taken from the modulator output, pre-fade
            faded = WattersonChannel(P, fs=SR, rng=rng).apply(s)
            y, var = add_snr4k_noise(faded, p_tx, snr4k_db, SR, rng)
            r = link.demodulate(y, meta, noise_var=var, true_message=m)
            fe += int(np.any(r.message_bits != m))
        fer.append(fe / n_blocks)
    return link.code.k, bps, fer


def _surface_good(fer_key: str, snr4k_db: float):
    """The surface's `good` FER at ``snr4k_db``, or None if that SNR is not a grid point."""
    row = FER_SURFACE.get(fer_key, {}).get("good")
    if row is None:
        return None
    for g, f in zip(SNR_GRID_DB, row):
        if abs(g - snr4k_db) < 1e-6:
            return f
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blocks", type=int, default=64,
                    help="frames per SNR point per rung (both legs). 64 resolves the good "
                         "channel's ~0.10 fading floor (1/64 ≈ 0.016); 16 is too coarse and "
                         "lets a floored rung spuriously read 0/16 at a lucky point")
    ap.add_argument("--snrs", nargs="*", type=float, default=list(range(6, 27, 2)),
                    help="SNR@4k grid (dB) for both legs; overlaps the surface grid on the "
                         "good leg for the shape comparison")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--out", default="results/highrate_wide_rungs.json",
                    help="artefact path; '' to skip writing one")
    args = ap.parse_args(argv)
    warnings.filterwarnings("ignore", category=RuntimeWarning)

    grid = list(args.snrs)
    print(f"=== Wide high-rate coherent rungs (16-QAM, wide eq 6/20), N={args.blocks} "
          f"blocks/pt, SNR@4k grid {grid} dB ===")
    print(f"(SR={SR:.0f} sps; Es/N0 = SNR@4k {-OFF:+.2f} dB)\n")

    # ---- The three rungs (k / info_bps / err-free), plus both legs' curves -------------
    print(f"{'rung':>18} {'k':>5} {'n':>5} {'info_bps':>9}  "
          f"{'AWGN err-free@4k':>16}")
    rows = []
    awgn_families, good_families = {}, {}
    rung_meta = {}
    for code_rate, fer_key in RUNGS:
        k, bps, awgn_fer, thr = awgn_leg(code_rate, grid, args.blocks, args.seed)
        k2, bps2, good_fer = good_leg(code_rate, grid, args.blocks, args.seed)
        assert k == k2 and abs(bps - bps2) < 1e-6  # same link both legs
        name = f"16qam r{code_rate}"
        ef = "—" if thr is None else f"{thr:+.1f} dB"
        print(f"{name:>18} {k:>5} {get_code(code_rate).n:>5} {bps:>9.1f}  {ef:>16}")
        rung_meta[fer_key] = {"rung": name, "code_rate": code_rate, "fer_key": fer_key,
                              "block_bits": k, "n": get_code(code_rate).n, "info_bps": bps,
                              "awgn_error_free_snr4k_db": thr}
        awgn_families[name] = [f / args.blocks for f in awgn_fer]
        good_families[name] = good_fer
        for g, fc in zip(grid, awgn_fer):
            rows.append({"leg": "awgn", "rung": name, "code_rate": code_rate,
                         "snr4k_db": g, "frame_errors": fc, "fer": fc / args.blocks,
                         "blocks": args.blocks})
        for g, ff in zip(grid, good_fer):
            rows.append({"leg": "good", "rung": name, "code_rate": code_rate,
                         "snr4k_db": g, "fer": ff, "blocks": args.blocks,
                         "surface_good_fer": _surface_good(fer_key, g)})

    # ---- AWGN leg: no error floor? ------------------------------------------------------
    print("\n=== AWGN leg — FER(SNR@4k), proving no high-SNR error floor ===")
    print(f"{'rung':>18}  " + " ".join(f"{g:>5.0f}" for g in grid))
    for code_rate, _ in RUNGS:
        name = f"16qam r{code_rate}"
        print(f"{name:>18}  " + " ".join(f"{v:>5.2f}" for v in awgn_families[name]))
    one_frame = 1.0 / args.blocks  # FER of a single stray frame error at this N
    for name, meta in ((m["rung"], m) for m in rung_meta.values()):
        thr = meta["awgn_error_free_snr4k_db"]
        if thr is None:
            print(f"NOTE: {name} did not reach FER 0 on AWGN within the swept range "
                  f"(floor not located ≤ {grid[-1]:+.0f} dB@4k).")
            continue
        # Points strictly above the first-zero crossing. An error *floor* has a signature:
        # the FER stays non-zero at the HIGHEST SNRs (the top point fails), or a tail point
        # carries more than one frame error. Isolated single-frame (=1/N) blips flanked by
        # zeros, with a clean top point, are rare deep-fade events, i.e. Monte-Carlo noise
        # at this N — not a floor (CLAUDE.md: a single point is a hypothesis, not a result).
        tail = [(g, v) for g, v in zip(grid, awgn_families[name]) if g > thr]
        nz = [(g, v) for g, v in tail if v > 0]
        top_fails = bool(tail) and tail[-1][1] > 0
        multi_frame = any(v > one_frame + 1e-9 for _, v in nz)
        if not nz:
            print(f"NOTE: {name} error-free at {thr:+.1f} dB@4k; "
                  f"clean — no error-floor tail above it.")
        elif top_fails or multi_frame:
            print(f"NOTE: {name} error-free at {thr:+.1f} dB@4k but a SUSTAINED non-zero "
                  f"tail remains ({', '.join(f'{g:+.0f}:{v:.3f}' for g, v in nz)}; "
                  f"top point {'fails' if top_fails else 'clean'}) — a possible error floor; "
                  f"re-run at higher N to confirm.")
        else:
            blips = ", ".join(f"{g:+.0f}" for g, _ in nz)
            print(f"NOTE: {name} error-free at {thr:+.1f} dB@4k; only isolated single-frame "
                  f"(=1/{args.blocks}) blip(s) at {blips} dB, top point ({grid[-1]:+.0f}) "
                  f"error-free — no error floor RESOLVED at N={args.blocks} (any residual "
                  f"floor is below ~1/N = {one_frame:.3f}); probe higher N for the deep tail.")

    # ---- good Watterson leg vs the surface ---------------------------------------------
    print("\n=== good Watterson leg — FER(SNR@4k) vs the surface (shape, not exact: this "
          f"run is N={args.blocks}, the surface N=512) ===")
    print(f"{'rung':>18} {'src':>8}  " + " ".join(f"{g:>5.0f}" for g in grid))
    for code_rate, fer_key in RUNGS:
        name = f"16qam r{code_rate}"
        print(f"{name:>18} {'measured':>8}  "
              + " ".join(f"{v:>5.2f}" for v in good_families[name]))
        surf = [_surface_good(fer_key, g) for g in grid]
        print(f"{'':>18} {'surface':>8}  "
              + " ".join((f"{s:>5.2f}" if s is not None else f"{'—':>5}") for s in surf))
        bottom = min(good_families[name])
        print(f"{'':>18} {'':>8}  measured bottoms at FER {bottom:.3f} "
              f"(surface `good` bottoms ~0.08–0.13; never error-free — goodput-only).")

    # ---- non-vacuity --------------------------------------------------------------------
    try:
        awgn_flat = assert_any_varies("snr4k_db", awgn_families)
        good_flat = assert_any_varies("snr4k_db", good_families)
    except VacuousSweep as exc:
        print(f"\nVACUOUS: {exc}")
        return EXIT_VACUOUS
    for name in awgn_flat:
        print(f"NOTE: AWGN {name} is flat across the swept range — its waterfall was not located.")
    for name in good_flat:
        print(f"NOTE: good {name} is flat across the swept range — its floor was not located.")

    # ---- artefact -----------------------------------------------------------------------
    if args.out:
        write_result(args.out, {
            "task": "wide high-rate coherent rungs: FER vs SNR@4k on AWGN (no floor) and "
                    "good Watterson (the fading floor the surface claims)",
            "snr_convention": "transmit_power",
            "operating_point": {
                "symbol_rate": SR, "esn0_to_snr4k_db": OFF,
                "channels": ["AWGN", "good (0.5ms/0.1Hz Watterson)"],
                "blocks_per_point": args.blocks, "seed": args.seed,
                "geometry": {"constellation": "16qam", "preamble_len": 60, "pilot_len": 12,
                             "data_block": 96, "n_taps": 6, "half_window": 20, "n_turbo": 8},
            },
            "rungs": list(rung_meta.values()),
            "axes": {"rung": [f"16qam r{r}" for r, _ in RUNGS], "snr4k_db": grid},
            "rows": rows,
            "vacuity": {"checked_axes": ["snr4k_db"],
                        "awgn_flat_families": awgn_flat, "good_flat_families": good_flat,
                        "pass": True},
        }, evidence="sim")
        print(f"\nwrote {args.out}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
