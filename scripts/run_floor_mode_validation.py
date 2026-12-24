#!/usr/bin/env python3
"""Non-coherent FSK floor mode — SNR@4kHz breakpoint on AWGN / stable / flutter.

Validates the PHY rethink (docs/archive/floor_mode_rethink.md): the non-coherent
narrowband floor mode (`modem/fsk_floor.py`) escapes the coherent turbo loop's
fast-fading CSI-bootstrap wall. It reaches ≈ −20 dB @ 4 kHz on AWGN, ≈ −18 dB on
a stable path, and ≈ −16 to −17 dB on 10 Hz flutter — where the coherent turbo
link stalls at ~−6 dB. Flutter stops being special: the fading floors are within
a couple dB of AWGN, not ~13 dB worse.

Usage:
    python scripts/run_floor_mode_validation.py [--baud 12] [--blocks 3]
        [--snrs -16 -18 -20 -22]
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


def _ber(fsk, code, dec, snr4k_db, channel, n_blocks, rng, repeat=1, soft="maxlog"):
    """Floor-mode BER. Each coded bit is sent ``repeat`` times, interleaved across
    the whole burst (time diversity over independent flutter fades) and the copies'
    LLRs are combined — the lower effective rate that carries the floor to −20 dB.
    """
    errs = 0
    for _ in range(n_blocks):
        m = rng.integers(0, 2, code.k)
        cw = code.encode(m).astype(int)
        rep = np.repeat(cw, repeat)
        il = Interleaver(rep.size, seed=99)
        tx = il.interleave(rep)
        x = fsk.modulate(tx)
        # `sp` is the TRANSMIT power (review 2026-09-05 R3): taken from the
        # modulator's output, before the fade. Taking it from `faded` renormalises
        # every frame to its own fade and deletes the outage the floor mode's time
        # diversity exists to survive.
        sp = tx_power(x)
        if channel == "awgn":
            faded = x.copy()
        else:
            faded = WattersonChannel(_prof(float(channel)), fs=fsk.fs, rng=rng).apply(x)
        nv = fsk.noise_var_for_snr4k(snr4k_db, sp)
        y = faded + np.sqrt(nv / 2) * (
            rng.standard_normal(x.size) + 1j * rng.standard_normal(x.size)
        )
        llr_tx = fsk.demodulate_llr(y, tx.size, nv, soft=soft)
        llr = il.deinterleave(llr_tx).reshape(code.n, repeat).sum(axis=1)
        out = dec.decode(llr)
        mb = np.asarray(code.message_bits(out.bits)).astype(int)
        errs += int(np.sum(mb != m))
    return errs / (n_blocks * code.k)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--baud", type=float, default=12.0)
    ap.add_argument("--m", type=int, default=2,
                    help="FSK order (2/4/8/16/32/64). 8 = FT8-style, 64 = JT65-style. "
                         "Use --soft full for M >= 16 (see below).")
    ap.add_argument("--repeat", type=int, default=4,
                    help="repetition factor (eff rate 1/(2*repeat)); with M=2 baud=12, "
                         "4 reaches −20 dB on flutter (~1.5 bps). M=8 baud=12 repeat=6 "
                         "reaches −20 dB error-free at ~3 bps (baud 12 beats baud 24 here: "
                         "per-symbol processing gain outweighs Doppler smear — see "
                         "docs/archive/floor_mode_rethink.md).")
    ap.add_argument("--method", choices=["minsum", "sumproduct"], default="sumproduct")
    ap.add_argument("--soft", choices=["maxlog", "full"], default="maxlog",
                    help="BICM soft demod: 'full' (log-sum-exp) is the correct "
                         "non-coherent metric and matters for M >= 16 (avoids the "
                         "max-over-noise-bins penalty); 'maxlog' is fine for M <= 8.")
    ap.add_argument("--f0", type=float, default=1200.0)
    ap.add_argument("--tone-spacing", type=float, default=400.0)
    ap.add_argument("--blocks", type=int, default=4)
    ap.add_argument("--snrs", type=float, nargs="+", default=[-16.0, -18.0, -20.0, -22.0])
    ap.add_argument("--out", default="results/floor_mode_validation.json",
                    help="artefact path; '' to skip writing one")
    args = ap.parse_args(argv)

    code = LDPCCode.from_802_11n("1/2")
    dec = BPDecoder(code.H, max_iter=50, alpha=0.8, method=args.method)
    fsk = NoncoherentFSK(baud=args.baud, fs=8000.0, f0=args.f0,
                         tone_spacing=args.tone_spacing, m=args.m)
    info_bps = fsk.effective_baud * fsk.bits_per_symbol / (2 * args.repeat)

    channels = [("AWGN", "awgn"), ("stable 0.1 Hz", "0.1"), ("flutter 10 Hz", "10.0")]
    print(f"Non-coherent {args.m}-FSK floor mode | baud={fsk.effective_baud:.1f} | "
          f"repeat={args.repeat} | {args.method} | {args.soft} | ~{info_bps:.1f} info bps | "
          f"8.8 ms 2-ray | 802.11n rate-1/2 LDPC | {args.blocks} blocks/pt")
    print(f"{'channel':>14}  " + "  ".join(f"{s:>7.0f}" for s in args.snrs)
          + "   (SNR@4kHz, dB)")
    print("-" * (16 + 9 * len(args.snrs)))
    rng = np.random.default_rng(7)
    rows = []
    for label, ch in channels:
        row = [_ber(fsk, code, dec, s, ch, args.blocks, rng, repeat=args.repeat,
                    soft=args.soft)
               for s in args.snrs]
        print(f"{label:>14}  " + "  ".join(f"{b:>7.1e}" for b in row))
        rows.extend({"channel": label, "snr4k_db": s, "ber": b,
                     "blocks": args.blocks} for s, b in zip(args.snrs, row))

    # Non-vacuity (review R5): a BER table that is identical across the SNR axis on
    # EVERY channel has not measured a breakpoint, it has measured that the knob is
    # not reaching the DUT. Table-wise, not per row: an all-zero AWGN row beside a
    # varying flutter row is a floor below the swept range, not a wiring fault.
    try:
        flat = assert_any_varies("snr4k_db", {
            label: [r["ber"] for r in rows if r["channel"] == label]
            for label, _ch in channels})
    except VacuousSweep as exc:
        print(f"VACUOUS: {exc}")
        return EXIT_VACUOUS
    for label in flat:
        print(f"NOTE: {label} is flat across the swept range -- the floor was not reached; "
              f"extend --snrs downward to locate it.")

    if args.out:
        write_result(args.out, {
            "task": "floor-mode SNR@4k breakpoint on AWGN / stable / flutter",
            "snr_convention": "transmit_power",
            "operating_point": {
                "m": args.m, "baud": fsk.effective_baud, "repeat": args.repeat,
                "fs": fsk.fs, "code": "802.11n rate-1/2", "decoder": args.method,
                "soft": args.soft, "channel_note": "8.8 ms 2-ray",
                "blocks_per_point": args.blocks, "info_bps": info_bps,
            },
            "axes": {"channel": [c[0] for c in channels], "snr4k_db": list(args.snrs)},
            "rows": rows,
            "vacuity": {"checked_axes": ["snr4k_db"], "pass": True},
        }, evidence="sim")
        print(f"wrote {args.out}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
