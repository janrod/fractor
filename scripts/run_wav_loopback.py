#!/usr/bin/env python3
"""WAV loopback — the software-to-hardware bridge, end to end on real audio files.

Encodes a message to a **tx.wav** (exactly what a rig-control daemon would play to
key the radio), passes it through a simulated HF channel to an **rx.wav** (what the
far radio's sound card records), and decodes it back — the whole
:class:`~radio.tnc.Tnc` path with real 16-bit PCM files in the middle. This is the
sound-card loopback you run before touching RF: it exercises framing, passband
audio, acquisition (CFO/timing), clock tracking, SNR-from-gap, and the LDPC/turbo
decode together, and it leaves two WAVs on disk you can inspect or actually play
between two radios.

Usage:
    python scripts/run_wav_loopback.py [--cfo 30] [--echo-ms 1.0] [--snr4k 8]
        [--clock-ppm 0] [--outdir results/wav_loopback]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from radio.tnc import Tnc, make_hf_channel
from radio.wav import read_wav, write_wav


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cfo", type=float, default=30.0, help="carrier freq offset, Hz")
    ap.add_argument("--echo-ms", type=float, default=1.0, help="2-ray echo delay, ms")
    ap.add_argument("--echo-gain", type=float, default=0.5)
    ap.add_argument("--snr4k", type=float, default=8.0, help="SNR @ 4 kHz, dB")
    ap.add_argument("--clock-ppm", type=float, default=0.0, help="RX/TX clock offset")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--outdir", type=Path, default=Path("results/wav_loopback"))
    args = ap.parse_args(argv)

    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
    turbo = TurboLink(code, il, dec, TurboLinkConfig(n_taps=8, n_turbo=8))
    tnc = Tnc(OTALink(turbo, PassbandModem(), OTALinkConfig(ls=16, m=16)))

    rng = np.random.default_rng(args.seed)
    msg = rng.integers(0, 2, code.k)

    args.outdir.mkdir(parents=True, exist_ok=True)
    tx_path = args.outdir / "tx.wav"
    rx_path = args.outdir / "rx.wav"

    # TX: message -> keyed audio -> tx.wav (what the radio plays).
    meta = tnc.to_wav(tx_path, msg)
    tx_audio, fs = read_wav(tx_path)

    # Channel: tx.wav -> HF impairments -> rx.wav (what the far radio records).
    channel = make_hf_channel(
        tnc.audio_fs, cfo_hz=args.cfo, echo_ms=args.echo_ms, echo_gain=args.echo_gain,
        clock_ppm=args.clock_ppm, snr4k_db=args.snr4k, seed=args.seed + 100,
    )
    write_wav(rx_path, channel(tx_audio), tnc.audio_fs)

    # RX: rx.wav -> decode.
    res, info = tnc.from_wav(rx_path, meta, true_message=msg)
    ber = float(np.mean(res.message_bits != msg))

    dur = tx_audio.size / fs
    print(f"WAV loopback  |  {code.k} info bits  |  tx.wav {dur:.2f} s @ {fs:.0f} Hz")
    print(f"  channel : CFO {args.cfo:+.0f} Hz, {args.echo_ms:.1f} ms echo "
          f"(gain {args.echo_gain}), {args.clock_ppm:+.0f} ppm, {args.snr4k:+.0f} dB SNR@4k")
    print(f"  files   : {tx_path}  ->  {rx_path}")
    print(f"  acquire : CFO est {info.cfo_hz:+.2f} Hz, clock est {info.clock_ppm:+.1f} ppm, "
          f"SNR@4k est {info.snr4k_db:+.2f} dB")
    print(f"  decode  : converged={res.converged}  message-BER={ber:.1e}  "
          f"{'BIT-EXACT' if ber == 0 else 'ERRORS'}")
    return 0 if res.converged and ber == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
