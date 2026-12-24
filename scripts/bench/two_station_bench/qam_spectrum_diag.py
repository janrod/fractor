"""Diagnose the FTX 16QAM wall: compare recovered-audio SPECTRUM SHAPE across the
signal band, FTX-1F chain vs clean AirSpy, for the SAME burst.
Flat like AirSpy -> broadband nonlinearity (not fixable).
Rolloff/notch    -> a DSP passband setting (CONTOUR/DNR/DNF/WIDTH) -> fixable.
"""
import subprocess, time, threading, sys, os, importlib.util
import numpy as np, sounddevice as sd
sys.path.insert(0, ".")
spec = importlib.util.spec_from_file_location("scd", "scripts/sdr_capture_decode.py")
scd = importlib.util.module_from_spec(spec); spec.loader.exec_module(scd)
from arq.phy import RungLink
FC = "28.580"; SFS = "768000"; SFSf = 768000; TUNE = -35.0
IQD = "/private/tmp/claude-501/-Users-user-Dev-fractor/cd5d8ac0-fa14-4989-9ed4-f0bb8c8fef61/scratchpad/qam_iq"
os.makedirs(IQD, exist_ok=True); fs = 48000
tx = ftx = None
for i, d in enumerate(sd.query_devices()):
    if "USB Audio Device" in d['name']:
        if d['max_input_channels'] == 1: tx = i
        elif d['max_input_channels'] == 2: ftx = i
TXr = ["rigctl", "-m", "2050", "-r", "/dev/cu.usbserial-0003", "-s", "9600"]
IX = ["rigctl", "-m", "1051", "-r", "/dev/cu.usbserial-0002", "-s", "38400"]
def rc(rig, *a, t=6):
    try: return subprocess.run(rig + list(a), capture_output=True, text=True, timeout=t)
    except Exception as e: return subprocess.CompletedProcess(rig, 1, "", str(e))
rng = np.random.default_rng(999)
def band_shape(x, fsr, label):
    # locate loud 2s window
    w = int(0.1 * fsr); env = np.array([np.sqrt(np.mean(x[i:i+w]**2)) for i in range(0, x.size - w, w)])
    tpk = int(np.argmax(env)) * w if env.size else 0
    seg = x[max(0, tpk):tpk + int(2 * fsr)]
    if seg.size < fsr: return None
    X = np.abs(np.fft.rfft(seg * np.hanning(seg.size))); f = np.fft.rfftfreq(seg.size, 1 / fsr)
    edges = [(300, 700), (700, 1100), (1100, 1500), (1500, 1900), (1900, 2300), (2300, 2700)]
    p = []
    for lo, hi in edges:
        m = (f >= lo) & (f < hi); p.append(float(np.mean(X[m] ** 2)) if m.any() else 0.0)
    p = np.array(p); p = 10 * np.log10(p / p.max() + 1e-12)  # relative dB, peak=0
    print(f"  {label:>8} band dB [300-700..2300-2700]: " + " ".join(f"{v:+5.1f}" for v in p), flush=True)
    return p
rl = RungLink(0); frames = [rng.integers(0, 0, rl.k).tolist()]
base = np.asarray(rl.transmit_burst(frames), np.float32); base = base / np.max(np.abs(base)) * 0.9
dur = len(base) / fs; capsecs = dur + 6.0
cap = os.path.join(IQD, "diag.iq")
rc(IX, "L", "AGC", "0"); rc(IX, "L", "PREAMP", "20")
airsp = subprocess.Popen(["airspyhf_rx", "-r", cap, "-f", FC, "-a", SFS, "-g", "off",
                          "-n", str(int(SFSf * capsecs))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
buf = []
ins = sd.InputStream(device=ftx, channels=2, samplerate=fs, dtype='float32',
                     callback=lambda i, nn, t, s: buf.append(i.copy()))
def play():
    time.sleep(1.8); rc(TXr, "T", "1"); time.sleep(0.25)
    o = sd.OutputStream(device=tx, channels=1, samplerate=fs, dtype='float32')
    o.start(); o.write(np.ascontiguousarray(base.reshape(-1, 1))); o.stop(); o.close()
    time.sleep(0.15); rc(TXr, "T", "0")
ins.start(); th = threading.Thread(target=play); th.start()
time.sleep(capsecs); th.join(); ins.stop(); ins.close()
try: airsp.wait(timeout=8)
except Exception: airsp.kill()
if rc(TXr, "t").stdout.strip() == "1": rc(TXr, "T", "0")
a = np.concatenate(buf)[:, 0] if buf else np.zeros(1)
iq = np.fromfile(cap, np.complex64); aud = scd.sdr_iq_to_audio(iq, SFSf, rl.fs, tune_hz=TUNE, usb=True)
print("Recovered-audio band shape (relative dB, flat=undistorted passband):")
band_shape(np.asarray(aud, float), rl.fs, "AirSpy")
band_shape(a, fs, "FTX-1F")
# also transmitted reference
band_shape(base.astype(float), fs, "TX-ref")
try: os.remove(cap)
except Exception: pass
for rig in (TXr, IX):
    if rc(rig, "t").stdout.strip() == "1": rc(rig, "T", "0")
print("PTT down:", rc(TXr, 't').stdout.strip(), rc(IX, 't').stdout.strip())
