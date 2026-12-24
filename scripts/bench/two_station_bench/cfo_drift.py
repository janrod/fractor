#!/usr/bin/env python3
"""Is the bench's decode collapse FREQUENCY drift rather than level? Measure it directly.

The 10-round series showed both receivers -- the IC-7300 and the AirSpy, separate front ends on
separate antennas -- losing the signal together while `rx_peak` moved less than 1 dB. A signal
that stays as strong as ever and stops decoding is the signature of a carrier walking off
frequency, not of one fading; and the two radios warming under repeated keying is a mechanism
that fits the timescale.

This measures the relative drift the decoder actually sees. The FTX-1F transmits a pure tone at
TONE_HZ; the IC-7300 receives it and is the frequency reference, so the offset of the received
tone from TONE_HZ IS the FTX-vs-IC7300 drift. Repeated over several minutes of keying, its slope
is the answer.

A pure tone is used rather than a rung burst because its frequency is unambiguous to a fraction
of a Hz from a 2 s capture -- no acquisition to fail, so the measurement survives exactly the
condition that breaks the decode.

Keying goes through `bench_rigs.keyed_capture`, so the band-plan interlock on the dial the rig
READS BACK still applies; this is not an ad-hoc keying path.
"""
import os, sys, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, keyed_capture, FS   # noqa: E402

TONE_HZ = float(os.environ.get("TONE_HZ", "1500"))
ROUNDS  = int(os.environ.get("ROUNDS", "12"))
KEY_S   = float(os.environ.get("KEY_S", "2.0"))
GAP_S   = float(os.environ.get("GAP_S", "8.0"))
PEAK    = float(os.environ.get("PEAK", "0.083"))


def tone(sec: float, peak: float) -> np.ndarray:
    t = np.arange(int(sec * FS)) / FS
    env = np.ones(t.size)
    r = int(0.05 * FS)
    env[:r] = np.linspace(0, 1, r); env[-r:] = np.linspace(1, 0, r)
    return (peak * env * np.sin(2 * np.pi * TONE_HZ * t)).astype(np.float32)


def measure(x: np.ndarray) -> tuple[float, float]:
    """(tone frequency in Hz, tone amplitude) from the loudest 1 s of the capture."""
    w = int(1.0 * FS)
    if x.size < w:
        return float("nan"), 0.0
    e = np.convolve(x.astype(float) ** 2, np.ones(w) / w, "valid")
    i = int(np.argmax(e)); seg = x[i:i + w].astype(float)
    seg = seg - seg.mean()
    win = np.hanning(seg.size)
    S = np.abs(np.fft.rfft(seg * win, n=1 << 20)) ** 2
    f = np.fft.rfftfreq(1 << 20, 1 / FS)
    band = (f > TONE_HZ - 400) & (f < TONE_HZ + 400)
    if not band.any() or S[band].max() <= 0:
        return float("nan"), 0.0
    k = np.argmax(S[band]); pk = f[band][k]
    # parabolic interpolation on the log-spectrum for sub-bin resolution
    idx = int(np.where(band)[0][k])
    if 0 < idx < S.size - 1:
        a, b, c = np.log(S[idx-1] + 1e-30), np.log(S[idx] + 1e-30), np.log(S[idx+1] + 1e-30)
        d = 0.5 * (a - c) / (a - 2 * b + c + 1e-30)
        pk = f[idx] + d * (f[1] - f[0])
    return float(pk), float(np.sqrt(np.mean(seg ** 2)))


def main() -> int:
    tx, rx = Rig("ftx1f"), Rig("ic7300")
    print(f"tone {TONE_HZ:.0f} Hz, {ROUNDS} rounds, key {KEY_S}s / gap {GAP_S}s, peak {PEAK}")
    print(f"{'round':>5} {'t(s)':>6} {'rx tone Hz':>11} {'offset Hz':>10} {'rms':>8}")
    sig = tone(KEY_S, PEAK)
    t0 = time.time(); rows = []
    for i in range(1, ROUNDS + 1):
        cap = keyed_capture(tx, rx, sig)
        cap = cap[0] if isinstance(cap, tuple) else cap
        f, a = measure(np.asarray(cap, float))
        dt = time.time() - t0
        rows.append((dt, f))
        print(f"{i:>5} {dt:>6.0f} {f:>11.2f} {f - TONE_HZ:>+10.2f} {a:>8.5f}", flush=True)
        time.sleep(GAP_S)
    good = [(t, f) for t, f in rows if np.isfinite(f)]
    if len(good) >= 3:
        t = np.array([g[0] for g in good]); y = np.array([g[1] for g in good])
        slope = np.polyfit(t, y, 1)[0]
        print(f"\ndrift {slope * 60:+.2f} Hz/min over {t[-1]-t[0]:.0f} s   "
              f"total {y[-1]-y[0]:+.2f} Hz   spread {y.max()-y.min():.2f} Hz")
    for n, r in (("ftx1f", tx), ("ic7300", rx)):
        print(f"{n}: ptt={r.q('t')} unkey_verified={r.unkey_verified()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
