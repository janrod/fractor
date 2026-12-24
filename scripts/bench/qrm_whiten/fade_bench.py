"""Does prewhitening (whiten_qrm) regress on a frequency-selective Watterson fade?
The open risk: whitening flattens the channel's own frequency response the equalizer
estimates. Isolate it — wide equalizer (n_taps=8) so the delay spread isn't the bottleneck,
and test NO-CARRIER first (pure whiten-vs-fading), then with a carrier."""
from pathlib import Path  # noqa: E402
import sys; sys.path.insert(0,str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
import numpy as np
from arq.frame import Frame, FrameType
from fec.ldpc import LDPCCode; from fec.interleaver import Interleaver; from fec.bp_decoder import BPDecoder
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from channel_sim.profiles import make_profile, get_profile
PM=PassbandModem()
def make_ota(whiten, ntaps=8):
    code=LDPCCode.from_802_11n("1/2")
    link=TurboLink(code,Interleaver(code.n,seed=1),BPDecoder(code.H,max_iter=30,alpha=0.8),
                   TurboLinkConfig(n_taps=ntaps,n_turbo=8,auto_taps=True))
    return OTALink(link,PM,OTALinkConfig(ls=16,m=16,whiten_qrm=whiten)),code
o0,code=make_ota(False); mb=Frame(type=FrameType.DATA,seq=1,payload=b"CQ DE FRACTOR").to_bits(code.k)
audio,meta=o0.transmit(mb); audio=np.asarray(audio,float)
# pad so acquisition has lead/tail
audio=np.concatenate([np.zeros(int(0.3*PM.audio_fs)),audio,np.zeros(int(0.1*PM.audio_fs))])
def decode(aud,whiten):
    o,_=make_ota(whiten)
    try:
        res,info=o.receive_burst(aud,meta,1); fr=Frame.from_bits(res[0].message_bits) if res[0] is not None else None
        return fr is not None and fr.payload==b"CQ DE FRACTOR"
    except Exception: return False
def fade(profile,snr,seed):
    if profile=="flat":
        rng=np.random.default_rng(seed); S=np.mean(audio**2); nv=S/10**(snr/10.0)
        return audio+rng.normal(0,np.sqrt(nv),audio.size)
    ch=make_profile(profile, fs=PM.audio_fs, snr4k_db=snr, seed=seed, single_shot=True)
    return np.asarray(ch(audio),float)
import argparse; ap=argparse.ArgumentParser(); ap.add_argument("-N",type=int,default=12); ap.add_argument("--snr",type=float,default=12.0); a=ap.parse_args()
print(f"NO-CARRIER fade test (n_taps=8, SNR@4k {a.snr:+.0f} dB, N={a.N})  decode rate:")
print(f"{'profile':>10} ({'null-spacing':>12}) | {'whiten OFF':>10} | {'whiten ON':>9}")
for prof,ns in [("flat","—"),("ccir_good","2000 Hz"),("ccir_moderate","1000 Hz"),("ccir_poor","500 Hz")]:
    off=on=0
    for s in range(a.N):
        aud=fade(prof,a.snr,s)
        if decode(aud,False): off+=1
        if decode(aud,True):  on+=1
    print(f"{prof:>10} ({ns:>12}) | {off:>4}/{a.N}    | {on:>4}/{a.N}")
