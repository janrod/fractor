#!/usr/bin/env python3
"""HackRF radiated link check — TX a tone on one unit, measure it on the other.

Stage S3–S5 of the radiated bench (docs/archive/hackrf_radiated_bench.md): confirm the two
whips actually couple, at a safe level, before running a modem frame. It has three
jobs, split because the two HackRFs live on two different hosts:

  --make-tone FILE   write a CW-tone IQ file to transmit (run on the TX host).
  --commands         print the exact `hackrf_transfer` lines to run on each host.
  --analyze FILE     read an RX capture (.iq) back and report tone level / SNR / clip.

Typical flow (915 MHz — the frequency the real bench ran; minimum TX gain, the safe start):

    # once, anywhere:
    python scripts/run_hackrf_link_check.py --make-tone tone.iq --rate 2000000
    python scripts/run_hackrf_link_check.py --commands --freq 915 --rate 2000000

    # on the TX host (unit #1), transmit the tone at MINIMUM gain, amp OFF:
    hackrf_transfer -t tone.iq -f 915000000 -s 2000000 -x 0 -a 0

    # on the RX host (unit #2), capture a short recording at the same instant:
    hackrf_transfer -r rx.iq -f 915000000 -s 2000000 -l 8 -g 20 -a 0 -n 2000000

    # then analyze the capture:
    python scripts/run_hackrf_link_check.py --analyze rx.iq --rate 2000000

A PASS means the tone is a clear peak, not clipping — the link is there and safe to
ramp. Absolute level is uncalibrated (dBFS, not dBm); the *safety* bound is the
computed free-space guarantee (run_hackrf_preflight.py --radiated), never this reading.
``--dry-run`` synthesises a coupled capture so the analysis path runs with no hardware.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from radio.hackrf_iq import analyze_capture, complex_to_iq_bytes, make_cw_iq  # noqa: E402


def tx_command(freq_hz: float, rate: float, tx_file: str, tx_vga: int, amp: int) -> str:
    return (f"hackrf_transfer -t {tx_file} -f {int(freq_hz)} -s {int(rate)} "
            f"-x {tx_vga} -a {amp}")


def rx_command(freq_hz: float, rate: float, rx_file: str, seconds: float,
               lna: int, vga: int) -> str:
    n = int(round(seconds * rate))
    return (f"hackrf_transfer -r {rx_file} -f {int(freq_hz)} -s {int(rate)} "
            f"-l {lna} -g {vga} -a 0 -n {n}")


def report_capture(st, rate: float) -> tuple[list[str], bool]:
    """Turn capture stats into a human report + PASS/FAIL (tone present, not clipping)."""
    ok = st.tone_snr_db > 15.0 and not st.clipping and st.n_samples >= 8
    lines = [
        f"  samples      {st.n_samples}",
        f"  power        {st.power_dbfs:+.1f} dBFS",
        f"  peak         {st.peak_dbfs:+.1f} dBFS   clipping={st.clipping}",
        f"  tone offset  {st.tone_offset_hz:+.0f} Hz",
        f"  tone SNR     {st.tone_snr_db:+.1f} dB",
    ]
    if st.clipping:
        lines.append("  [FAIL] RX is CLIPPING — reduce TX gain or increase distance.")
    elif st.tone_snr_db <= 15.0:
        lines.append("  [FAIL] no clear tone — check the whips, band, and that TX is on.")
    else:
        lines.append("  [ OK ] tone present and not clipping — link good, safe to ramp.")
    return lines, ok


def _synth_capture(rate: float) -> bytes:
    """A stand-in RX capture for --dry-run: the tone, attenuated, plus noise."""
    rng = np.random.default_rng(0)
    n = int(0.02 * rate)
    t = np.arange(n) / rate
    z = 0.05 * np.exp(2j * np.pi * 50_000 * t)          # coupled tone, well below clip
    z = z + 0.01 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    return complex_to_iq_bytes(z)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--make-tone", metavar="FILE", help="write a CW-tone TX IQ file")
    ap.add_argument("--analyze", metavar="FILE", help="analyze an RX capture .iq file")
    ap.add_argument("--commands", action="store_true", help="print the hackrf_transfer lines")
    ap.add_argument("--dry-run", action="store_true", help="synthesize a capture; no hardware")
    ap.add_argument("--rate", type=float, default=2_000_000, help="sample rate (Hz)")
    ap.add_argument("--freq", type=float, default=915.0, help="center frequency (MHz)")
    ap.add_argument("--freq-offset", type=float, default=50_000.0, help="tone offset (Hz)")
    ap.add_argument("--seconds", type=float, default=1.0, help="tone/capture length (s)")
    ap.add_argument("--amp", type=float, default=0.25, help="tone amplitude (0–1 of full scale)")
    ap.add_argument("--tx-vga", type=int, default=0, help="TX VGA gain to suggest (start 0)")
    args = ap.parse_args(argv)
    freq_hz = args.freq * 1e6

    if args.make_tone:
        raw = make_cw_iq(args.freq_offset, args.seconds, args.rate, args.amp)
        Path(args.make_tone).write_bytes(raw)
        print(f"wrote {args.make_tone}: {len(raw)} bytes "
              f"({args.seconds:g}s @ {args.rate:g} Hz, tone +{args.freq_offset:g} Hz, "
              f"amp {args.amp:g} FS)")

    if args.commands:
        print("\nTX host (unit #1) — transmit at MINIMUM gain, amp OFF:")
        print("  " + tx_command(freq_hz, args.rate, args.make_tone or "tone.iq",
                                 args.tx_vga, 0))
        print("RX host (unit #2) — capture simultaneously:")
        print("  " + rx_command(freq_hz, args.rate, "rx.iq", args.seconds, lna=8, vga=20))
        print("Then: python scripts/run_hackrf_link_check.py --analyze rx.iq "
              f"--rate {int(args.rate)}\n")

    if args.dry_run:
        st = analyze_capture(_synth_capture(args.rate), args.rate,
                             expected_offset_hz=args.freq_offset)
        lines, ok = report_capture(st, args.rate)
        print("RX capture (DRY RUN — synthesized):")
        print("\n".join(lines))
        return 0 if ok else 1

    if args.analyze:
        raw = Path(args.analyze).read_bytes()
        st = analyze_capture(raw, args.rate, expected_offset_hz=args.freq_offset)
        lines, ok = report_capture(st, args.rate)
        print(f"RX capture {args.analyze}:")
        print("\n".join(lines))
        return 0 if ok else 1

    if not (args.make_tone or args.commands):
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
