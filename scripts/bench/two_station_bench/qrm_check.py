#!/usr/bin/env python3
"""Is there intermittent QRM on the bench? Receive-only — NOTHING is keyed.

Why: rungs 8 and 9 (wide M-ary combs, 1400 Hz and 700 Hz) show bimodal in-burst SNR — decoded
blocks at ~-2 dB, failed blocks clustered at ~-9.3 dB — while rungs 4/6 (120 Hz comb) show
failed and decoded blocks agreeing to 0.3 dB. A narrowband interferer landing inside a wide comb
would produce exactly that. This records the band with both radios unkeyed and reports, per
1-second slice, the peak-to-median ratio in the waveform's 300-2700 Hz band and where any peak
sits, so an intermittent carrier shows up as slices with a high ratio at a stable frequency.
"""
from __future__ import annotations
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, FS                                    # noqa: E402

SECS = float(os.environ.get("SECS", "60"))
rx = Rig(os.environ.get("RX", "ic7300"))
for r in (Rig("ftx1f"), Rig("ic7300")):
    if r.keyed():
        sys.exit(f"{r.name} is KEYED — refusing to run a receive-only check")
rdev, rin, _, _ = rx.codec()
print(f"listening on {rx.name} ({rx.q('f')} Hz) for {SECS:.0f} s, both rigs unkeyed")

import sounddevice as sd
buf = []
ins = sd.InputStream(device=rdev, channels=rin, samplerate=FS, dtype="float32",
                     callback=lambda i, n, t, s: buf.append(i[:, 0].copy()))
ins.start()
import time; time.sleep(SECS)
ins.stop(); ins.close()
x = np.concatenate(buf).astype(float)
print(f"captured {x.size/FS:.1f} s, rms {x.std():.5f}, peak {np.abs(x).max():.4f}")

n = int(FS)
hits = 0
for k in range(x.size // n):
    seg = x[k*n:(k+1)*n]
    S = np.abs(np.fft.rfft(seg * np.hanning(seg.size))) ** 2
    f = np.fft.rfftfreq(seg.size, 1/FS)
    m = (f >= 300) & (f <= 2700)
    band, fb = S[m], f[m]
    med = np.median(band)
    pk = band.max(); fpk = fb[np.argmax(band)]
    ratio = 10*np.log10(pk/med + 1e-30)
    flag = ""
    if ratio > 20:
        hits += 1; flag = "  <== carrier-like"
    print(f"  t={k:3d}s  peak/median {ratio:5.1f} dB at {fpk:6.0f} Hz{flag}")
print(f"\n{hits}/{x.size//n} slices carrier-like (>20 dB peak over median in 300-2700 Hz)")
print("A stable frequency across flagged slices = a real interferer; scattered = noise.")
