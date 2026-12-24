"""Last try: 5W + lowered Mac card volume. Dual capture (AirSpy control + FTX),
16QAM rungs + 8PSK control. Report both decodes, FTX RXpk, clip%, rms.
Overload theory predicts: lower level -> 16QAM window opens on the FTX."""
import subprocess, time, threading, sys, os, importlib.util
import numpy as np, sounddevice as sd
sys.path.insert(0, ".")
spec = importlib.util.spec_from_file_location("scd", "scripts/sdr_capture_decode.py")
scd = importlib.util.module_from_spec(spec); spec.loader.exec_module(scd)
from arq.phy import RungLink
FC = "28.580"; SFS = "768000"; SFSf = 768000; TUNE = -35.0
IQD = os.environ.get("IQDIR", "/tmp/qam_iq")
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
rng = np.random.default_rng(50505)
def frames_for(rl, n): return [rng.integers(0, 2, rl.k).tolist() for _ in range(n)]
def dual(idx, tag):
    rl = RungLink(idx); frames = frames_for(rl, 1)
    base = np.asarray(rl.transmit_burst(frames), np.float32); base = base / np.max(np.abs(base)) * 0.9
    dur = len(base) / fs; capsecs = dur + 6.0
    cap = os.path.join(IQD, f"{tag}.iq")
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
    w = int(0.1 * fs); env = np.array([np.sqrt(np.mean(a[i:i+w]**2)) for i in range(0, a.size - w, w)])
    tpk = int(np.argmax(env)) * w if env.size else 0
    seg = a[max(0, tpk - fs):tpk + 3 * fs]
    clipfrac = float(np.mean(np.abs(seg) > 0.95)) * 100 if seg.size else 0.0
    r1 = RungLink(idx); resF, infoF = r1.receive_burst(a, 1, fs=r1.fs)
    okF = resF[0].bits is not None and np.array_equal(resF[0].bits, np.asarray(frames[0], int))
    snrF = round(float(infoF.snr4k_db), 1) if infoF and infoF.snr4k_db == infoF.snr4k_db else None
    iq = np.fromfile(cap, np.complex64); aud = scd.sdr_iq_to_audio(iq, SFSf, rl.fs, tune_hz=TUNE, usb=True)
    r2 = RungLink(idx); resA, infoA = r2.receive_burst(aud, 1, fs=r2.fs)
    okA = resA[0].bits is not None and np.array_equal(resA[0].bits, np.asarray(frames[0], int))
    snrA = round(float(infoA.snr4k_db), 1) if infoA and infoA.snr4k_db == infoA.snr4k_db else None
    try: os.remove(cap)
    except Exception: pass
    return okA, snrA, okF, snrF, float(np.abs(a).max()), clipfrac
rc(IX, "L", "AGC", "0"); rc(IX, "L", "PREAMP", "20"); rc(IX, "L", "RF", "1.0")
print("5W + lowered card vol | AirSpy control + FTX | AGC off/AMP2 | 3 trials")
print(f"{'rung':>5} {'name':>28}  AirSpy   FTX      FTXpk  clip%")
for idx in [3, 2, 1, 0]:
    rl = RungLink(idx)
    for t in range(3):
        try:
            okA, snrA, okF, snrF, pk, cf = dual(idx, f"r{idx}_t{t}")
            print(f"{idx:>5} {rl.name:>28}  {('OK' if okA else 'x')}/{str(snrA):>5}  "
                  f"{('OK' if okF else 'x')}/{str(snrF):>5}  {pk:.2f}   {cf:.1f}%", flush=True)
        except Exception as e:
            print(f"{idx:>5} {rl.name:>28}  ERROR {type(e).__name__}: {e}", flush=True)
        if rc(TXr, "t").stdout.strip() == "1": rc(TXr, "T", "0")
for rig in (TXr, IX):
    if rc(rig, "t").stdout.strip() == "1": rc(rig, "T", "0")
print("PTT down:", rc(TXr, 't').stdout.strip(), rc(IX, 't').stdout.strip())
