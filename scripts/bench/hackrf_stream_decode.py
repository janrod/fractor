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
_,META=ota.transmit(msg)

r=np.fromfile("/tmp/rx.iq",dtype=np.int8); r=r[:len(r)//2*2]
z=(r[0::2]+1j*r[1::2]).astype(complex)
print(f"loaded {z.size/IQR:.1f}s")
# coarse CFO (narrow, CFO~0)
Z=np.abs(np.fft.fft(z)); f=np.fft.fftfreq(z.size,1/IQR)
m=np.abs(f-PILOT)<6000; k=int(np.argmax(np.where(m,Z,0))); cfo=float(f[k]-PILOT)
print(f"coarse CFO {cfo:+.0f} Hz")
t=np.arange(z.size)/IQR
zc=z*np.exp(-2j*np.pi*cfo*t)
# find frame onsets via pilot(+200k) power envelope
bb=zc*np.exp(-2j*np.pi*PILOT*np.arange(z.size)/IQR)
win=int(0.02*IQR); c=np.cumsum(bb); lp=np.abs((c[win:]-c[:-win])/win)**2
thr=0.3*lp.max(); high=(lp>thr).astype(int)
onsets=np.where(np.diff(high)==1)[0]
print(f"{len(onsets)} frame onsets at t=", [f'{o/IQR:.2f}' for o in onsets[:6]])
best=(1.0,None)
for onset in onsets[:6]:
    fs=onset+int(0.30*IQR)                    # skip the 0.3s +200k pilot
    frame=zc[fs:fs+int(1.7*IQR)]
    if frame.size<int(1.5*IQR): continue
    for extra in np.arange(-120,121,10.0):
        fr2=frame*np.exp(-2j*np.pi*extra*np.arange(frame.size)/IQR)
        aud=iq_to_audio(complex_to_iq_bytes(fr2),IQR,AFS,IF)
        try: res,info=ota.receive(aud,META,true_message=msg)
        except Exception: continue
        ber=float(np.mean(res.message_bits!=msg))
        if ber<best[0]: best=(ber,f'onset {onset/IQR:.2f}s extra {extra:+.0f}')
        if ber==0:
            print(f"\n*** BIT-EXACT: HackRF(clone) -> HackRF(Pro) ***  onset {onset/IQR:.2f}s, extra_cfo {extra:+.0f}, SNR {info.snr4k_db:+.1f} dB")
            sys.exit(0)
print(f"\nbest BER {best[0]:.1e} @ {best[1]}")
