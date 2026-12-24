#!/usr/bin/env python3
"""QRM whiten validation — the RELIABLE surface: real Fractor + real carrier, clean timing.

Take a clean signal-alone capture (real TX-500 Fractor, decodes on its own) and a carrier-alone
capture (real FTX-1F CW, with its real drift), combine them in the audio domain at a controlled
SIR, and decode with prewhitening (OTALinkConfig.whiten_qrm) OFF vs ON. This avoids the
two-radio-simultaneous timing artifact (see live_qrm_sweep.py) while keeping BOTH signals real.

Measured (docs/bench_results/qrm_bench_ftx1f.md): whiten OFF cliff ~0/-3 dB SIR, whiten ON
decodes to <=-15 dB SIR. Captures are session artifacts; regenerate with the airspyhf_rx
commands in README.md. Usage: CAPDIR=<dir> SIGCAP=<sig.iq> CARCAP=<car.iq> python added_carrier_surface.py
"""
import os, sys, importlib.util
import numpy as np
from pathlib import Path  # noqa: E402
REPO = str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())); sys.path.insert(0, REPO)
FS, AFS = 768000, 48000
CAPDIR = os.environ.get("CAPDIR", ".")
SIG = os.path.join(CAPDIR, os.environ.get("SIGCAP", "frac_alone.iq"))
CAR = os.path.join(CAPDIR, os.environ.get("CARCAP", "car_p1.00.iq"))
TUNE = float(os.environ.get("TUNE", "-36"))  # SSB dial residual, Hz (per signal-alone auto-tune)

spec = importlib.util.spec_from_file_location("scd", os.path.join(REPO, "scripts/sdr_capture_decode.py"))
scd = importlib.util.module_from_spec(spec); spec.loader.exec_module(scd)
from arq.frame import Frame, FrameType
from fec.ldpc import LDPCCode; from fec.interleaver import Interleaver; from fec.bp_decoder import BPDecoder
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
PM = PassbandModem()

def make_ota(whiten):
    code = LDPCCode.from_802_11n("1/2")
    link = TurboLink(code, Interleaver(code.n, seed=1), BPDecoder(code.H, max_iter=30, alpha=0.8),
                     TurboLinkConfig(n_taps=2, n_turbo=8, auto_taps=True))
    return OTALink(link, PM, OTALinkConfig(ls=16, m=16, whiten_qrm=whiten)), code

o0, code = make_ota(False)
mb = Frame(type=FrameType.DATA, seq=1, payload=b"CQ DE FRACTOR").to_bits(code.k)
_, meta = o0.transmit(mb)
sig = scd.sdr_iq_to_audio(np.fromfile(SIG, np.complex64), FS, AFS, tune_hz=TUNE, usb=True)
car = np.resize(scd.sdr_iq_to_audio(np.fromfile(CAR, np.complex64), FS, AFS, tune_hz=TUNE, usb=True), sig.size)
sw = slice(int(1.5 * AFS), int(3.3 * AFS))

def bp(a, lo, hi, s=None):
    x = a if s is None else a[s]; X = np.fft.rfft(x * np.hanning(x.size)); f = np.fft.rfftfreq(x.size, 1 / AFS)
    return float(np.sum(np.abs(X[(f >= lo) & (f < hi)]) ** 2))

Ssig = bp(sig, 250, 2500, sw); Scar = bp(car, 1400, 1700)

def dec(aud, whiten):
    o, _ = make_ota(whiten)
    try:
        res, info = o.receive_burst(aud, meta, 1)
        fr = Frame.from_bits(res[0].message_bits) if res[0] is not None else None
        return ("OK" if (fr and fr.payload == b"CQ DE FRACTOR") else "fail"), info.frame_start
    except Exception:
        return "EXC", None

print(f"reliable surface: {os.path.basename(SIG)} + {os.path.basename(CAR)}")
print(f"{'SIR':>6} | {'whiten OFF':>16} | {'whiten ON':>16}")
r0 = dec(sig, False); print(f"{'nocar':>6} | {r0[0]:>6} st{str(r0[1]):>7} |")
for sir in (0, -3, -6, -9, -12, -15):
    alpha = np.sqrt(Ssig / Scar / 10 ** (sir / 10.0)); mix = sig + alpha * car
    off = dec(mix, False); on = dec(mix, True)
    print(f"{sir:+6d} | {off[0]:>6} st{str(off[1]):>7} | {on[0]:>6} st{str(on[1]):>7}")
