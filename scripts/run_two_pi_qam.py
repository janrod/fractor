#!/usr/bin/env python3
"""QAM (QPSK / 16-QAM) over the real two-Pi passband link — the coherent speed ceiling
on hardware. Wraps a `QAMTurboLink` in `OTALink` (which duck-types its turbo link and
whose `PassbandModem` already upconverts complex symbols) and runs a frame each way.
Validated bit-exact both legs across two Pis: QPSK 1363, 16-QAM r1/2 2109, r3/4 3164
info bps @ +37 dB SNR. See docs/bench_results/audio_bench_2026-08-20.md.
"""
"""QAM (QPSK/16-QAM) over the real two-Pi passband link — the QAM ceiling on hardware."""
import subprocess, time, sys
import numpy as np, wave
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
from modem.turbo_qam import build_qam_link, QAMTurboConfig
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
FS=48000; HA,HB="bench1","bench2"
def wwrite(p,x):
    pcm=np.clip(np.round(np.asarray(x)*32767),-32768,32767).astype("<i2")
    with wave.open(p,"wb") as w: w.setnchannels(1);w.setsampwidth(2);w.setframerate(FS);w.writeframes(pcm.tobytes())
def wread(p):
    with wave.open(p,"rb") as w: raw=w.readframes(w.getnframes())
    return np.frombuffer(raw,"<i2").astype(float)/32767.0
def pi_pr(txh,rxh,audio):
    a=np.asarray(audio,float); a=a/np.max(np.abs(a))*0.9; wwrite("/tmp/tx.wav",a)
    subprocess.run(["scp","-q","/tmp/tx.wav",f"bench@{txh}.local:~/tx.wav"],check=True)
    dur=len(a)/FS
    r=subprocess.Popen(["ssh","-o","BatchMode=yes",f"bench@{rxh}.local",f"~/fractor-node/bin/python ~/node.py rec {dur+3:.1f} /tmp/rx.wav"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    subprocess.run(["ssh","-o","BatchMode=yes",f"bench@{txh}.local","~/fractor-node/bin/python ~/node.py play ~/tx.wav"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    r.wait(); subprocess.run(["scp","-q",f"bench@{rxh}.local:/tmp/rx.wav","/tmp/rx_pi.wav"],check=True)
    return wread("/tmp/rx_pi.wav")-np.mean(wread("/tmp/rx_pi.wav")), dur
for cst,rate in (("qpsk","1/2"),("16qam","1/2"),("16qam","3/4")):
    qam=build_qam_link(QAMTurboConfig(constellation=cst, code_rate=rate))
    ota=OTALink(qam, PassbandModem(), OTALinkConfig(ls=16,m=16))
    k=qam.code.k; msg=np.random.default_rng(1).integers(0,2,k)
    audio,meta=ota.transmit(msg)
    for tx,rx,leg in ((HA,HB,"1->2"),(HB,HA,"2->1")):
        rxa,dur=pi_pr(tx,rx,audio)
        try:
            res,info=ota.receive(rxa,meta,true_message=msg); ber=float(np.mean(res.message_bits!=msg))
            eff=k/dur
            print(f"{cst:6s} r{rate} {leg}: k={k} tx {dur:.2f}s ({eff:.0f} info bps) SNR {info.snr4k_db:+.1f} -> BER={ber:.1e} {'BIT-EXACT' if ber==0 else 'ERR'}",flush=True)
        except Exception as e:
            print(f"{cst} r{rate} {leg}: EXC {e!r}",flush=True)
print("DONE",flush=True)
