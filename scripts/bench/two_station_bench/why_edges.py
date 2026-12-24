"""Band-edge hypothesis: Fractor occupies ~0-3120 Hz (1500 Hz carrier, 2400 Bd, beta 0.35).
The FTX RX adds LCUT (was 100 Hz 18 dB/oct during the 09-11 runs), HCUT 3200 Hz 18 dB/oct
(IIR -> non-linear phase near the corners) and a sharp IF width. The AirSpy path has none.
Does FTX-style edge filtering at +16/+20 dB kill 16QAM but spare 8PSK?"""
import numpy as np, sys
from scipy.signal import butter, sosfilt, firwin, lfilter, ellip
sys.path.insert(0, ".")
from arq.phy import RungLink
from scripts.run_station_sim import make_hf_channel
rng = np.random.default_rng(912); FS = 48000.0

# occupied bandwidth with random bits (the zeros frame is tone-like)
rl = RungLink(0)
w = np.asarray(rl.transmit_burst([rng.integers(0, 2, rl.k).tolist()]), float)
X = np.abs(np.fft.rfft(w * np.hanning(w.size)))**2; f = np.fft.rfftfreq(w.size, 1/FS)
k = 200; Xs = np.convolve(X, np.ones(k)/k, 'same'); Xd = 10*np.log10(Xs/Xs.max() + 1e-15)
for thr in (-3, -6, -10, -20, -30):
    m = f[Xd > thr]; print(f"random-bit TX spectrum above {thr:>3} dB: {m.min():5.0f}-{m.max():5.0f} Hz")

def hp3(fc):  return lambda x: sosfilt(butter(3, fc, 'highpass', fs=FS, output='sos'), x)
def lp3(fc):  return lambda x: sosfilt(butter(3, fc, 'lowpass', fs=FS, output='sos'), x)
def fir_bp(lo, hi, n=1201):
    h = firwin(n, [max(lo, 1), hi], pass_zero=False, fs=FS); return lambda x: lfilter(h, 1, x)
def ell_bp(lo, hi):   # crystal-like: sharp, non-linear phase
    sos = ellip(4, 0.5, 60, [lo, hi], 'bandpass', fs=FS, output='sos'); return lambda x: sosfilt(sos, x)
def chain(*fs):
    def g(x):
        for fn in fs: x = fn(x)
        return x
    return g

FILTERS = [
    ("none",                          lambda x: x),
    ("LCUT100/18",                    hp3(100)),
    ("HCUT3200/18",                   lp3(3200)),
    ("LCUT100+HCUT3200 (09-11 cfg)",  chain(hp3(100), lp3(3200))),
    ("FIR IF 0-3000",                 fir_bp(20, 3000)),
    ("FIR IF 150-2850 (2.7k)",        fir_bp(150, 2850)),
    ("FIR IF 300-2700 (2.4k)",        fir_bp(300, 2700)),
    ("ellip xtal 300-2700",           ell_bp(300, 2700)),
    ("ellip xtal 200-3000",           ell_bp(200, 3000)),
    ("09-11 cfg + FIR IF 0-3000",     chain(hp3(100), lp3(3200), fir_bp(20, 3000))),
]
def trial(idx, snr, filt, n=6):
    rl = RungLink(idx); ok = 0; snrs = []
    for _ in range(n):
        fr = [rng.integers(0, 2, rl.k).tolist()]
        wv = np.asarray(rl.transmit_burst(fr), float)
        ch = make_hf_channel(rl.fs, cfo_hz=0.0, snr4k_db=snr, seed=int(rng.integers(1e6)))
        y = filt(np.asarray(ch(wv), float))
        res, info = RungLink(idx).receive_burst(y, 1, fs=rl.fs)
        if res[0].bits is not None and np.array_equal(res[0].bits, np.asarray(fr[0], int)): ok += 1
        if info is not None and info.snr4k_db == info.snr4k_db: snrs.append(info.snr4k_db)
    return f"{ok}/{n}", (np.mean(snrs) if snrs else float('nan'))
print(f"\n{'RX filter':32s} {'8PSK@+20':>9} {'16QAM@+20':>10} {'16QAM@+16':>10}  est-SNR(16QAM@+20)")
for name, flt in FILTERS:
    a, _ = trial(3, 20.0, flt); b, s = trial(2, 20.0, flt); c, _ = trial(2, 16.0, flt)
    print(f"{name:32s} {a:>9} {b:>10} {c:>10}  {s:6.1f}", flush=True)
