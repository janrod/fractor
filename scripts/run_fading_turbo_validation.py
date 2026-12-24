#!/usr/bin/env python3
"""First turbo equalization over the *fading* Watterson channel (Phase 2).

Integrates the pieces — Watterson channel (`channel_sim/`), LS channel
estimation (`modem/channel_est.py`), and the turbo loop (`modem/turbo_eq.py`) —
into a first end-to-end run on a real fading channel:

    message -> LDPC encode -> interleave -> BPSK
            -> [known preamble | data] -> Watterson (symbol-rate) -> AWGN
    RX: estimate the symbol-spaced channel from the preamble (LS), then turbo
        equalize/decode the data with that estimate.

**This is a stepping stone, not the go/no-go sweep.** It uses a *single* channel
estimate from the leading preamble, held constant over the whole frame. That is
valid only while the channel stays ~constant over a frame; the run shows exactly
where that breaks:

  * slow fading (CCIR good/moderate/poor at low Doppler over a ~1 s frame):
    the channel is quasi-static, turbo resolves the multipath and decodes;
  * fast fading (flutter 10 Hz, disturbed 30 Hz): the single estimate goes stale
    mid-frame and the loop fails — the classic FreeDV-700D problem (design.md §3).

Closing that gap needs per-midamble channel estimates tracked across the frame
(block-wise / interpolated) feeding a time-varying turbo equalizer, plus
interleaver depth swept against Doppler (design.md §7 Phase 2.4). That is the
main remaining work before the −20 dB breakpoint sweep (§7 Phase 2.5/2.6).

Note: works directly at symbol rate (fs = symbol_rate) rather than through the
RRC/oversampled chain — an intentional simplification to validate the
equalization *algorithm* on fading multipath; pulse-shaping/timing are Phase 1/3
concerns. Low-Doppler under-resolution warnings are expected (a ~1 s frame at
0.1 Hz genuinely spans <1 fade) and are silenced here.

Usage:
    python scripts/run_fading_turbo_validation.py [--blocks N] [--seed S]
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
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
from modem.channel_est import estimate_channel_ls
from modem.turbo_eq import turbo_equalize_decode

SYMBOL_RATE = 2400.0
N_TAPS = 10  # symbol-spaced channel taps to estimate (covers ~4 ms at 2400)
PREAMBLE = 400


def _bpsk(b):
    return (1.0 - 2.0 * np.asarray(b).astype(np.float64)).astype(complex)


def run_profile(code, il, dec, profile_name, ebn0_db, n_blocks, n_turbo, rng):
    prof = get_profile(profile_name)
    esn0 = code.rate * 10 ** (ebn0_db / 10)
    turbo_ber, oneshot_ber = [], []
    for _ in range(n_blocks):
        m = rng.integers(0, 2, code.k)
        ci = il.interleave(code.encode(m))
        pre = rng.integers(0, 2, PREAMBLE)
        xs = np.concatenate([_bpsk(pre), _bpsk(ci)])
        # SNR reference = the TRANSMIT power, measured before the channel
        # (review 2026-09-05 R3): the faded power renormalises each frame to its
        # own fade and divides the flat-fading outage out of the curve (7.6 dB at
        # FER 0.05, rung 3, `good`, 2400 sps, N=200). The Es/N0 axis is unchanged.
        p_tx = tx_power(xs)
        ch = WattersonChannel(prof, fs=SYMBOL_RATE, rng=rng)
        faded = ch.apply(xs)
        s2 = p_tx / esn0
        y = faded + np.sqrt(s2 / 2) * (
            rng.standard_normal(len(faded)) + 1j * rng.standard_normal(len(faded))
        )
        h_hat = estimate_channel_ls(y[:PREAMBLE], _bpsk(pre), N_TAPS)
        yd = y[PREAMBLE : PREAMBLE + code.n]
        rt = turbo_equalize_decode(yd, h_hat, s2, code, il, dec, n_iter=n_turbo,
                                   true_message=m)
        r1 = turbo_equalize_decode(yd, h_hat, s2, code, il, dec, n_iter=1,
                                   true_message=m)
        turbo_ber.append(rt.ber_history[-1])
        oneshot_ber.append(r1.ber_history[-1])
    return float(np.mean(turbo_ber)), float(np.mean(oneshot_ber))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blocks", type=int, default=8)
    ap.add_argument("--seed", type=int, default=3)
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    args.outdir.mkdir(parents=True, exist_ok=True)
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    rng = np.random.default_rng(args.seed)

    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)

    profiles = ["good", "moderate", "poor", "flutter", "disturbed"]
    grid = np.arange(4.0, 15.0, 2.0)
    summary = {"symbol_rate": SYMBOL_RATE, "preamble": PREAMBLE, "n_taps": N_TAPS,
               "evidence": "sim", "snr_convention": "transmit_power",
               "blocks_per_point": args.blocks, "ebn0_db": grid.tolist(),
               "turbo_ber": {}, "oneshot_ber": {}}

    fig, ax = plt.subplots(figsize=(7.5, 5))
    print(f"Fading turbo (single preamble estimate), {args.blocks} blocks/pt:")
    for prof in profiles:
        tb, ob = [], []
        for ebn0 in grid:
            t, o = run_profile(code, il, dec, prof, ebn0, args.blocks, 6, rng)
            tb.append(t)
            ob.append(o)
        summary["turbo_ber"][prof] = tb
        summary["oneshot_ber"][prof] = ob
        print(f"  {prof:10s} turbo: " + " ".join(f"{b:.2e}" for b in tb))
        y = np.array(tb, float).copy()
        y[y <= 0] = np.nan
        ax.semilogy(grid, y, "-o", label=prof, markersize=5)

    ax.set_xlabel("Eb/N0 (dB)")
    ax.set_ylabel("message BER (turbo, 6 iter)")
    ax.set_title("Turbo over fading Watterson — single preamble estimate\n"
                 "(slow fading works; fast fading needs channel tracking)")
    ax.grid(True, which="both", alpha=0.3)
    ax.set_ylim(bottom=1e-5)
    ax.legend(title="CCIR profile")
    fig.tight_layout()
    fig.savefig(args.outdir / "fading_turbo.png", dpi=120)
    plt.close(fig)

    (args.outdir / "fading_turbo_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\nPlot + summary written to {args.outdir}/")
    print("Reminder: single-estimate approach — slow fading only; fast fading "
          "(flutter/disturbed) needs per-midamble channel tracking (next step).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
