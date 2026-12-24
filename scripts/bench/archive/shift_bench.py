#!/usr/bin/env python3
"""Root-cause fix test: move the 16-FSK tone bank UP into the clean 1000-2000 Hz gap
(above the USB 1 kHz interferer, below its 2 kHz harmonic, and in the stronger/flatter
part of the high-pass tilt), capture over the cable, and sweep injected SNR offline.
Direct A/B against the stock f0=400 band. Usage: shift_test.py <wavdir> <f0>"""
import os, sys, wave, dataclasses
import numpy as np
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
from arq.rate_control import DEFAULT_LADDER
from modem.floor_link import FloorLink
from modem.floor_otalink import FloorOTALink
from radio.soundcard import inject_snr4k
from radio.hardware import TwoCardLink

WAVD = sys.argv[1]; os.makedirs(WAVD, exist_ok=True)
F0 = float(sys.argv[2]) if len(sys.argv) > 2 else 1120.0
base = next(p for p in DEFAULT_LADDER if p.mode == "floor" and p.info_bps == 6.0).floor_config
cfg = dataclasses.replace(base, f0=F0)
phy = FloorOTALink(FloorLink(cfg))
fs = phy.fsk.fs
tones = [phy.fsk.f0 + i * phy.fsk.tone_spacing for i in range(phy.fsk.m)]
print(f"shifted f0={F0} | tones {tones[0]:.0f}..{tones[-1]:.0f} Hz | fs={fs:.0f}", flush=True)
rng = np.random.default_rng(7)
msg = rng.integers(0, 2, phy.floor.message_bits)
tx = phy.transmit(msg)

def save(name, x):
    pcm = np.clip(np.round(np.asarray(x, float) * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(f"{WAVD}/{name}", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(int(fs)); w.writeframes(pcm.tobytes())

link = TwoCardLink(1, 2, fs=fs, device_fs=48000.0)
caps = {}
try:
    for a2b, leg in ((True, "A2B"), (False, "B2A")):
        print(f"\n=== capturing {leg} (f0={F0}) ===", flush=True)
        rx = np.asarray(link.play_record(tx, a_to_b=a2b), float)
        caps[leg] = rx; save(f"shift_{leg}.wav", rx)
finally:
    link.close()

print("\n=== OFFLINE SNR SWEEP (shifted band) ===", flush=True)
for leg, rx in caps.items():
    out, info = phy.receive(rx)
    print(f"--- {leg} --- clean: decoded={np.array_equal(out,msg)} BER={np.mean(out!=msg):.3f} CFO={info.cfo_hz:+.1f}", flush=True)
    for snr in (6, 0, -6, -9, -12, -15):
        noisy, _ = inject_snr4k(rx, fs, snr, sps=phy.fsk.sps, seed=1)
        out, info = phy.receive(noisy)
        print(f"  SNR@4k {snr:+3d}: decoded={np.array_equal(out,msg)} BER={np.mean(out!=msg):.3f} CFO={info.cfo_hz:+.1f}", flush=True)
print("\nDONE", flush=True)
