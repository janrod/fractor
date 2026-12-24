#!/usr/bin/env python3
"""Floor-mode throughput ladder — max error-free info rate vs SNR@4kHz on flutter.

The non-coherent FSK floor mode (`modem/fsk_floor.py`) is not a single operating
point but a **rate-adaptive family**: trading code rate (repetition R) and FSK
order M moves the error-free floor up or down in SNR. This script measures the
frame-error rate (FER) over 10 Hz flutter / 8.8 ms delay for a ladder of
(M, R) configs at a fixed info rate each, so the modem/controller can pick the
highest rate that still closes at the measured SNR.

Measured ladder (30-frame FER, full-log BICM, docs/archive/floor_mode_rethink.md):

    SNR@4kHz   max error-free rate   config
    -18 dB     6.0 bps               16-FSK, R=4
    -19 dB     ~4.5-4.8 bps          8/16-FSK, R=4/5
    -20 dB     3.0 bps               8-FSK,  R=6
    -21 dB     1.5 bps               BFSK,   R=4

i.e. ~1.5 bps per dB near the -20 dB floor. 6 bps at -20 dB is out of reach for
this architecture (M-FSK + LDPC-1/2 + repetition); the M-ladder is non-monotonic
(the max-log BICM noise-bin penalty overtakes M-ary efficiency past M=16, which
is why the demod uses the exact log-sum-exp metric here).

Usage:
    python scripts/run_floor_throughput_ladder.py [--frames 30]
        [--snrs -16 -17 -18 -19 -20]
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


def _fer(fsk, code, dec, repeat, snr4k_db, frames, seed0, dop=10.0):
    """Frame-error rate for one (config, SNR): coded bits repeated ``repeat`` times,
    interleaved across the burst (time diversity over independent fades), full-log
    BICM demod, LLRs combined, LDPC-decoded. A frame errors if any info bit is wrong.
    """
    fe = 0
    for f in range(frames):
        rng = np.random.default_rng(seed0 + f)
        m = rng.integers(0, 2, code.k)
        rep = np.repeat(code.encode(m).astype(int), repeat)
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
        out = dec.decode(llr.reshape(code.n, repeat).sum(axis=1))
        mb = np.asarray(code.message_bits(out.bits)).astype(int)
        fe += int(np.sum(mb != m) > 0)
    return fe


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--frames", type=int, default=30)
    ap.add_argument("--snrs", type=float, nargs="+", default=[-16, -17, -18, -19, -20])
    ap.add_argument("--out", default="results/floor_throughput_ladder.json",
                    help="artefact path; '' to skip writing one")
    args = ap.parse_args(argv)

    code = LDPCCode.from_802_11n("1/2")
    dec = BPDecoder(code.H, max_iter=50, alpha=0.8, method="sumproduct")
    sps = round(8000 / 12)
    ebaud = 8000 / sps

    def mk(m):
        spacing = 4 * ebaud
        while 700 + (m - 1) * spacing > 2650:  # keep tones inside the SSB channel
            spacing -= ebaud
        return NoncoherentFSK(baud=12.0, fs=8000.0, f0=700.0, tone_spacing=spacing, m=m)

    # (M, R) rungs, each a fixed info rate = ebaud*log2(M)/(2R)
    rungs = [(16, 4), (16, 5), (8, 4), (16, 6), (8, 6)]
    print(f"Floor-mode throughput ladder | 10 Hz flutter / 8.8 ms | full-log BICM | "
          f"{args.frames} frames/pt")
    print(f"{'rate':>8} {'config':>14}  "
          + "  ".join(f"{s:>6.0f}" for s in args.snrs) + "   (SNR@4kHz, FER)")
    print("-" * (26 + 8 * len(args.snrs)))
    rows = []
    for M, R in rungs:
        fsk = mk(M)
        ibps = ebaud * int(np.log2(M)) / (2 * R)
        row = [_fer(fsk, code, dec, R, s, args.frames, 4000) for s in args.snrs]
        print(f"{ibps:>6.1f}b {M:>2}-FSK R={R:<2}  "
              + "  ".join(f"{e / args.frames:>6.2f}" for e in row))
        rows.extend({"m": M, "R": R, "info_bps": ibps, "snr4k_db": s,
                     "fer": e / args.frames, "frames": args.frames}
                    for s, e in zip(args.snrs, row))

    # Non-vacuity (review R5): if EVERY (M,R) row is flat the SNR axis never reached
    # the DUT and every rate comparison drawn from it is a comparison of nothing. A
    # single flat row beside varying ones is a rung whose floor lies outside the
    # swept range -- reported, not fatal.
    try:
        flat = assert_any_varies("snr4k_db", {
            f"{M}-FSK R={R}": [r["fer"] for r in rows if r["m"] == M and r["R"] == R]
            for M, R in rungs})
    except VacuousSweep as exc:
        print(f"VACUOUS: {exc}")
        return EXIT_VACUOUS
    for name in flat:
        print(f"NOTE: {name} is flat across the swept range -- its floor was not located.")

    if args.out:
        write_result(args.out, {
            "task": "floor-mode throughput ladder: FER vs SNR@4k per (M, R) rung",
            "snr_convention": "transmit_power",
            "operating_point": {
                "baud": ebaud, "fs": 8000.0, "f0": 700.0,
                "code": "802.11n rate-1/2", "decoder": "sumproduct/50",
                "soft": "full", "channel_note": "10 Hz flutter / 8.8 ms 2-ray",
                "frames_per_point": args.frames,
            },
            "axes": {"rung": [f"{M}-FSK R={R}" for M, R in rungs],
                     "snr4k_db": list(args.snrs)},
            "rows": rows,
            "vacuity": {"checked_axes": ["snr4k_db"], "pass": True},
        }, evidence="sim")
        print(f"wrote {args.out}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
