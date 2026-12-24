"""MILESTONE: decode a Fractor frame through the FTX-1F's REAL receive chain.
TX-500 transmits; FTX-1F receives (concurrent streams); decode the recorded RX audio."""
import sys,time,subprocess,importlib.util
import numpy as np
from pathlib import Path  # noqa: E402
sys.path.insert(0,str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0,"/private/tmp/claude-501/-Users-user-Dev-fractor/cd5d8ac0-fa14-4989-9ed4-f0bb8c8fef61/scratchpad/twostation")
import concurrent_io as C
spec=importlib.util.spec_from_file_location("scd","scripts/sdr_capture_decode.py"); scd=importlib.util.module_from_spec(spec); spec.loader.exec_module(scd)
from arq.frame import Frame, FrameType
from fec.ldpc import LDPCCode; from fec.interleaver import Interleaver; from fec.bp_decoder import BPDecoder
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
PM=PassbandModem()
def make_ota():
    code=LDPCCode.from_802_11n("1/2")
    return OTALink(TurboLink(code,Interleaver(code.n,seed=1),BPDecoder(code.H,max_iter=30,alpha=0.8),TurboLinkConfig(n_taps=2,n_turbo=8,auto_taps=True)),PM,OTALinkConfig(ls=16,m=16)),code
o0,code=make_ota(); msg=Frame(type=FrameType.DATA,seq=1,payload=b"CQ DE FRACTOR").to_bits(code.k)
audio,meta=o0.transmit(msg); audio=np.asarray(audio,np.float32)
# TX-500 transmits Fractor; FTX-1F receives via concurrent streams
a=C.concurrent(audio, 5.5, play_delay=1.3, key=True)
st=C.run(C.TX,"t").stdout.strip(); print(f"TX-500 PTT after: {st!r} ({'SAFE' if st=='0' else 'DANGER'})")
w=int(0.1*48000); env=np.array([np.mean(a[i:i+w]**2) for i in range(0,a.size-w,w)]); tpk=int(np.argmax(env))*0.1
print(f"FTX-1F RX recording: {a.size/48000:.1f}s rms {np.sqrt(np.mean(a**2)):.4f} env-peak {tpk:.1f}s")
def dec(x):
    o,_=make_ota()
    try:
        res,info=o.receive_burst(x,meta,1); fr=Frame.from_bits(res[0].message_bits) if res[0] is not None else None
        ok=fr and fr.payload==b"CQ DE FRACTOR"
        return ("OK "+repr(fr.payload) if ok else ("bad "+repr(fr.payload) if fr else "no-frame")), round(info.cfo_hz,1), round(info.snr4k_db,1)
    except Exception as e: return f"EXC {type(e).__name__}",None,None
print("decode full          :",dec(a))
lo,hi=max(0,tpk-1.2),tpk+2.0; print(f"decode trim[{lo:.1f}:{hi:.1f}] :",dec(a[int(lo*48000):int(hi*48000)]))
