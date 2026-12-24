#!/usr/bin/env python3
"""Capture SDR IQ to a cf32 file via SoapySDR — the RX front end for E2/E3 (RSPdx-R2).

Uses the SoapySDR python binding directly (no rx_tools build), so we control gain and turn AGC
off (a hard AGC would pump on our keyed bursts). Output is little-endian interleaved float32 I,Q —
exactly what `sdr_capture_decode.py --capture rx.iq --fmt cf32 --sdr-fs FS` reads. On macOS run this
under brew python (which has the SoapySDR binding); decode under the repo `.venv`.

One-shot:
    python3 soapy_capture.py --freq 14.075e6 --fs 192000 --secs 6 --out rx.iq

Session (keeps the device OPEN across captures — avoids the SDRplay apiService latch-up that a Pi/Mac
USB hub hits after ~25 rapid open/close cycles). Reads commands from stdin, one per line:
    <out_path> [secs]      capture a segment (device stays selected); prints `OK <out> <n> peak=<p>`
    quit / EOF             close and exit
    python3 soapy_capture.py --session --freq 14.075e6 --fs 192000 --secs 12 --gain 20 --bias-t
An orchestrator fires the TX between commands. A synchronous bash pattern (FIFO in, stdout back):
    mkfifo /tmp/cmd
    python3 soapy_capture.py --session ... < /tmp/cmd > /tmp/sess.out &
    exec 3>/tmp/cmd                         # hold the command pipe open
    # per round: request a capture, key the TX during it, then block until the OK
    echo "seg.iq 12" >&3 ; ( sleep 3; <fire TX> ) ; grep -m1 "OK seg.iq" <(tail -f /tmp/sess.out)
    echo quit >&3

--probe lists the device/rates/antennas/gains and exits.
"""
from __future__ import annotations

import argparse
import sys

import numpy as np

try:
    import SoapySDR
    from SoapySDR import SOAPY_SDR_CF32, SOAPY_SDR_RX
except ImportError:
    SoapySDR = None


def _open(driver: str):
    # Open the device, targeting just this driver so we don't scan (and spam) every audio/UHD
    # backend. SDRplay's apiService allows one client and can wedge if a client dies without
    # releasing — callers rely on GC (`del sdr`) to auto-unmake.
    if SoapySDR is None:
        sys.exit("SoapySDR python binding not found (macOS: run under brew python; Pi: apt python3-soapysdr)")
    found = SoapySDR.Device.enumerate(dict(driver=driver))
    if not found:
        sys.exit(f"no '{driver}' device found (apiService up? replug if it latched off USB)")
    # Open the ENUMERATED kwargs (driver+serial), not dict(driver=...): the SoapySDRPlay3 0.5.2
    # binding fails Device::make("no match") on driver-only, but resolves with the full serial.
    return SoapySDR.Device(found[0])


def _bias_t(sdr, ch, on: bool):
    """Enable the Bias-T (RSPdx Antenna B feeds an active/coil antenna needing DC)."""
    for key in ("biasT_ctrl", "biast_ctrl", "rfnotch_ctrl"):  # driver key varies by version
        try:
            sdr.writeSetting(key, "true" if on else "false")
            if key.startswith("biasT") or key.startswith("biast"):
                return True
        except Exception:
            pass
    return False


def _configure(sdr, ch, freq, fs, gain, antenna, bias_t):
    """One-time RX setup: antenna, Bias-T, rate, freq, and a FIXED gain (AGC off, or on if 'auto')."""
    if antenna:
        sdr.setAntenna(SOAPY_SDR_RX, ch, antenna)
    if bias_t and not _bias_t(sdr, ch, True):
        print("  WARNING: Bias-T enable not accepted by this driver build", file=sys.stderr)
    sdr.setSampleRate(SOAPY_SDR_RX, ch, fs)
    sdr.setFrequency(SOAPY_SDR_RX, ch, freq)
    # AGC OFF + fixed gain: a keyed burst must not make the AGC pump (would smear our amplitude).
    auto = isinstance(gain, str) and gain == "auto"
    try:
        sdr.setGainMode(SOAPY_SDR_RX, ch, auto)
    except Exception:
        pass
    if not auto:
        sdr.setGain(SOAPY_SDR_RX, ch, float(gain))


def _read_segment(sdr, st, ch, fs, secs, out):
    """Read `secs` of IQ to `out` on an already-open device+stream. The stream is (de)activated per
    segment so gaps between captures don't overflow buffers, but the DEVICE stays selected (no
    open/close cycling — that is what avoids the SDRplay latch-up). Returns (got, peak, n_total)."""
    n_total = int(fs * secs)
    buf = np.empty(1 << 16, np.complex64)
    peak, got = 0.0, 0
    sdr.activateStream(st)
    try:
        with open(out, "wb") as f:
            while got < n_total:
                sr = sdr.readStream(st, [buf], buf.size, timeoutUs=2_000_000)
                if sr.ret > 0:
                    chunk = buf[: sr.ret]
                    peak = max(peak, float(np.max(np.abs(chunk))))
                    chunk.astype(np.complex64).tofile(f)
                    got += sr.ret
                elif sr.ret < 0:
                    print(f"  readStream err {sr.ret}", file=sys.stderr)
                    break
    finally:
        sdr.deactivateStream(st)
    return got, peak, n_total


def probe(driver: str) -> int:
    sdr = _open(driver)
    ch = 0
    try:
        print(f"driver={driver}")
        print("  antennas:", sdr.listAntennas(SOAPY_SDR_RX, ch))
        print("  gains   :", sdr.listGains(SOAPY_SDR_RX, ch))
        rng = sdr.getGainRange(SOAPY_SDR_RX, ch)
        print(f"  gain rng: {rng.minimum()}..{rng.maximum()} dB")
        rates = sdr.listSampleRates(SOAPY_SDR_RX, ch) if hasattr(sdr, "listSampleRates") else []
        print("  rates   :", [f"{r/1e3:.1f}k" for r in rates] or "(continuous)")
        print("  probe OK — device responds")
    finally:
        del sdr  # binding auto-unmakes on GC; explicit unmake() double-frees
    return 0


def capture(driver, freq, fs, secs, gain, out, antenna, bias_t=False) -> int:
    """One-shot: open, configure, capture one segment, close."""
    sdr = _open(driver)
    ch = 0
    try:
        _configure(sdr, ch, freq, fs, gain, antenna, bias_t)
        ant = sdr.getAntenna(SOAPY_SDR_RX, ch)
        print(f"capture: {freq/1e6:.6f} MHz  fs={fs/1e3:.1f}k  {secs}s  gain={gain}  ant={ant} -> {out}")
        st = sdr.setupStream(SOAPY_SDR_RX, SOAPY_SDR_CF32)
        try:
            got, peak, n_total = _read_segment(sdr, st, ch, fs, secs, out)
        finally:
            sdr.closeStream(st)
        if got < int(0.5 * n_total):
            sys.exit(f"CAPTURE SHORT: only {got}/{n_total} samples — device dropped? (check USB)")
        clip = " *** CLIPPING — lower gain (raise --gain number) ***" if peak >= 0.99 else ""
        print(f"  wrote {got} samples ({got/fs:.1f}s)  peak={peak:.3f}{clip}")
        print(f"  decode: sdr_capture_decode.py --capture {out} --fmt cf32 --sdr-fs {int(fs)} --auto-tune")
        return 0
    finally:
        del sdr


def session(driver, freq, fs, gain, antenna, bias_t, default_secs) -> int:
    """Keep the device OPEN across many captures; capture one segment per stdin line. See module
    docstring for the command protocol and the bash orchestration pattern."""
    sdr = _open(driver)
    ch = 0
    try:
        _configure(sdr, ch, freq, fs, gain, antenna, bias_t)
        ant = sdr.getAntenna(SOAPY_SDR_RX, ch)
        st = sdr.setupStream(SOAPY_SDR_RX, SOAPY_SDR_CF32)
        print(f"SESSION READY {freq/1e6:.6f} MHz fs={fs/1e3:.1f}k gain={gain} ant={ant}", flush=True)
        try:
            for line in sys.stdin:
                cmd = line.split()
                if not cmd or cmd[0] == "quit":
                    break
                out = cmd[0]
                secs = float(cmd[1]) if len(cmd) > 1 else default_secs
                got, peak, n_total = _read_segment(sdr, st, ch, fs, secs, out)
                if got < int(0.5 * n_total):
                    print(f"SHORT {out} {got}/{n_total} — device dropped? (replug)", flush=True)
                    break
                print(f"OK {out} {got} peak={peak:.3f}", flush=True)
        finally:
            sdr.closeStream(st)
        return 0
    finally:
        del sdr


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--driver", default="sdrplay")
    ap.add_argument("--freq", type=float, default=14.075e6, help="dial/centre freq (Hz)")
    ap.add_argument("--fs", type=float, default=192000.0, help="sample rate (Hz)")
    ap.add_argument("--secs", type=float, default=6.0, help="capture length (one-shot) / default per session segment")
    ap.add_argument("--gain", default="40", help="SDRplay 'gain' = IF gain-REDUCTION on this build: "
                                                 "HIGHER number = LESS sensitive. Keep peak<~0.7. 'auto'=AGC")
    ap.add_argument("--antenna", default=None, help="RSPdx: 'Antenna A'/'Antenna B'/'Antenna C'")
    ap.add_argument("--bias-t", action="store_true", help="enable Bias-T (active/coil antenna on Ant B)")
    ap.add_argument("--out", default="rx.iq")
    ap.add_argument("--session", action="store_true",
                    help="keep device open; capture per stdin line '<out> [secs]' (avoids SDRplay latch-up)")
    ap.add_argument("--probe", action="store_true", help="list device/rates/antennas and exit")
    args = ap.parse_args(argv)
    if args.probe:
        return probe(args.driver)
    gain = args.gain if args.gain == "auto" else float(args.gain)
    if args.session:
        return session(args.driver, args.freq, args.fs, gain, args.antenna, args.bias_t, args.secs)
    return capture(args.driver, args.freq, args.fs, args.secs, gain, args.out, args.antenna, args.bias_t)


if __name__ == "__main__":
    sys.exit(main())
