import sys
import numpy as np
from pathlib import Path  # noqa: E402
sys.path.insert(0,str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from radio.hackrf_iq import complex_to_iq_bytes, iq_to_audio
IQR=2000000; IF=4000.0; AFS=48000.0; PILOT=200000.0
code=LDPCCode.from_802_11n("1/2"); il=Interleaver(code.n,seed=1); dec=BPDecoder(code.H,max_iter=30,alpha=0.8)
ota=OTALink(TurboLink(code,il,dec,TurboLinkConfig(n_taps=8,n_turbo=8)),PassbandModem(),OTALinkConfig(ls=16,m=16))
msg=np.random.default_rng(1).integers(0,2,code.k)
ideal_stream, META = ota.turbo.modulate(msg)   # ideal TX turbo symbols + meta
ideal_stream=np.asarray(ideal_stream,dtype=complex)
n=int(META["n"]); sps=ota.pm.sps

# --- genie-acquire the REAL-RF symbols from a clean OTA capture (/tmp/rx.iq) ---
r=np.fromfile("/tmp/rx.iq",dtype=np.int8); r=r[:len(r)//2*2]; z=(r[0::2]+1j*r[1::2]).astype(complex)
Z=np.abs(np.fft.fft(z)); f=np.fft.fftfreq(z.size,1/IQR); m=np.abs(f-PILOT)<6000
k0=int(np.argmax(np.where(m,Z,0))); cfo=float(f[k0]-PILOT); zc=z*np.exp(-2j*np.pi*cfo*np.arange(z.size)/IQR)
bb=zc*np.exp(-2j*np.pi*PILOT*np.arange(z.size)/IQR); win=int(0.02*IQR); c=np.cumsum(bb)
lp=np.abs((c[win:]-c[:-win])/win)**2; onsets=np.where(np.diff((lp>0.3*lp.max()).astype(int))==1)[0]
real_y=None
for onset in onsets[:6]:
    fs=onset+int(0.30*IQR); fr=zc[fs:fs+int(1.7*IQR)]
    if fr.size<int(1.5*IQR): continue
    for extra in np.arange(-120,121,10.0):
        aud=iq_to_audio(complex_to_iq_bytes(fr*np.exp(-2j*np.pi*extra*np.arange(fr.size)/IQR)),IQR,AFS,IF)
        try: mf,info=ota.acquire(aud)
        except Exception: continue
        if ota.cfg.fine_cfo:
            try: mf,info.cfo_hz=ota._refine_cfo(aud,mf,META,info)
            except Exception: pass
        pos=info.frame_start+sps*np.arange(n)
        if pos[-1]>=mf.size-1: continue
        y=ota._interp(mf,pos)
        res=ota.turbo.demodulate(y,META,true_message=msg)
        if np.array_equal(res.message_bits,msg): real_y=y; print(f"genie-acquired real-RF symbols: baseline BER 0 (CFO {info.cfo_hz:+.1f} Hz)"); break
    if real_y is not None: break
if real_y is None: print("could not genie-acquire a clean frame"); sys.exit(1)
# baseline ideal
resi=ota.turbo.demodulate(ideal_stream,META,true_message=msg)
print(f"ideal symbols: baseline BER {np.mean(resi.message_bits!=msg):.3f}\n")

def sweep(S,label,N=25):
    S=np.asarray(S,complex); Es=float(np.mean(np.abs(S)**2)); out=[]
    for esn0 in ESN0:
        sig2=Es/10**(esn0/10.0); fails=0
        for t in range(N):
            rng=np.random.default_rng(1000+t)
            noisy=S+np.sqrt(sig2/2)*(rng.standard_normal(S.size)+1j*rng.standard_normal(S.size))
            res=ota.turbo.demodulate(noisy,META,noise_var=sig2,true_message=msg)
            fails+=int(not np.array_equal(res.message_bits,msg))
        out.append(fails/N)
    print(f"{label:>20}: "+"  ".join(f"{x:.2f}" for x in out))
    return out

ESN0=[8,6,5,4,3,2,1,0,-1,-2]
print("Es/N0 (dB):        "+"  ".join(f"{e:>4}" for e in ESN0))
fi=sweep(ideal_stream,"IDEAL (sim)")
fr=sweep(real_y,"REAL-RF (genie acq)")
def thr(f):
    for e,x in zip(ESN0,f):
        if x<=0.5: last=e
    return next((e for e,x in zip(ESN0,f) if x>0.5), ESN0[-1])
def floor_e(fer):
    ok=[e for e,x in zip(ESN0,fer) if x==0.0]
    return min(ok) if ok else None
print(f"\nerror-free floor (FER 0):  ideal {floor_e(fi)} dB   real-RF {floor_e(fr)} dB")
gi=floor_e(fi); gr=floor_e(fr)
if gi is not None and gr is not None: print(f"real-RF genie-acquisition penalty vs ideal: {gr-gi:+.0f} dB (the RF phase-noise/distortion cost with perfect acquisition)")
