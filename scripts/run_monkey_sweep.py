#!/usr/bin/env python3
"""The monkey: turbo equalization over 8.8 ms delay spread at low SNR.

design.md §4.3 states the project's core problem ("the monkey"): *an iterative
soft-decision joint equalizer/decoder that holds a usable link at SNRs
approaching −20 dB, over 8+ ms delay spread, without OFDM's subcarrier-outage
failure mode.* This is that experiment.

It sweeps SNR @ 4 kHz downward for the spread-mode turbo link
(`modem/turbo_link.py`, `spread_factor`) over an 8.8 ms two-ray channel (PACTOR-4's
stated equalization limit) on a stable (0.1 Hz) path, for several spreading
factors R, and reports the message BER — i.e. how low in SNR the single-carrier
turbo equalizer holds a link over 8.8 ms of multipath.

Headline finding (see docs/archive/phase2_gate_memo.md): the equalizer resolves 8.8 ms
delay spread down to ≈ −3 dB SNR@4kHz, and the breakpoint **saturates** with more
spreading — because more spreading lowers the per-chip SNR, making the ~26-tap
channel *harder* to estimate, cancelling the coding gain. Deep delay spread AND
deep SNR at once is bounded by channel-estimation information theory, not the
equalizer. (−20 dB is reachable at *short* delay spread; see
docs/archive/robust_mode_analysis.md.)

Runs at symbol/chip rate (not the RRC chain); SNR@4kHz uses chip_rate/4000 = 0.6.

Usage:
    python scripts/run_monkey_sweep.py [--blocks N] [--spreads 1 4 8]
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

from channel_sim.awgn import add_snr4k_noise, tx_power
from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.turbo_link import TurboLink, TurboLinkConfig

SYMBOL_RATE = 2400.0
# (The Es/N0 <-> SNR@4k offset that used to live here is now inside
# channel_sim.awgn.snr4k_noise_var -- one implementation of the convention, P1 E3.)
DELAY_S = 8.8e-3


def _prof(dop):
    return ChannelProfile("p88", (WattersonTap(0.0, 0.0, dop),
                                   WattersonTap(DELAY_S, 0.0, dop)))


# The local `_sigma2` this script used to carry (S*(chip/ref)/10^(snr/10)) had the
# density reading right; it is now `channel_sim.awgn.snr4k_noise_var(..., band="complex")`
# so the convention has one implementation (review 2026-09-05 R3).


def sweep(code, il, dec, R, grid_snr4k, dop, n_blocks, rng):
    cfg = TurboLinkConfig(
        n_taps=26, half_window=24, pilot_len=56, data_block=64,
        preamble_len=400, n_turbo=6, eq_block=24, spread_factor=R,
        # Coherence-sized DD integration window + sparse tap-thresholding: the
        # two levers that reclaim ~9 dB of the estimation loss over 8.8 ms (a
        # 2-ray channel is ~sparse in delay; a 0.1 Hz path is static over the
        # frame, so integrate the whole frame). See docs/archive/phase2_gate_memo.md.
        dd_window=1500, dd_tap_threshold=0.12,
    )
    link = TurboLink(code, il, dec, cfg)
    P = _prof(dop)
    out = []
    for snr4k in grid_snr4k:
        errs = 0
        for _ in range(n_blocks):
            m = rng.integers(0, 2, code.k)
            stream, meta = link.modulate(m)
            # SNR reference = the TRANSMIT power, measured before the channel
            # (review 2026-09-05 R3): referencing the FADED power renormalises every
            # frame to its own fade and divides the flat-fading outage out of the
            # curve -- 7.6 dB at FER 0.05 (rung 3, `good`, 2400 sps, N=200).
            p_tx = tx_power(stream)
            faded = WattersonChannel(P, fs=SYMBOL_RATE, rng=rng).apply(stream)
            y, s2 = add_snr4k_noise(faded, p_tx, snr4k, SYMBOL_RATE, rng)
            res = link.demodulate(y, meta, noise_var=s2, true_message=m)
            errs += int(np.sum(res.message_bits != m))
        out.append(errs / (n_blocks * code.k))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blocks", type=int, default=3)
    ap.add_argument("--spreads", nargs="*", type=int, default=[1, 4, 8])
    ap.add_argument("--doppler", type=float, default=0.1)
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    args.outdir.mkdir(parents=True, exist_ok=True)
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    rng = np.random.default_rng(7)

    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)
    grid = np.array([-6.0, -9.0, -12.0, -15.0, -18.0])

    summary = {"channel": "8.8 ms 2-ray", "doppler_hz": args.doppler,
               "evidence": "sim", "snr_convention": "transmit_power",
               "snr4khz_db": grid.tolist(), "blocks_per_point": args.blocks, "ber": {}}
    fig, ax = plt.subplots(figsize=(7.5, 5))
    print(f"The monkey: 8.8 ms delay spread, {args.doppler} Hz, {args.blocks} blocks/pt")
    for R in args.spreads:
        ber = sweep(code, il, dec, R, grid, args.doppler, args.blocks, rng)
        summary["ber"][str(R)] = ber
        print(f"  R={R:2d}: " + "  ".join(f"{s:+.0f}dB={b:.2e}" for s, b in zip(grid, ber)))
        y = np.array(ber, float).copy()
        y[y <= 0] = 3e-5
        ax.semilogy(grid, y, "-o", label=f"R={R}", markersize=5)

    ax.set_xlabel("SNR @ 4 kHz (dB)")
    ax.set_ylabel("message BER")
    ax.set_title("The monkey — turbo eq over 8.8 ms delay spread vs SNR@4kHz\n"
                 "(breakpoint saturates ≈ −3 dB: long-channel estimation limit)")
    ax.grid(True, which="both", alpha=0.3)
    ax.set_ylim(bottom=1e-5)
    ax.invert_xaxis()  # lower SNR to the right = harder
    ax.legend(title="spread factor")
    fig.tight_layout()
    fig.savefig(args.outdir / "monkey_88ms.png", dpi=120)
    plt.close(fig)
    (args.outdir / "monkey_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\nPlot + summary written to {args.outdir}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
