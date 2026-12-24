from pathlib import Path  # noqa: E402
import sys; sys.path.insert(0,str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
import numpy as np
from arq.frame import Frame, FrameType
from fec.ldpc import LDPCCode; from fec.interleaver import Interleaver; from fec.bp_decoder import BPDecoder
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from channel_sim.profiles import make_profile
PM=PassbandModem(); AFS=PM.audio_fs
def make_ota(whiten):
    code=LDPCCode.from_802_11n("1/2")
    link=TurboLink(code,Interleaver(code.n,seed=1),BPDecoder(code.H,max_iter=30,alpha=0.8),
                   TurboLinkConfig(n_taps=8,n_turbo=8,auto_taps=True))
    return OTALink(link,PM,OTALinkConfig(ls=16,m=16,whiten_qrm=whiten)),code
o0,code=make_ota(False); mb=Frame(type=FrameType.DATA,seq=1,payload=b"CQ DE FRACTOR").to_bits(code.k)
AUD,meta=o0.transmit(mb); AUD=np.concatenate([np.zeros(int(0.3*AFS)),np.asarray(AUD,float),np.zeros(int(0.1*AFS))])
Ssig=np.mean(np.asarray(AUD,float)**2)
def decode(aud,whiten):
    o,_=make_ota(whiten)
    try:
        res,info=o.receive_burst(aud,meta,1); fr=Frame.from_bits(res[0].message_bits) if res[0] is not None else None
        return fr is not None and fr.payload==b"CQ DE FRACTOR"
    except Exception: return False
def chan(prof,snr,seed,cs_db=None,foff=1500.0):
    if prof=="flat":
        rng=np.random.default_rng(seed); aud=AUD+rng.normal(0,np.sqrt(Ssig/10**(snr/10.0)),AUD.size)
    else:
        aud=np.asarray(make_profile(prof,fs=AFS,snr4k_db=snr,seed=seed,single_shot=True)(AUD),float)
    if cs_db is not None:  # add a steady co-channel carrier at C/S rel to mean signal power
        rng=np.random.default_rng(seed+9999); t=np.arange(aud.size)
        A=np.sqrt(2*Ssig*10**(cs_db/10.0)); aud=aud+A*np.cos(2*np.pi*foff*t/AFS+rng.uniform(0,2*np.pi))
    return aud
import argparse; ap=argparse.ArgumentParser(); ap.add_argument("-N",type=int,default=20); ap.add_argument("--mode",default="nocarrier"); a=ap.parse_args()
def rate(prof,snr,cs,N):
    off=sum(decode(chan(prof,snr,s,cs),False) for s in range(N)); on=sum(decode(chan(prof,snr,s,cs),True) for s in range(N)); return off,on
if a.mode=="nocarrier":
    print(f"NO-CARRIER SNR sweep (n_taps=8, N={a.N}) — decode rate OFF / ON:")
    print(f"{'SNR@4k':>7} | {'ccir_moderate':>16} | {'ccir_poor':>14}")
    for snr in (6,9,12,16,20):
        m=rate("ccir_moderate",snr,None,a.N); p=rate("ccir_poor",snr,None,a.N)
        print(f"{snr:+7d} | {m[0]:>3}/{a.N} / {m[1]:>3}/{a.N}    | {p[0]:>3}/{a.N} / {p[1]:>3}/{a.N}")
else:  # carrier on fading: does whiten still rescue?
    print(f"CARRIER-ON-FADING (n_taps=8, SNR@4k +16, N={a.N}) — decode rate OFF / ON:")
    print(f"{'C/S':>5} {'SIR':>5} | {'ccir_moderate':>16} | {'ccir_poor':>14}")
    for cs in (-6,0,6):
        m=rate("ccir_moderate",16,cs,a.N); p=rate("ccir_poor",16,cs,a.N)
        print(f"{cs:+5d} {-cs:+5d} | {m[0]:>3}/{a.N} / {m[1]:>3}/{a.N}    | {p[0]:>3}/{a.N} / {p[1]:>3}/{a.N}")
