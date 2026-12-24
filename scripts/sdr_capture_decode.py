#!/usr/bin/env python3
"""Decode a Fractor frame from an SDR IQ capture (RSPdx / AirSpy HF+ / RTL-SDR / HackRF).

The RX front end for a real-radio link where the receiver is an SDR rather than a radio's
audio jack: SDR IQ -> SSB (USB) demod -> modem passband audio -> OTALink/SplitBaudLink decode.
DSP lives in `radio/sdr_rx.py` (unit-tested); this wires it to the modem and to the capture
tools.

    --synth            end-to-end offline check (no hardware): frame -> USB -> SDR IQ -> decode
    --capture FILE     decode a real IQ file  (--fmt cf32|cs16|cu8, --sdr-fs, --tune / --auto-tune)
    --commands         print the rx_sdr/airspy_rx/rtl_sdr capture command lines

Typical bench flow (E2/E3): tune the SDR to the radio's dial (USB), capture a few seconds while
the far end loops a frame, then `--capture rx.iq --auto-tune`.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))

from fec.bp_decoder import BPDecoder  # noqa: E402
from fec.interleaver import Interleaver  # noqa: E402
from fec.ldpc import LDPCCode  # noqa: E402
from modem.otalink import OTALink, OTALinkConfig  # noqa: E402
from modem.passband import PassbandModem  # noqa: E402
from modem.turbo_link import TurboLink, TurboLinkConfig  # noqa: E402
from arq.frame import Frame, FrameType  # noqa: E402
from radio.sdr_rx import coarse_tune_hz, read_iq, read_iq_wav, sdr_iq_to_audio  # noqa: E402

AFS = 48000.0


def _turbo_ota(constellation="bpsk", code_rate="1/2"):
    if constellation in ("bpsk", None):
        code = LDPCCode.from_802_11n("1/2")
        il = Interleaver(code.n, seed=1)
        dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
        link = TurboLink(code, il, dec, TurboLinkConfig(n_taps=2, n_turbo=8, auto_taps=True))
    else:
        from modem.turbo_qam import build_qam_link, QAMTurboConfig, get_code
        link = build_qam_link(QAMTurboConfig(constellation=constellation, code_rate=code_rate))
        code = get_code(code_rate)
    ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=16, m=16))
    return ota, code


def decode_capture(iq, sdr_fs, tune_hz, auto_tune, usb=True, constellation="bpsk",
                   code_rate="1/2", frames=1):
    """Decode a captured SSB burst. ``frames > 1`` walks a whole key-down from ONE acquisition.

    The burst path matters on a real radio in a way it does not in sim: one preamble has to
    serve several frames across a long key-down, through a real crystal filter and a real
    TX/RX clock offset, with timing re-tracked per frame against that frame's own known
    symbols. Every radio result before 2026-08-27 sent a single frame, so this is the first
    way to put that mechanism on a transceiver.
    """
    ota, code = _turbo_ota(constellation, code_rate)
    # meta is deterministic from the framing; the far end must send this same frame geometry.
    msg = Frame(type=FrameType.DATA, seq=1, payload=b"CQ DE FRACTOR").to_bits(code.k)
    _stream, meta = ota.turbo.modulate(msg)
    if auto_tune:
        tune_hz = coarse_tune_hz(iq, sdr_fs)
    audio = sdr_iq_to_audio(iq, sdr_fs, AFS, tune_hz=tune_hz, usb=usb)
    n = max(1, int(frames))
    if n == 1:
        res, info = ota.receive(audio, meta)
        got = [Frame.from_bits(res.message_bits)]
    else:
        results, info = ota.receive_burst(audio, meta, n)
        got = [Frame.from_bits(r.message_bits) if r is not None else None for r in results]
    ok = all(g is not None for g in got)
    print(f"tune {tune_hz:+.0f} Hz  |  {sum(g is not None for g in got)}/{n} CRC-valid  "
          f"|  CFO {info.cfo_hz:+.1f} Hz  SNR {info.snr4k_db:+.1f} dB")
    for i, g in enumerate(got):
        print(f"    frame {i + 1}: {'OK  payload=' + repr(g.payload) if g else 'no CRC-valid frame'}")
    return 0 if ok else 1


def synth():
    from scipy.signal import hilbert, resample_poly
    sdr_fs = 192000.0
    ota, code = _turbo_ota()
    msg = Frame(type=FrameType.DATA, seq=1, payload=b"CQ DE FRACTOR").to_bits(code.k)
    audio, _meta = ota.transmit(msg)
    audio = np.concatenate([np.zeros(2000), np.asarray(audio, float), np.zeros(2000)])
    print("SYNTH — modem frame -> USB -> SDR IQ (dial offset + LO mismatch + AWGN) -> decode:")
    for dial, cfo, snr in [(0.0, 0.0, 40), (1500.0, 25.0, 20), (-800.0, -40.0, 12)]:
        an = hilbert(audio)
        up = resample_poly(an, int(sdr_fs), int(AFS))
        t = np.arange(up.size)
        iq = up * np.exp(2j * np.pi * (dial + cfo) * t / sdr_fs)
        p = np.mean(np.abs(iq) ** 2); n0 = p / 10 ** (snr / 10)
        rng = np.random.default_rng(0)
        iq = iq + np.sqrt(n0 / 2) * (rng.standard_normal(iq.size) + 1j * rng.standard_normal(iq.size))
        print(f"  dial {dial:+6.0f} cfo {cfo:+3.0f} snr {snr:2d}: ", end="")
        decode_capture(iq, sdr_fs, 0.0, auto_tune=True)
    return 0


def commands(freq_mhz, sdr_fs):
    n = int(sdr_fs)
    print(f"\nCapture a few seconds of USB IQ at {freq_mhz} MHz (dial = the radio's dial):")
    print(f"  # SDRplay RSPdx / AirSpy / RTL via SoapySDR (rx_sdr, -f centre = the dial):")
    print(f"  rx_sdr -f {int(freq_mhz*1e6)} -s {n} -F CF32 rx.iq   # then --capture rx.iq --fmt cf32 --sdr-fs {n}")
    print(f"  # AirSpy HF+ (HF bands only; NOT 50 MHz):")
    print(f"  airspy_rx -r rx.iq -f {freq_mhz/1000:.6f} -a {n}      # float32 IQ")
    print(f"  # RTL-SDR (VHF ok, e.g. 6 m):")
    print(f"  rtl_sdr -f {int(freq_mhz*1e6)} -s {n} rx.iq           # then --fmt cu8 --sdr-fs {n}")
    print("Tune the SDR dial to the radio's dial (USB); the modem's own CFO handles the residual.\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--synth", action="store_true", help="offline end-to-end validation (no hardware)")
    ap.add_argument("--capture", metavar="FILE", help="decode a real IQ capture file")
    ap.add_argument("--commands", action="store_true", help="print SDR capture commands")
    ap.add_argument("--fmt", default="cf32", choices=["cf32", "cs16", "cu8", "kiwiwav"])
    ap.add_argument("--sdr-fs", type=float, default=192000.0,
                    help="SDR sample rate (Hz); ignored for kiwiwav, which carries its own")
    ap.add_argument("--tune", type=float, default=0.0, help="dial offset from SDR centre (Hz)")
    ap.add_argument("--auto-tune", action="store_true", help="find the signal offset automatically")
    ap.add_argument("--lsb", action="store_true", help="lower sideband (default USB)")
    ap.add_argument("--freq", type=float, default=50.150, help="dial freq (MHz) for --commands")
    ap.add_argument("--frames", type=int, default=1,
                    help="frames per key-down to walk from one acquisition (match the TX's "
                         "--frames). >1 decodes a BURST, the thing the turn protocol transmits.")
    ap.add_argument("--constellation", default="bpsk", help="bpsk|qpsk|8psk|16qam|64qam (match the TX)")
    ap.add_argument("--code-rate", default="1/2", help="LDPC rate for QAM rungs (match the TX)")
    args = ap.parse_args(argv)
    if args.synth:
        return synth()
    if args.commands:
        commands(args.freq, args.sdr_fs)
        return 0
    if args.capture:
        if args.fmt == "kiwiwav" or str(args.capture).endswith(".wav"):
            # A kiwirecorder IQ .wav states its own rate in the fmt chunk, and the
            # rate is not the round number the flag defaults to (11999 Hz measured,
            # not 12000). Taking it from the file removes a way to be quietly wrong
            # about every frequency downstream.
            iq, args.sdr_fs = read_iq_wav(args.capture)
        else:
            iq = read_iq(args.capture, args.fmt)
        return decode_capture(iq, args.sdr_fs, args.tune, args.auto_tune, usb=not args.lsb,
                              constellation=args.constellation, code_rate=args.code_rate,
                              frames=args.frames)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
