#!/usr/bin/env python3
"""E1 — HackRF store-and-forward channel injector, VALIDATED on the 3-node bench (2026-08).

clone(local) TX modem frame -> Pro(Mac Mini) captures, applies a CCIR/Watterson channel in
software, re-transmits -> NESDR(Pi, rtl_sdr cu8) RX -> decode. Puts a controlled, repeatable
ionospheric-style channel in the REAL-RF path (the rung between the flat bench and real radios).

Usage:  python hackrf_channel_injector_e1.py <profile> <snr@4k>   e.g. `good 20`, `flutter 18`
        profile in {good,moderate,poor,flutter,disturbed,pactor4,flat}.

Validated results (BER 0, real RF): good @+16.9, moderate @+17.5, flutter @+11.6 dB.
KEY: the receiver uses n_taps=8 (auto_taps) so the CCIR MULTIPATH echoes are spanned (n_taps=2,
right for the flat bench, cannot span 'good's ~1.2-symbol echo). Nodes: clone=local,
Pro=user@192.0.2.31, NESDR=bench@bench1.local. Switch HackRFs to HackRF mode with hackrf_recover.py.
"""
import sys, subprocess, time
import numpy as np
from scipy.signal import resample_poly, hilbert
from pathlib import Path  # noqa: E402
sys.path.insert(0,str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
from fec.bp_decoder import BPDecoder; from fec.interleaver import Interleaver; from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig; from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from channel_sim import get_profile; from channel_sim.watterson import WattersonChannel
from radio.soundcard import inject_snr4k
from radio.hackrf_iq import complex_to_iq_bytes, iq_to_audio
IQR=2000000; IF=4000.0; AFS=48000.0; PILOT=200000.0
MINI="user@192.0.2.31"; BP="/opt/homebrew/bin"; PI="bench@bench1.local"; DN=subprocess.DEVNULL
PROFILE=sys.argv[1] if len(sys.argv)>1 else "good"; SNR=float(sys.argv[2]) if len(sys.argv)>2 else 20.0
code=LDPCCode.from_802_11n("1/2"); il=Interleaver(code.n,seed=1); dec=BPDecoder(code.H,max_iter=30,alpha=0.8)
ota=OTALink(TurboLink(code,il,dec,TurboLinkConfig(n_taps=8,n_turbo=8,auto_taps=True)),PassbandModem(),OTALinkConfig(ls=16,m=16))
msg=np.random.default_rng(1).integers(0,2,code.k); tx_audio,META=ota.transmit(msg); tx_audio=np.asarray(tx_audio,float)

def to_iq(audio):
    up=resample_poly(audio,125,3); fz=up*np.exp(2j*np.pi*IF*np.arange(up.size)/IQR); fz=fz/np.max(np.abs(fz))*0.4
    pil=0.4*np.exp(2j*np.pi*PILOT*np.arange(int(0.3*IQR))/IQR); return np.concatenate([pil,fz])
def coarse(z):
    Z=np.abs(np.fft.fft(z)); f=np.fft.fftfreq(z.size,1/IQR); m=np.abs(f-PILOT)<8000
    k=int(np.argmax(np.where(m,Z,0))); cfo=float(f[k]-PILOT); return z*np.exp(-2j*np.pi*cfo*np.arange(z.size)/IQR), cfo
def onsets(zc):
    bb=zc*np.exp(-2j*np.pi*IF*np.arange(zc.size)/IQR); win=int(0.02*IQR); c=np.cumsum(np.abs(bb)**2)
    lp=(c[win:]-c[:-win])/win; return np.where(np.diff((lp>0.3*lp.max()).astype(int))==1)[0]
def run_tx(iq,path): open(path,"wb").write(complex_to_iq_bytes(np.concatenate([iq,np.zeros(iq.size,complex)])))

def hop_clone_to_pro(iq,ncap):
    run_tx(iq,"/tmp/e1_h1.iq")
    subprocess.run(["pkill","-f","hackrf_transfer -t"],stdout=DN,stderr=DN); time.sleep(0.4)
    p=subprocess.Popen(["hackrf_transfer","-t","/tmp/e1_h1.iq","-R","-f","915000000","-s","2000000","-x","40","-a","0"],stdout=DN,stderr=DN); time.sleep(1.3)
    subprocess.run(["ssh","-o","BatchMode=yes",MINI,f"{BP}/hackrf_transfer -r /tmp/j.iq -f 915000000 -s 2000000 -l 32 -g 24 -a 0 -n 3000000"],stdout=DN,stderr=DN)
    subprocess.run(["ssh","-o","BatchMode=yes",MINI,f"{BP}/hackrf_transfer -r /tmp/e1_h1rx.iq -f 915000000 -s 2000000 -l 32 -g 24 -a 0 -n {int(ncap*IQR)}"],stdout=DN,stderr=DN)
    subprocess.run(["pkill","-INT","-f","hackrf_transfer -t"],stdout=DN,stderr=DN); time.sleep(0.2); subprocess.run(["pkill","-9","-f","hackrf_transfer -t"],stdout=DN,stderr=DN)
    try: p.wait(timeout=3)
    except Exception: p.kill()
    subprocess.run(["scp","-q",f"{MINI}:/tmp/e1_h1rx.iq","/tmp/e1_h1rx.iq"],stdout=DN,stderr=DN)
    r=np.fromfile("/tmp/e1_h1rx.iq",dtype=np.int8); r=r[:len(r)//2*2]; return coarse((r[0::2]+1j*r[1::2]).astype(complex))

def hop_pro_to_nesdr(iq,ncap):
    run_tx(iq,"/tmp/e1_h2.iq"); subprocess.run(["scp","-q","/tmp/e1_h2.iq",f"{MINI}:/tmp/e1_h2.iq"],stdout=DN,stderr=DN)
    subprocess.run(["ssh","-o","BatchMode=yes",MINI,"pkill -f 'hackrf_transfer -t'"],stdout=DN,stderr=DN); time.sleep(0.4)
    tx=subprocess.Popen(["ssh","-o","BatchMode=yes",MINI,f"{BP}/hackrf_transfer -t /tmp/e1_h2.iq -R -f 915000000 -s 2000000 -x 40 -a 0"],stdout=DN,stderr=DN); time.sleep(1.3)
    subprocess.run(["ssh","-o","BatchMode=yes",PI,f"rtl_sdr -f 915000000 -s 2000000 -g 40 -n {int(ncap*IQR)} /tmp/e1_h2rx.bin"],stdout=DN,stderr=DN)
    subprocess.run(["ssh","-o","BatchMode=yes",MINI,"pkill -INT -f 'hackrf_transfer -t'; sleep 0.2; pkill -9 -f 'hackrf_transfer -t'"],stdout=DN,stderr=DN)
    try: tx.wait(timeout=3)
    except Exception: tx.kill()
    subprocess.run(["scp","-q",f"{PI}:/tmp/e1_h2rx.bin","/tmp/e1_h2rx.bin"],stdout=DN,stderr=DN)
    r=np.fromfile("/tmp/e1_h2rx.bin",dtype=np.uint8); r=r[:len(r)//2*2]
    z=((r[0::2].astype(np.float64)-127.5)+1j*(r[1::2].astype(np.float64)-127.5))/127.5; return coarse(z)

def extract_decode(zc,verify=True):
    for onset in onsets(zc)[:8]:
        fs=onset+int(0.30*IQR); s1=fs+int((tx_audio.size/AFS+0.5)*IQR)
        if s1>zc.size: continue
        aud=iq_to_audio(complex_to_iq_bytes(zc[fs:s1]),IQR,AFS,IF)
        if not verify: return aud
        try: res,info=ota.receive(aud,META,true_message=msg)
        except Exception: continue
        if np.array_equal(res.message_bits,msg): return aud,info.snr4k_db
    return (None,None) if verify else None

print(f"=== E1 store-and-forward: clone TX -> Pro CHANNEL['{PROFILE}'] -> NESDR RX (SNR@4k {SNR:+.0f}) ===",flush=True)
zc1,cfo1=hop_clone_to_pro(to_iq(tx_audio),8.0)
h1=extract_decode(zc1,verify=True)
if h1[0] is None: print("hop1 (clone->Pro): no clean frame captured"); sys.exit(1)
frame_audio,snr1=h1; print(f"[hop1] clone->Pro OK, SNR {snr1:+.1f}dB, cfo {cfo1:+.0f}Hz",flush=True)
# apply the CCIR channel to the captured passband audio (analytic -> Watterson -> real) + AWGN
if PROFILE=='flat':
    dist,_=inject_snr4k(frame_audio,AFS,SNR,sps=20,seed=12); print('[chan] FLAT (no Watterson) + AWGN',flush=True)
else:
    P=get_profile(PROFILE); an=hilbert(frame_audio)
    faded=WattersonChannel(P,fs=AFS,rng=np.random.default_rng(11)).apply(an)
    dist,_=inject_snr4k(np.real(faded),AFS,SNR,sps=20,seed=12); print('[chan] applied '+PROFILE+' + AWGN',flush=True)
zc2,cfo2=hop_pro_to_nesdr(to_iq(dist),8.0)
print(f"[hop2] Pro->NESDR captured, cfo {cfo2:+.0f}Hz",flush=True)
r2=extract_decode(zc2,verify=True)
if r2[0] is not None: print(f"\n*** E1 DECODE through emulated '{PROFILE}': BER 0, SNR {r2[1]:+.1f}dB ***")
else: print(f"\nE1: no decode through emulated '{PROFILE}' (mode/channel limit or a hop issue)")
