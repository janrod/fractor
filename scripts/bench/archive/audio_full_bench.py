#!/usr/bin/env python3
"""Comprehensive on-cable test of every mode that HAS a real-audio path, + compression.
  A) BPSK turbo (OTALink) over the Digirig cable: clean capture + offline SNR sweep.
  B) Compression (arq.compression) on a realistic ham payload: ratio + byte-exact
     round-trip, and the effective throughput it buys the top on-cable mode.
The QAM ceiling (16/64-QAM) has no passband-audio chain (symbol-rate sim only), so it
is reported, not run. Usage: audio_full_test.py <wavdir>"""
import os, sys, wave
import numpy as np
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from modem.snr import estimate_snr4k_db
from radio.hardware import TwoCardLink
from radio.soundcard import inject_snr4k
from arq import compression

WAVD = sys.argv[1]; os.makedirs(WAVD, exist_ok=True)

def save(name, x, fs):
    pcm = np.clip(np.round(np.asarray(x, float) * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(f"{WAVD}/{name}", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(int(fs)); w.writeframes(pcm.tobytes())

# ---------- Build the BPSK turbo audio link ----------
code = LDPCCode.from_802_11n("1/2")
il = Interleaver(code.n, seed=1)
dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
turbo = TurboLink(code, il, dec, TurboLinkConfig(n_taps=8, n_turbo=8))
ota = OTALink(turbo, PassbandModem(), OTALinkConfig(ls=16, m=16))
fs = ota.pm.audio_fs
rng = np.random.default_rng(1)
msg = rng.integers(0, 2, code.k)
audio, meta = ota.transmit(msg)
print(f"[A] BPSK turbo | k={code.k} info bits | carrier {ota.pm.carrier_hz:.0f} Hz | "
      f"tx {len(audio)/fs:.2f}s @ {fs:.0f} Hz | ~803 bps effective", flush=True)

link = TwoCardLink(1, 2, fs=fs, device_fs=fs)
caps = {}
try:
    for a2b, leg in ((True, "A2B"), (False, "B2A")):
        rx = np.asarray(link.play_record(audio, a_to_b=a2b), float)
        caps[leg] = rx; save(f"bpsk_{leg}.wav", rx, fs)
        print(f"  captured {leg}: {len(rx)} smp", flush=True)
finally:
    link.close()

print("\n[A] BPSK turbo — offline SNR sweep over the real capture:", flush=True)
for leg, rx in caps.items():
    print(f"--- {leg} ---", flush=True)
    for snr in (None, 20, 14, 10, 8, 6, 3, 0):
        y = rx if snr is None else inject_snr4k(rx, fs, snr, seed=1)[0]
        try:
            res, info = ota.receive(y, meta, true_message=msg)
            ber = float(np.mean(res.message_bits != msg))
            tag = "clean" if snr is None else f"SNR@4k {snr:+d}"
            print(f"  {tag:>12}: BER={ber:.1e} {'BIT-EXACT' if ber==0 else 'errors'} "
                  f"CFO={info.cfo_hz:+.1f} SNRest={info.snr4k_db:+.1f}", flush=True)
        except Exception as e:
            print(f"  {('clean' if snr is None else f'SNR@4k {snr:+d}'):>12}: EXC {e!r}", flush=True)

# ---------- Compression ----------
print("\n[B] Compression (arq.compression) on realistic payloads:", flush=True)
payloads = {
    "short ham msg": b"DE W1AW W1AW =73 QSL PSE K. Meeting Sat 1400Z on 14.070 MHz, confirm.",
    "winlink-ish": (b"From: KA1ABC\r\nTo: SMTP:ops@example.org\r\nSubject: Status\r\n\r\n"
                    b"All stations nominal. Battery 13.8V, solar OK. Next sked 0200Z. "
                    b"Traffic: 3 msgs pending relay via NTS. 73\r\n") * 3,
    "repetitive": b"CQ CQ CQ DE KA1ABC KA1ABC KA1ABC PSE K " * 20,
}
for name, data in payloads.items():
    blob = compression.compress(data)
    back = compression.decompress(blob)
    ratio = len(data) / len(blob)
    ok = back == data
    eff = 803.0 * ratio
    print(f"  {name:14s}: {len(data):4d}B -> {len(blob):4d}B  ratio {ratio:.2f}x  "
          f"roundtrip={'OK' if ok else 'FAIL'}  -> ~{eff:.0f} effective bps on BPSK-turbo", flush=True)
print("\nDONE", flush=True)
