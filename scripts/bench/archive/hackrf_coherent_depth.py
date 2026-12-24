import sys, numpy as np
from pathlib import Path  # noqa: E402
sys.path.insert(0,str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
from fec.bp_decoder import BPDecoder; from fec.interleaver import Interleaver; from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig; from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from radio.hackrf_iq import complex_to_iq_bytes, iq_to_audio
from radio.soundcard import inject_snr4k
IQR=2000000; IF=4000.0; AFS=48000.0; PILOT=200000.0; SPS=20
code=LDPCCode.from_802_11n("1/2"); il=Interleaver(code.n,seed=1)
def mk(n_taps): 
    return OTALink(TurboLink(code,il,BPDecoder(code.H,max_iter=30,alpha=0.8),TurboLinkConfig(n_taps=n_taps,n_turbo=8)),PassbandModem(),OTALinkConfig(ls=16,m=16))
ref=mk(8); msg=np.random.default_rng(1).integers(0,2,code.k); _,META=ref.transmit(msg)
r=np.fromfile("/tmp/rx_freerun.iq",dtype=np.int8); r=r[:len(r)//2*2]; z=(r[0::2]+1j*r[1::2]).astype(complex)
Z=np.abs(np.fft.fft(z)); f=np.fft.fftfreq(z.size,1/IQR); m=np.abs(f-PILOT)<8000
k=int(np.argmax(np.where(m,Z,0))); cfo=float(f[k]-PILOT); zc=z*np.exp(-2j*np.pi*cfo*np.arange(z.size)/IQR)
bb=zc*np.exp(-2j*np.pi*PILOT*np.arange(z.size)/IQR); win=int(0.02*IQR); c=np.cumsum(np.abs(bb)**2)
lp=(c[win:]-c[:-win])/win; onsets=np.where(np.diff((lp>0.3*lp.max()).astype(int))==1)[0]
clean=None
for onset in onsets[:6]:
    fs=onset+int(0.30*IQR); s1=fs+int(1.9*IQR)
    if s1>zc.size: continue
    aud=iq_to_audio(complex_to_iq_bytes(zc[fs:s1]),IQR,AFS,IF)
    try: res,info=ref.receive(aud,META,true_message=msg)
    except Exception: continue
    if np.array_equal(res.message_bits,msg): clean=aud; break
snrs=[8,4,2,0,-1,-2]; N=16
print("SNR@4k:        "+"  ".join(f"{s:+d}" for s in snrs))
for nt in [1,2,3,4]:
    ota=mk(nt); row=[]
    for snr in snrs:
        bad=0
        for t in range(N):
            noisy,_=inject_snr4k(clean,AFS,float(snr),sps=SPS,seed=400+t)
            try: rr,_=ota.receive(noisy,META,true_message=msg); bad+= not np.array_equal(rr.message_bits,msg)
            except Exception: bad+=1
        row.append(f"{bad:2d}/{N}")
    print(f"n_taps={nt}:      "+"  ".join(row))
# diagnose the high-SNR floor: at +8, are failures acquisition (bad metric/timing)?
print("\n+8 dB failure diagnosis (n_taps=2, N=24):")
ota=mk(2); g=None
for onset in onsets[:6]:
    fs=onset+int(0.30*IQR); s1=fs+int(1.9*IQR)
    if s1<=zc.size:
        a=iq_to_audio(complex_to_iq_bytes(zc[fs:s1]),IQR,AFS,IF)
        rr,gi=ota.receive(a,META,true_message=msg)
        if np.array_equal(rr.message_bits,msg): g=gi; break
mets=[];cfos=[]
for t in range(24):
    noisy,_=inject_snr4k(clean,AFS,8.0,sps=SPS,seed=1400+t)
    rr,info=ota.receive(noisy,META,true_message=msg); ok=np.array_equal(rr.message_bits,msg)
    if not ok: mets.append(info.metric); cfos.append(info.cfo_hz)
print(f"  genie: metric {g.metric:.3f} cfo {g.cfo_hz:+.2f}")
print(f"  failures: {len(mets)}/24  metrics {[round(x,3) for x in mets]}  cfos {[round(x,1) for x in cfos]}")
