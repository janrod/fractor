#!/usr/bin/env python3
"""Capture one clean floor-mode frame per leg over the cable, then sweep injected
SNR offline to separate MARGIN from acquisition/interference. Also dumps the RX
spectrum to confirm the 1 kHz USB-interferer collision + the high-pass tilt."""
import os, sys, wave
import numpy as np
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
from arq.rate_control import DEFAULT_LADDER
from modem.floor_link import FloorLink
from modem.floor_otalink import FloorOTALink
from radio.soundcard import inject_snr4k
from radio.hardware import TwoCardLink

WAVD = sys.argv[1]; os.makedirs(WAVD, exist_ok=True)
idx = next(i for i, p in enumerate(DEFAULT_LADDER) if p.mode == "floor" and p.info_bps == 6.0)
cfg = DEFAULT_LADDER[idx].floor_config
phy = FloorOTALink(FloorLink(cfg))
fs = phy.fsk.fs
rng = np.random.default_rng(7)
msg = rng.integers(0, 2, phy.floor.message_bits)
tx = phy.transmit(msg)
print(f"rung 6.0 | fs={fs:.0f} | msg_bits={phy.floor.message_bits} | tx dur {len(tx)/fs:.0f}s", flush=True)

def save(name, x):
    pcm = np.clip(np.round(np.asarray(x, float) * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(f"{WAVD}/{name}", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(int(fs)); w.writeframes(pcm.tobytes())

def spectrum(x, k=8):
    x = np.asarray(x, float); x = x - np.mean(x); n = x.size; w = np.hanning(n)
    X = np.abs(np.fft.rfft(x * w)); f = np.fft.rfftfreq(n, 1 / fs)
    top = np.argsort(X)[::-1][:k]
    return [(round(float(f[i]), 1), round(20 * np.log10(2 * X[i] / np.sum(w) + 1e-12), 1)) for i in top]

link = TwoCardLink(1, 2, fs=fs, device_fs=48000.0)
caps = {}
try:
    for a2b, leg in ((True, "A2B"), (False, "B2A")):
        print(f"\n=== capturing {leg} (clean, no injected noise) ===", flush=True)
        rx = np.asarray(link.play_record(tx, a_to_b=a2b), float)
        caps[leg] = rx; save(f"modem_{leg}_clean.wav", rx)
        print(f"  rx {len(rx)} smp ({len(rx)/fs:.0f}s)  top bins: {spectrum(rx)}", flush=True)
finally:
    link.close()

print("\n=== OFFLINE SNR SWEEP (same clean capture, inject noise in software) ===", flush=True)
for leg, rx in caps.items():
    print(f"--- {leg} ---", flush=True)
    # clean (no injected noise)
    out, info = phy.receive(rx)
    print(f"  clean (no noise): decoded={np.array_equal(out,msg)} BER={np.mean(out!=msg):.3f} CFO={info.cfo_hz:+.1f}", flush=True)
    for snr in (12, 6, 3, 0, -3, -6, -9, -12):
        noisy, _ = inject_snr4k(rx, fs, snr, sps=phy.fsk.sps, seed=1)
        out, info = phy.receive(noisy)
        print(f"  SNR@4k {snr:+3d}: decoded={np.array_equal(out,msg)} BER={np.mean(out!=msg):.3f} CFO={info.cfo_hz:+.1f}", flush=True)
print("\nDONE", flush=True)
