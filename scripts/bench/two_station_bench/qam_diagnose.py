"""Step 0 of the 16QAM battle plan: INSTRUMENT the FTX-1F recovered signal instead
of guessing. Captures ONE TX-500 16QAM burst simultaneously on the AirSpy (clean
reference) and the FTX-1F, SAVES both to .npy (never delete a capture again), and
prints the diagnostics that reveal the distortion TYPE:

  - fine spectrum of FTX burst vs FTX idle  -> in-band spur/birdie (rises above the
    burst floor at a fixed freq)?  A dense 16QAM constellation can't tolerate a spur
    that sparse 8PSK shrugs off -- the leading hypothesis after sim ruled out
    compression / phase-noise / sub-3ms ISI (why_sim.py, why_isi.py).
  - envelope PDF, FTX vs AirSpy -> amplitude compression (FTX peaks pulled in)?
  - baseband scatter at 1500 Hz -> gross constellation health / rotation.
  - decode + SNR@4k on both chains.

Run with BLAS pinned. AGC off / AMP2 / RF max unless the plan says otherwise.
Devices auto-detected by channel count (TX-500 = 1-in, FTX-1F = 2-in). Fail-closed PTT.
"""
import subprocess, time, threading, sys, os, importlib.util
import numpy as np, sounddevice as sd
from scipy.signal import hilbert
sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # sinr_tools lives beside this file
spec = importlib.util.spec_from_file_location("scd", "scripts/sdr_capture_decode.py")
scd = importlib.util.module_from_spec(spec); spec.loader.exec_module(scd)
from arq.phy import RungLink
FC = "28.580"; SFS = "768000"; SFSf = 768000; TUNE = -35.0
OUT = os.environ.get("OUTDIR", "/tmp/qam_diag"); os.makedirs(OUT, exist_ok=True)
fs = 48000; RUNG = int(os.environ.get("RUNG", "0"))  # 2 = 16QAM 3703 bps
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

def loud_seg(x, fsr, secs=2.0):
    w = int(0.1 * fsr); env = np.array([np.sqrt(np.mean(x[i:i+w]**2)) for i in range(0, x.size - w, w)])
    t = int(np.argmax(env)) * w if env.size else 0
    return x[max(0, t):t + int(secs * fsr)]

def band_bins(x, fsr, tag):
    seg = loud_seg(x, fsr)
    if seg.size < fsr: print(f"  [{tag}] too short"); return
    X = np.abs(np.fft.rfft(seg * np.hanning(seg.size))); f = np.fft.rfftfreq(seg.size, 1 / fsr)
    m = (f >= 200) & (f <= 3000); Xb = X[m]; fb = f[m]
    med = np.median(Xb); peak = Xb.max(); pf = fb[np.argmax(Xb)]
    print(f"  [{tag}] peak/median spectral ratio in-band = {peak/ (med+1e-12):5.1f}x at {pf:6.0f} Hz "
          f"(>~8x at a single freq => spur/birdie)")

def envelope_stats(x, fsr, tag):
    seg = loud_seg(x, fsr); e = np.abs(hilbert(seg))
    e = e / (np.mean(e) + 1e-12)
    print(f"  [{tag}] envelope  mean=1.00  p95={np.percentile(e,95):.2f}  p99={np.percentile(e,99):.2f} "
          f"max={e.max():.2f}  (compression pulls p99/max down vs the clean reference)")

PEAK = float(os.environ.get("PEAK", "0.9"))   # digital burst peak; set from drive_knee.py (keep under the TX-500 knee)
rl = RungLink(RUNG); frames = [np.random.default_rng(0).integers(0, 2, rl.k).tolist()]
base = np.asarray(rl.transmit_burst(frames), np.float32); base = base / np.max(np.abs(base)) * PEAK
print(f"rung {RUNG}, burst digital peak {PEAK}")
dur = len(base) / fs; capsecs = dur + 6.0
cap = os.path.join(OUT, "airspy.iq")
rc(IX, "L", "AGC", "0"); rc(IX, "L", "PREAMP", "20"); rc(IX, "L", "RF", "1.0")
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
ftx_aud = np.concatenate(buf)[:, 0] if buf else np.zeros(1)
iq = np.fromfile(cap, np.complex64); air_aud = np.asarray(scd.sdr_iq_to_audio(iq, SFSf, rl.fs, tune_hz=TUNE, usb=True), float)
# SAVE everything (the deletion mistake of 2026-09-11 is not repeated)
np.save(os.path.join(OUT, "ftx_audio.npy"), ftx_aud)
np.save(os.path.join(OUT, "airspy_audio.npy"), air_aud)
base.astype(np.float32).tofile(os.path.join(OUT, "tx_ref.f32"))
print(f"Saved: {OUT}/ftx_audio.npy  airspy_audio.npy  tx_ref.f32  (rung {RUNG})")
# also capture 1 s of FTX idle (no TX) for the spur baseline
idle = []
ins2 = sd.InputStream(device=ftx, channels=2, samplerate=fs, dtype='float32', callback=lambda i, nn, t, s: idle.append(i.copy()))
ins2.start(); time.sleep(1.5); ins2.stop(); ins2.close()
idle_aud = np.concatenate(idle)[:, 0] if idle else np.zeros(1)
np.save(os.path.join(OUT, "ftx_idle.npy"), idle_aud)
print("\n== SPECTRUM (spur/birdie check) ==")
band_bins(air_aud, fs, "AirSpy burst"); band_bins(ftx_aud, fs, "FTX burst"); band_bins(idle_aud, fs, "FTX idle ")
print("\n== ENVELOPE (compression check) ==")
envelope_stats(air_aud, fs, "AirSpy"); envelope_stats(ftx_aud, fs, "FTX   ")
print("\n== DECODE ==")
for tag, aud in [("AirSpy", air_aud), ("FTX", ftx_aud)]:
    r = RungLink(RUNG); res, info = r.receive_burst(aud, 1, fs=r.fs)
    ok = res[0].bits is not None and np.array_equal(res[0].bits, np.asarray(frames[0], int))
    snr = round(float(info.snr4k_db), 1) if info and info.snr4k_db == info.snr4k_db else None
    print(f"  {tag:>7}: {'OK' if ok else 'FAIL'}  SNR@4k {snr}")
# Distortion-aware SINR against the known TX waveform (the gap SNR above cannot see distortion).
from sinr_tools import ls_sinr, add_noise_to_sinr
print("\n== LS-SINR vs gap SNR (4 kHz convention) ==")
qa = ls_sinr(air_aud, base, rx_fs=fs)
qf = ls_sinr(ftx_aud, base, rx_fs=fs, noise_audio=idle_aud)
for tag, q in (("AirSpy", qa), ("FTX", qf)):
    print(f"  {tag:>7}: gap-SNR {q['snr4k_gap_db']:5.1f}  LS-SINR {q['sinr4k_db']:5.1f}  "
          f"distortion {q['dist_dbc']:6.1f} dBc  cfo {q['cfo_hz']:6.2f} Hz")
print("  (FTX LS-SINR far below its gap-SNR => the FTX adds in-band distortion the gap estimate hides)")
# SNR-matched controls: bring the clean AirSpy capture down to the FTX's numbers and decode.
print("\n== SNR-matched AirSpy controls ==")
for label, target in (("at FTX gap-SNR (noise only)", qf["snr4k_gap_db"]),
                      ("at FTX LS-SINR (noise+distortion as noise)", qf["sinr4k_db"])):
    if not np.isfinite(target):
        continue
    ok_n = 0
    for s in range(3):
        y = add_noise_to_sinr(air_aud, base, target, fs=fs, rng=np.random.default_rng(s))
        r = RungLink(RUNG); res, _ = r.receive_burst(y, 1, fs=r.fs)
        ok_n += int(res[0].bits is not None and np.array_equal(res[0].bits, np.asarray(frames[0], int)))
    print(f"  AirSpy {label:44s} target {target:5.1f} dB: {ok_n}/3 decode")
print("  Reading: decodes at FTX gap-SNR but FTX fails -> FTX-added distortion is the cause.")
print("           fails even at FTX gap-SNR          -> the TX chain / SNR itself is short (not FTX).")
for rig in (TXr, IX):
    if rc(rig, "t").stdout.strip() == "1": rc(rig, "T", "0")
print("PTT down:", rc(TXr, 't').stdout.strip(), rc(IX, 't').stdout.strip())
print("\nNext: plot the saved .npy constellations (add a scatter cell) and compare FTX vs AirSpy.")
