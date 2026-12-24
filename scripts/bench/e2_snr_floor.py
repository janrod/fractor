#!/usr/bin/env python3
"""E2 follow-up: the SSB-chain decode floor vs the sim floor (offline, no radio).

Takes a high-SNR captured E2 frame (`frame.iq`, the TX-500 SSB chain), demods it to modem audio,
then injects calibrated AWGN@4kHz over a sweep and finds the lowest SNR that still decodes CRC-OK.
Runs the SAME sweep on a purely synthetic frame (transmit -> AWGN -> receive) for the sim baseline.
The gap = what the real SSB transmit chain (ALC/compander/filter/codec) costs the waveform.

    python3 e2_snr_floor.py --capture frame.iq              # real chain + sim baseline
    python3 e2_snr_floor.py --sim-only                      # just the sim baseline
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fec.bp_decoder import BPDecoder  # noqa: E402
from fec.interleaver import Interleaver  # noqa: E402
from fec.ldpc import LDPCCode  # noqa: E402
from modem.otalink import OTALink, OTALinkConfig  # noqa: E402
from modem.passband import PassbandModem  # noqa: E402
from modem.turbo_link import TurboLink, TurboLinkConfig  # noqa: E402
from arq.frame import Frame, FrameType  # noqa: E402
from radio.sdr_rx import coarse_tune_hz, read_iq, sdr_iq_to_audio  # noqa: E402

AFS = 48000.0
PAYLOAD = b"CQ DE FRACTOR E2"


def _ota():
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
    ota = OTALink(TurboLink(code, il, dec, TurboLinkConfig(n_taps=2, n_turbo=8, auto_taps=True)),
                  PassbandModem(), OTALinkConfig(ls=16, m=16))
    return ota, code


def _inject(audio, sig_pow, snr4k_db, rng):
    """Add AWGN for a target SNR in a 4 kHz noise bandwidth (the project's SNR@4k convention)."""
    n0 = sig_pow / 10 ** (snr4k_db / 10) * (AFS / 2) / 4000.0
    return audio + np.sqrt(n0) * rng.standard_normal(audio.size)


def _sweep(clean, sig_pow, ota, meta, want_payload, snrs, trials=8):
    """Decode `clean`+AWGN over `trials` noise seeds per target SNR; return (target, decode_frac)."""
    out = []
    for i, s in enumerate(snrs):
        ok = 0
        for t in range(trials):
            rng = np.random.default_rng(1000 + i * 97 + t)
            res, _info = ota.receive(_inject(clean, sig_pow, s, rng), meta)
            g = Frame.from_bits(res.message_bits)
            if g is not None and (want_payload is None or g.payload == want_payload):
                ok += 1
        out.append((s, ok / trials))
    return out


def _threshold(rows):
    """Lowest SNR with >=50% decode (and no all-fail above it)."""
    good = [s for s, frac in rows if frac >= 0.5]
    return min(good) if good else None


def _print(label, rows, trials):
    print(f"\n{label}  ({trials} trials/pt):")
    print("  target dB : " + " ".join(f"{s:+5.0f}" for s, _f in rows))
    print("  decode %  : " + " ".join(f"{int(round(f*100)):4d}%" for _s, f in rows))
    th = _threshold(rows)
    print(f"  floor (lowest SNR@4k with >=50% decode): {th:+.0f} dB" if th is not None
          else "  floor: never decoded in this range")
    return th


def sim_frame(ota, code):
    msg = Frame(type=FrameType.DATA, seq=1, payload=PAYLOAD).to_bits(code.k)
    audio, meta = ota.transmit(msg)
    audio = np.concatenate([np.zeros(2000), np.asarray(audio, float), np.zeros(2000)])
    return audio, meta


def real_frame(path, fmt, sdr_fs, ota):
    iq = read_iq(path, fmt)
    tune = coarse_tune_hz(iq, sdr_fs)
    audio = sdr_iq_to_audio(iq, sdr_fs, AFS, tune_hz=tune, usb=True)
    # crop to the strongest ~2.5 s window (one frame) so injected noise sets the SNR, not silence
    w = int(2.5 * AFS)
    if audio.size > w:
        step = int(0.25 * AFS)
        pw = [np.mean(audio[i:i + w] ** 2) for i in range(0, audio.size - w, step)]
        i0 = int(np.argmax(pw)) * step
        audio = audio[i0:i0 + w]
    return audio


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--capture", help="captured E2 frame IQ (high SNR)")
    ap.add_argument("--fmt", default="cf32", choices=["cf32", "cs16", "cu8"])
    ap.add_argument("--sdr-fs", type=float, default=192000.0)
    ap.add_argument("--sim-only", action="store_true")
    ap.add_argument("--snrs", default="2,0,-1,-2,-3,-4,-5,-6,-7", help="target SNR@4k sweep (dB, csv)")
    ap.add_argument("--trials", type=int, default=8, help="noise seeds per SNR point")
    args = ap.parse_args(argv)
    snrs = [float(x) for x in args.snrs.split(",")]
    ota, code = _ota()

    a_sim, meta = sim_frame(ota, code)
    sig_sim = np.mean(a_sim[a_sim != 0] ** 2)
    th_sim = _print("SIM baseline (synthetic frame + AWGN)",
                    _sweep(a_sim, sig_sim, ota, meta, PAYLOAD, snrs, args.trials), args.trials)

    if args.capture and not args.sim_only:
        a_real = real_frame(args.capture, args.fmt, args.sdr_fs, ota)
        sig_real = np.mean(a_real ** 2)
        th_real = _print(f"REAL SSB chain ({Path(args.capture).name} + AWGN)",
                         _sweep(a_real, sig_real, ota, meta, PAYLOAD, snrs, args.trials), args.trials)
        if th_sim is not None and th_real is not None:
            print(f"\n=== SSB-chain penalty: {th_real - th_sim:+.0f} dB "
                  f"(real floor {th_real:+.0f} vs sim {th_sim:+.0f} dB SNR@4k) ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
