#!/usr/bin/env python3
"""FSK floor mode through the real passband audio chain — does the floor survive?

Runs the non-coherent floor mode over :class:`modem.fsk_passband.FSKPassband`:
real SSB-passband audio + an audio-rate Watterson channel + real AWGN calibrated
to a target SNR @ 4 kHz, then the real-audio energy demod + LDPC. Confirms the
deep-SNR floor is preserved end-to-end on *real audio* (the point of the passband
step) and that the injected SNR reads back through :func:`modem.snr.estimate_snr4k_db`
at a usable SNR (the gap method can't see the −20 dB burst — it's below the noise —
so that cross-check is done at a higher SNR).

The floor is fs-invariant (docs/archive/floor_mode_rethink.md), so the sweep runs at a
moderate audio rate for speed; ``--audio-fs 48000`` confirms the sound-card rate.

Usage:
    python scripts/run_fsk_passband_validation.py [--audio-fs 12000] [--m 8]
        [--baud 12] [--repeat 6] [--blocks 6] [--snrs -18 -19 -20 -21]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.fsk_floor import NoncoherentFSK
from modem.fsk_passband import FSKPassband
from modem.snr import estimate_snr4k_db

DELAY_S = 8.8e-3


def _prof(dop: float) -> ChannelProfile:
    return ChannelProfile("p88", (WattersonTap(0.0, 0.0, dop),
                                   WattersonTap(DELAY_S, 0.0, dop)))


def _ber(pb, code, dec, snr4k_db, channel, n_blocks, rng, repeat, soft):
    """Message-BER through the real-audio chain. Known symbol timing (frame start
    at sample 0); real AWGN calibrated to ``snr4k_db`` on the faded audio.

    The HF multipath is applied to the *analytic* tone stream (the validated
    complex-baseband channel), then ``√2·Re(·)`` gives the received real audio —
    the standard narrowband ``passband = Re(analytic·carrier)`` equivalence. For
    AWGN this reduces exactly to :meth:`FSKPassband.to_audio`. The demod then runs
    on the real audio, exercising the real/complex passband bookkeeping.
    """
    fsk = pb.fsk
    errs = 0
    for _ in range(n_blocks):
        m = rng.integers(0, 2, code.k)
        rep = np.repeat(code.encode(m).astype(int), repeat)
        il = Interleaver(rep.size, seed=99)
        tx = il.interleave(rep)
        x = fsk.modulate(tx)  # analytic unit-power tones
        if channel == "awgn":
            faded_c = x
        else:
            faded_c = WattersonChannel(_prof(float(channel)), fs=fsk.fs, rng=rng).apply(x)
        faded = np.sqrt(2.0) * faded_c.real  # received real passband audio
        s = float(np.mean(faded ** 2))
        nv = pb.noise_var_for_snr4k(snr4k_db, s)  # real-audio noise variance
        y = faded + np.sqrt(nv) * rng.standard_normal(faded.size)
        llr_tx = pb.from_audio(y, tx.size, nv, soft=soft)
        llr = il.deinterleave(llr_tx).reshape(code.n, repeat).sum(axis=1)
        out = dec.decode(llr)
        mb = np.asarray(code.message_bits(out.bits)).astype(int)
        errs += int(np.sum(mb != m))
    return errs / (n_blocks * code.k)


def _snr_readback(pb, code, snr4k_db, rng, repeat):
    """Cross-check: inject noise for ``snr4k_db`` on an AWGN recording with a
    leading silence gap, measure it back with the gap method."""
    m = rng.integers(0, 2, code.k)
    tx = Interleaver(code.n * repeat, seed=99).interleave(
        np.repeat(code.encode(m).astype(int), repeat)
    )
    audio = pb.to_audio(tx)
    s = float(np.mean(audio ** 2))
    nv = pb.noise_var_for_snr4k(snr4k_db, s)
    gap = int(round(pb.audio_fs))  # 1 s of leading silence
    rec = np.concatenate([np.zeros(gap), audio]) + np.sqrt(nv) * rng.standard_normal(
        gap + audio.size
    )
    return estimate_snr4k_db(
        rec, slice(gap // 10, gap - gap // 10),
        slice(gap + pb.sps, gap + audio.size - pb.sps), pb.audio_fs
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--audio-fs", type=float, default=12000.0)
    ap.add_argument("--m", type=int, default=8)
    ap.add_argument("--baud", type=float, default=12.0)
    ap.add_argument("--repeat", type=int, default=6)
    ap.add_argument("--f0", type=float, default=700.0)
    ap.add_argument("--tone-spacing", type=float, default=48.0)
    ap.add_argument("--soft", choices=["maxlog", "full"], default="full")
    ap.add_argument("--blocks", type=int, default=6)
    ap.add_argument("--snrs", type=float, nargs="+", default=[-18.0, -19.0, -20.0, -21.0])
    args = ap.parse_args(argv)

    code = LDPCCode.from_802_11n("1/2")
    dec = BPDecoder(code.H, max_iter=50, alpha=0.8, method="sumproduct")
    fsk = NoncoherentFSK(baud=args.baud, fs=args.audio_fs, f0=args.f0,
                         tone_spacing=args.tone_spacing, m=args.m)
    pb = FSKPassband(fsk)
    info_bps = fsk.effective_baud * fsk.bits_per_symbol / (2 * args.repeat)

    print(f"FSK floor over REAL passband audio | {args.m}-FSK baud={fsk.effective_baud:.1f} "
          f"| audio_fs={args.audio_fs:.0f} | tones {pb.occupied_bw_hz()[0]:.0f}"
          f"-{pb.occupied_bw_hz()[1]:.0f} Hz | R={args.repeat} | {args.soft} "
          f"| ~{info_bps:.1f} info bps | 8.8 ms 2-ray | {args.blocks} blocks/pt")

    # SNR read-back cross-check at a usable SNR (gap method is blind at −20).
    rng = np.random.default_rng(1)
    for t in (0.0, 6.0):
        meas = _snr_readback(pb, code, t, rng, args.repeat)
        print(f"  SNR read-back: injected {t:+.0f} dB -> measured {meas:+.2f} dB")

    channels = [("AWGN", "awgn"), ("stable 0.1 Hz", "0.1"), ("flutter 10 Hz", "10.0")]
    print(f"{'channel':>14}  " + "  ".join(f"{s:>7.0f}" for s in args.snrs)
          + "   (SNR@4kHz, dB) — message BER")
    print("-" * (16 + 9 * len(args.snrs)))
    rng = np.random.default_rng(7)
    for label, ch in channels:
        row = [_ber(pb, code, dec, s, ch, args.blocks, rng, args.repeat, args.soft)
               for s in args.snrs]
        print(f"{label:>14}  " + "  ".join(f"{b:>7.1e}" for b in row))
    return 0


if __name__ == "__main__":
    sys.exit(main())
