#!/usr/bin/env python3
"""Phase 2.5/2.6 breakpoint sweep — the go/no-go curve.

Sweeps Eb/N0 for the full fading turbo link (`modem/turbo_link.py`) across the
CCIR channel set and reports message BER + frame-error rate per profile — the
curve the whole project is aiming at (docs/design.md §7 Phase 2.6).

**Read docs/archive/phase2_gate_memo.md for the interpretation**, especially the
relationship between the Eb/N0 axis here and PACTOR-4's "−20 dB @ 4 kHz" figure
(they are not the same axis; this rate-1/2, symbol-rate config does not target
−20 dB — reaching that needs the robust low-rate/spread modes and a
4 kHz-referenced oversampled chain, both future work).

Per-profile equalizer/frame geometry is matched to the delay spread (n_taps,
half_window) and Doppler (pilot spacing). Disturbed (7 ms/30 Hz) is included but
is the known hard edge — the extreme delay+Doppler combination stresses channel
estimation beyond this config's reliable range.

Outputs to ``results/``: breakpoint_ber.png, breakpoint_summary.json.

Usage:
    python scripts/run_breakpoint_sweep.py [--blocks N] [--seed S]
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

from channel_sim import get_profile
from channel_sim.awgn import tx_power
from channel_sim.watterson import WattersonChannel
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.turbo_link import TurboLink, TurboLinkConfig

SYMBOL_RATE = 2400.0

# Per-profile geometry: n_taps/half_window cover the delay spread (symbols),
# pilot spacing stays within Doppler coherence.
PROFILE_CFG = {
    "good": dict(n_taps=4, half_window=8, pilot_len=16, data_block=48),
    "moderate": dict(n_taps=6, half_window=10, pilot_len=20, data_block=48),
    "poor": dict(n_taps=8, half_window=12, pilot_len=24, data_block=40),
    "flutter": dict(n_taps=5, half_window=10, pilot_len=18, data_block=36),
    "disturbed": dict(n_taps=22, half_window=20, pilot_len=48, data_block=28),
}


def sweep_profile(code, il, dec, prof, grid, n_blocks, rng):
    cfg = TurboLinkConfig(preamble_len=200, n_turbo=8, **PROFILE_CFG[prof])
    link = TurboLink(code, il, dec, cfg)
    P = get_profile(prof)
    ber, per = [], []
    for ebn0 in grid:
        esn0 = code.rate * 10 ** (ebn0 / 10)
        bit_err = 0
        frame_err = 0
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
                rng.standard_normal(len(stream)) + 1j * rng.standard_normal(len(stream))
            )
            res = link.demodulate(y, meta, noise_var=s2, true_message=m)
            e = int(np.sum(res.message_bits != m))
            bit_err += e
            frame_err += e > 0
        ber.append(bit_err / (n_blocks * code.k))
        per.append(frame_err / n_blocks)
    return ber, per


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blocks", type=int, default=8)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--profiles", nargs="*",
                    default=["good", "moderate", "poor", "flutter"])
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    args.outdir.mkdir(parents=True, exist_ok=True)
    # (The blanket RuntimeWarning suppression here was hiding the Watterson
    # under-resolution warning -- and every OTHER RuntimeWarning with it, which is
    # why nobody saw the fade degenerate. The warning is gone: the generator now
    # resolves the spectrum by construction (channel_sim.watterson, P1 E4), so the
    # suppression is deleted rather than narrowed.)
    rng = np.random.default_rng(args.seed)

    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)

    grid = np.arange(0.0, 12.1, 2.0)
    summary = {"symbol_rate": SYMBOL_RATE, "code_rate": code.rate,
               "evidence": "sim", "snr_convention": "transmit_power",
               "blocks_per_point": args.blocks, "ebn0_db": grid.tolist(),
               "profile_cfg": PROFILE_CFG, "ber": {}, "per": {}, "threshold_db": {}}

    fig, ax = plt.subplots(figsize=(7.5, 5))
    print(f"Breakpoint sweep, {args.blocks} blocks/pt:")
    for prof in args.profiles:
        ber, per = sweep_profile(code, il, dec, prof, grid, args.blocks, rng)
        summary["ber"][prof] = ber
        summary["per"][prof] = per
        # Threshold = lowest Eb/N0 with BER < 1e-3.
        thr = next((float(g) for g, b in zip(grid, ber) if b < 1e-3), None)
        summary["threshold_db"][prof] = thr
        print(f"  {prof:10s} BER: " + " ".join(f"{b:.2e}" for b in ber)
              + f"   (thr≈{thr} dB)")
        y = np.array(ber, float).copy()
        y[y <= 0] = 3e-5  # zero errors observed -> mark at the floor so the cliff shows
        ax.semilogy(grid, y, "-o", label=prof, markersize=5)

    ax.axhline(1.0 / (args.blocks * code.k), ls=":", color="gray", lw=0.8)
    ax.set_xlim(grid.min(), grid.max())
    ax.set_xlabel("Eb/N0 (dB, info bit, rate-1/2)")
    ax.set_ylabel("message BER")
    ax.set_title("Fading turbo link — breakpoint sweep over CCIR channels\n"
                 "(pilot-tracked, decision-directed, rate-1/2 LDPC, symbol-rate)")
    ax.grid(True, which="both", alpha=0.3)
    ax.set_ylim(bottom=1e-5)
    ax.legend(title="CCIR profile")
    fig.tight_layout()
    fig.savefig(args.outdir / "breakpoint_ber.png", dpi=120)
    plt.close(fig)

    (args.outdir / "breakpoint_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\nPlot + summary written to {args.outdir}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
