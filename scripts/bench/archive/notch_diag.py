#!/usr/bin/env python3
"""Prove the audio PATH (USB interferers + tilt) is what blocks the modem, not the
modem itself: take the captured BPSK frame (acquisition already succeeded on A2B),
clean it offline (notch 1/2 kHz interferers, then also de-tilt), and re-decode.
If it decodes after cleaning -> the path is the sole blocker (fixable in hardware)."""
import sys, numpy as np
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
from scipy.signal import iirnotch, filtfilt, butter
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from radio.wav import read_wav

WAV = sys.argv[1] if len(sys.argv) > 1 else \
    "/private/tmp/claude-502/-Users-jan-rod-dev-fractor/699369d9-b0ba-45c2-b6ae-87a196b75cc6/scratchpad/bpsk_wav/bpsk_A2B.wav"

# rebuild the identical link/msg/meta (deterministic seeds) as the capture used
code = LDPCCode.from_802_11n("1/2")
il = Interleaver(code.n, seed=1)
dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
turbo = TurboLink(code, il, dec, TurboLinkConfig(n_taps=8, n_turbo=8))
ota = OTALink(turbo, PassbandModem(), OTALinkConfig(ls=16, m=16))
fs = ota.pm.audio_fs
msg = np.random.default_rng(1).integers(0, 2, code.k)
_, meta = ota.transmit(msg)

rx, wfs = read_wav(WAV)
rx = np.asarray(rx, float)
print(f"loaded {WAV.split('/')[-1]}  {rx.size} smp @ {wfs:.0f} Hz", flush=True)

def decode(y, label):
    try:
        res, info = ota.receive(y, meta, true_message=msg)
        ber = float(np.mean(res.message_bits != msg))
        print(f"  {label:28s}: BER={ber:.1e} {'BIT-EXACT' if ber==0 else 'errors'} "
              f"CFO={info.cfo_hz:+.1f} SNRest={info.snr4k_db:+.1f}", flush=True)
        return ber
    except Exception as e:
        print(f"  {label:28s}: EXC {e!r}", flush=True)
        return 1.0

def notch(y, f0, Q=30.0):
    b, a = iirnotch(f0/(fs/2), Q)
    return filtfilt(b, a, y)

print("baseline + progressive cleaning:", flush=True)
decode(rx, "as captured")
y = notch(rx, 1000.0)
decode(y, "notch 1 kHz")
y = notch(y, 2000.0)
decode(y, "notch 1+2 kHz")
y = notch(y, 3000.0)
y2 = notch(y, 500.0)
decode(y2, "notch .5/1/2/3 kHz")
# de-tilt: the path is ~high-pass; apply a gentle low-pass-ish inverse (1-pole) to flatten
b, a = butter(1, 1200/(fs/2), btype="low")
yt = filtfilt(b, a, y) * 3.0 + y   # crude low-freq boost to counter the high-pass tilt
decode(yt, "notches + de-tilt")
print("DONE", flush=True)
