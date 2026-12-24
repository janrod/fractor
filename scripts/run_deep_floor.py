#!/usr/bin/env python3
"""Deep floor — how far *below* −20 dB the floor mode reaches on fast fading.

The throughput ladder (`run_floor_throughput_ladder.py`) trades rate *up* above
−20 dB. This script goes the other way: trade rate *down* below 1.5 bps (more
interleaved repetition = more time diversity over independent 10 Hz-flutter fades)
and measure how deep the error-free floor goes. This is the "beat PACTOR-4" axis —
PACTOR-4 quotes −20 dB; the non-coherent floor mode goes well past it at fractional
bit rates, into JT65/WSPR territory.

Measured (flutter 10 Hz / 8.8 ms 2-ray, full-log BICM BFSK, error-free floor):

    info rate   R    error-free floor
    1.50 bps    4    -21 dB
    0.75 bps    8    -23 dB
    0.375 bps  16    -25 dB
    0.19 bps   32    -26 dB   (-27 dB ARQ-grade)

≈ 2 dB deeper per rate-halving, saturating toward ≈ -26/-27 dB for BFSK +
LDPC-1/2 + repetition (the fading diversity stops adding independent fades once the
burst is fully decorrelated, and the base code's AWGN sensitivity dominates). Going
deeper (toward WSPR's -28) wants a stronger base code or 4-FSK diversity.

Sample rate. The error-free floor is bandwidth-referenced ("dB @ 4 kHz") and so is
**fs-invariant** — verified: BFSK R=4 gives the -21 dB floor identically at
fs = 2000/4000/8000. The high-R rungs make very long bursts, so this script defaults
to fs = 2000 (5x fewer samples than the 8 kHz chain) purely for speed; the floor it
reports matches the full-rate chain (confirmed at R=16, -25 dB).

Usage:
    python scripts/run_deep_floor.py [--fs 2000] [--Rs 4 8 16 32]
        [--snrs -21 -23 -25 -27] [--frames 15]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from channel_sim.awgn import tx_power
from scripts._sweep import (EXIT_OK, EXIT_VACUOUS, VacuousSweep, assert_any_varies, assert_varies,
                            write_result)
from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.fsk_floor import NoncoherentFSK

DELAY_S = 8.8e-3


def _prof(dop: float) -> ChannelProfile:
    return ChannelProfile("p88", (WattersonTap(0.0, 0.0, dop),
                                   WattersonTap(DELAY_S, 0.0, dop)))


def _fer(fsk, code, dec, R, snr4k_db, frames, seed0, dop=10.0):
    fe = 0
    for f in range(frames):
        rng = np.random.default_rng(seed0 + f)
        m = rng.integers(0, 2, code.k)
        rep = np.repeat(code.encode(m).astype(int), R)
        il = Interleaver(rep.size, seed=99)
        tx = il.interleave(rep)
        x = fsk.modulate(tx)
        # `sp` is the TRANSMIT power (review 2026-09-05 R3): taken from the
        # modulator's output, before the fade. Taking it from `faded` renormalises
        # every frame to its own fade and deletes the outage the floor mode's time
        # diversity exists to survive.
        sp = tx_power(x)
        faded = WattersonChannel(_prof(dop), fs=fsk.fs, rng=rng).apply(x)
        nv = fsk.noise_var_for_snr4k(snr4k_db, sp)
        y = faded + np.sqrt(nv / 2) * (
            rng.standard_normal(faded.size) + 1j * rng.standard_normal(faded.size)
        )
        llr = il.deinterleave(fsk.demodulate_llr(y, tx.size, nv, soft="full"))
        out = dec.decode(llr.reshape(code.n, R).sum(axis=1))
        mb = np.asarray(code.message_bits(out.bits)).astype(int)
        fe += int(np.sum(mb != m) > 0)
    return fe


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fs", type=float, default=2000.0)
    ap.add_argument("--f0", type=float, default=300.0)
    ap.add_argument("--tone-spacing", type=float, default=48.0)
    ap.add_argument("--Rs", type=int, nargs="+", default=[4, 8, 16, 32])
    ap.add_argument("--snrs", type=float, nargs="+", default=[-21, -23, -25, -27])
    ap.add_argument("--frames", type=int, default=15)
    ap.add_argument("--out", default="results/deep_floor.json",
                    help="artefact path; '' to skip writing one")
    args = ap.parse_args(argv)

    code = LDPCCode.from_802_11n("1/2")
    dec = BPDecoder(code.H, max_iter=50, alpha=0.8, method="sumproduct")
    fsk = NoncoherentFSK(baud=12.0, fs=args.fs, f0=args.f0,
                         tone_spacing=args.tone_spacing, m=2)
    print(f"Deep floor | BFSK baud={fsk.effective_baud:.1f} | fs={args.fs:.0f} | "
          f"full-log | 10 Hz flutter / 8.8 ms | {args.frames} frames/pt")
    print(f"{'rate':>9} {'R':>3}  " + "  ".join(f"{s:>6.0f}" for s in args.snrs)
          + "   (SNR@4kHz, FER)")
    print("-" * (16 + 8 * len(args.snrs)))
    rows = []
    for R in args.Rs:
        ibps = fsk.effective_baud / (2 * R)
        row = [_fer(fsk, code, dec, R, s, args.frames, 4000) for s in args.snrs]
        print(f"{ibps:>7.3f}b {R:>3}  "
              + "  ".join(f"{e / args.frames:>6.2f}" for e in row))
        rows.extend({"R": R, "info_bps": ibps, "snr4k_db": s,
                     "fer": e / args.frames, "frames": args.frames}
                    for s, e in zip(args.snrs, row))

    # Non-vacuity (review R5): FER columns identical down the SNR axis for EVERY
    # repetition factor means the knob is not reaching the DUT. One flat R beside a
    # varying one is a floor outside the swept range -- reported, not fatal.
    try:
        flat = assert_any_varies("snr4k_db", {
            f"R={R}": [r["fer"] for r in rows if r["R"] == R] for R in args.Rs})
    except VacuousSweep as exc:
        print(f"VACUOUS: {exc}")
        return EXIT_VACUOUS
    for name in flat:
        print(f"NOTE: {name} is flat across the swept range -- its floor was not located; "
              f"extend --snrs to bracket it.")

    if args.out:
        write_result(args.out, {
            "task": "deep non-coherent floor: FER vs SNR@4k by repetition factor",
            "snr_convention": "transmit_power",
            "operating_point": {
                "m": 2, "baud": fsk.effective_baud, "fs": args.fs, "f0": args.f0,
                "tone_spacing": args.tone_spacing, "code": "802.11n rate-1/2",
                "decoder": "sumproduct/50", "soft": "full",
                "channel_note": "10 Hz flutter / 8.8 ms 2-ray",
                "frames_per_point": args.frames,
            },
            "axes": {"R": list(args.Rs), "snr4k_db": list(args.snrs)},
            "rows": rows,
            "vacuity": {"checked_axes": ["snr4k_db"], "pass": True},
        }, evidence="sim")
        print(f"wrote {args.out}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
