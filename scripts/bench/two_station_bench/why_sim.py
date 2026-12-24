"""WHY does 16QAM die on the FTX but 8PSK survives at +16-20 dB@4k?
Discriminate in sim: inject (A) amplitude soft-compression and (B) phase noise
into rung-v4-2 (16QAM) and rung-1 (8PSK) waveforms at bench SNRs. Whichever
impairment reproduces '16QAM fails / 8PSK survives' is the mechanism.
"""
import numpy as np, sys
from scipy.signal import hilbert
sys.path.insert(0, ".")
from arq.phy import RungLink
from scripts.run_station_sim import make_hf_channel
rng = np.random.default_rng(2026)

def decode(idx, wave):
    rl = RungLink(idx)
    res, info = rl.receive_burst(np.asarray(wave, float), 1, fs=rl.fs)
    return res[0].bits, info

def frames(rl): return [rng.integers(0, 2, rl.k).tolist()]

def soft_compress(x, drive):
    """Memoryless soft saturation (models RF/IF/analog overload). drive=1 -> ~linear;
    higher drive -> more compression of peaks. Normalized to preserve rms."""
    if drive <= 0: return x
    r = np.sqrt(np.mean(x**2))
    y = np.tanh(drive * x / (r + 1e-12)) * (r / drive)
    return y * (r / (np.sqrt(np.mean(y**2)) + 1e-12))

def add_phase_noise(x, fs, rms_deg):
    """Multiply analytic signal by exp(j*phi), phi a random-walk with given per-sample
    rms (deg) integrated -> models oscillator phase noise / reciprocal mixing."""
    if rms_deg <= 0: return x
    z = hilbert(x)
    step = np.deg2rad(rms_deg) * rng.standard_normal(len(x))
    phi = np.cumsum(step)
    return np.real(z * np.exp(1j * phi))

def trial(idx, snr, impair, param, n=8):
    rl = RungLink(idx); ok = 0
    for _ in range(n):
        f = frames(rl)
        w = np.asarray(rl.transmit_burst(f), float)
        ch = make_hf_channel(rl.fs, cfo_hz=0.0, snr4k_db=snr, seed=int(rng.integers(1e6)))
        noisy = np.asarray(ch(w), float)
        if impair == "compress": noisy = soft_compress(noisy, param)
        elif impair == "phase": noisy = add_phase_noise(noisy, rl.fs, param)
        b, _ = decode(idx, noisy)
        if b is not None and np.array_equal(b, np.asarray(f[0], int)): ok += 1
    return ok, n

print("Baseline (no impairment): sim decode at bench SNRs")
for idx, nm in [(3, "8PSK"), (2, "16QAM")]:
    for snr in [16.0, 20.0]:
        ok, n = trial(idx, snr, None, 0)
        print(f"  {nm:>5} @+{snr:.0f}dB: {ok}/{n}", flush=True)

print("\n(A) AMPLITUDE SOFT-COMPRESSION sweep @ +18 dB (does it kill 16QAM but spare 8PSK?)")
print(f"  {'drive':>6} {'8PSK':>7} {'16QAM':>7}")
for drive in [1.0, 1.5, 2.0, 3.0, 5.0, 8.0]:
    o3, n3 = trial(3, 18.0, "compress", drive)
    o2, n2 = trial(2, 18.0, "compress", drive)
    print(f"  {drive:>6.1f} {f'{o3}/{n3}':>7} {f'{o2}/{n2}':>7}", flush=True)

print("\n(B) PHASE-NOISE sweep @ +18 dB (per-sample rms deg random walk)")
print(f"  {'deg':>6} {'8PSK':>7} {'16QAM':>7}")
for pn in [0.05, 0.1, 0.2, 0.4, 0.8, 1.5]:
    o3, n3 = trial(3, 18.0, "phase", pn)
    o2, n2 = trial(2, 18.0, "phase", pn)
    print(f"  {pn:>6.2f} {f'{o3}/{n3}':>7} {f'{o2}/{n2}':>7}", flush=True)
