import sys, subprocess, time
import numpy as np
from scipy.signal import resample_poly
from pathlib import Path  # noqa: E402
sys.path.insert(0,str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from radio.hackrf_iq import complex_to_iq_bytes, iq_bytes_to_complex, iq_to_audio
from arq.frame import Frame, FrameType

IQR=2000000; IF=4000.0; AFS=48000.0; PILOT=200000.0
MINI="user@192.0.2.31"; BP="/opt/homebrew/bin"; DN=subprocess.DEVNULL
code=LDPCCode.from_802_11n("1/2"); il=Interleaver(code.n,seed=1); dec=BPDecoder(code.H,max_iter=30,alpha=0.8)
ota=OTALink(TurboLink(code,il,dec,TurboLinkConfig(n_taps=8,n_turbo=8)),PassbandModem(),OTALinkConfig(ls=16,m=16))
_,META=ota.transmit(np.zeros(code.k,int))          # payload-independent framing meta

def build_iq(bits, outfile):
    audio,_=ota.transmit(np.asarray(bits,int))
    up=resample_poly(np.asarray(audio,float),125,3)
    fz=up*np.exp(2j*np.pi*IF*np.arange(up.size)/IQR); fz=fz/np.max(np.abs(fz))*0.4
    npil=int(0.3*IQR); pil=0.4*np.exp(2j*np.pi*PILOT*np.arange(npil)/IQR)
    frame=np.concatenate([pil,fz]); sil=np.zeros(frame.size,complex)   # +50% silence = 50% duty
    open(outfile,"wb").write(complex_to_iq_bytes(np.concatenate([frame,sil])))

def tx_start(dev, iqfile):
    if dev=="clone":
        return subprocess.Popen(["hackrf_transfer","-t",iqfile,"-R","-f","915000000","-s","2000000","-x","40","-a","0"],stdout=DN,stderr=DN)
    return subprocess.Popen(["ssh","-o","BatchMode=yes",MINI,f"{BP}/hackrf_transfer -t {iqfile} -R -f 915000000 -s 2000000 -x 40 -a 0"],stdout=DN,stderr=DN)

def tx_stop(dev,p):
    if dev=="clone": subprocess.run(["pkill","-INT","-f","hackrf_transfer -t"],stdout=DN,stderr=DN); time.sleep(0.3); subprocess.run(["pkill","-9","-f","hackrf_transfer -t"],stdout=DN,stderr=DN)
    else: subprocess.run(["ssh","-o","BatchMode=yes",MINI,"pkill -INT -f 'hackrf_transfer -t'; sleep 0.3; pkill -9 -f 'hackrf_transfer -t'; true"],stdout=DN,stderr=DN)
    try: p.wait(timeout=3)
    except Exception: p.kill()

def rx_capture(dev):
    if dev=="pro":
        subprocess.run(["ssh","-o","BatchMode=yes",MINI,f"{BP}/hackrf_transfer -r /tmp/junk.iq -f 915000000 -s 2000000 -l 32 -g 24 -a 0 -n 3000000"],stdout=DN,stderr=DN)   # warm-up (#1438)
        subprocess.run(["ssh","-o","BatchMode=yes",MINI,f"{BP}/hackrf_transfer -r /tmp/rx.iq -f 915000000 -s 2000000 -l 32 -g 24 -a 0 -n 16000000"],stdout=DN,stderr=DN)
        subprocess.run(["scp","-q",f"{MINI}:/tmp/rx.iq","/tmp/rx.iq"],stdout=DN,stderr=DN)
    else:  # clone (local), first-run (#624)
        subprocess.run(["hackrf_transfer","-r","/tmp/rx.iq","-f","915000000","-s","2000000","-l","32","-g","24","-a","0","-n","16000000"],stdout=DN,stderr=DN)
    return "/tmp/rx.iq"

def stream_decode(capfile):
    r=np.fromfile(capfile,dtype=np.int8); r=r[:len(r)//2*2]; z=(r[0::2]+1j*r[1::2]).astype(complex)
    if z.size<int(3*IQR): return None,None
    Z=np.abs(np.fft.fft(z)); f=np.fft.fftfreq(z.size,1/IQR); m=np.abs(f-PILOT)<6000
    k=int(np.argmax(np.where(m,Z,0))); cfo=float(f[k]-PILOT)
    zc=z*np.exp(-2j*np.pi*cfo*np.arange(z.size)/IQR)
    bb=zc*np.exp(-2j*np.pi*PILOT*np.arange(z.size)/IQR); win=int(0.02*IQR); c=np.cumsum(bb)
    lp=np.abs((c[win:]-c[:-win])/win)**2; high=(lp>0.3*lp.max()).astype(int); onsets=np.where(np.diff(high)==1)[0]
    for onset in onsets[:6]:
        fs=onset+int(0.30*IQR); frame=zc[fs:fs+int(1.7*IQR)]
        if frame.size<int(1.5*IQR): continue
        for extra in np.arange(-120,121,10.0):
            fr2=frame*np.exp(-2j*np.pi*extra*np.arange(frame.size)/IQR)
            try: res,info=ota.receive(iq_to_audio(complex_to_iq_bytes(fr2),IQR,AFS,IF),META)
            except Exception: continue
            fr=Frame.from_bits(res.message_bits)     # CRC validates
            if fr is not None: return fr, info.snr4k_db
    return None,None

def send(tx_dev, rx_dev, frame, label):
    print(f"  {label}: {tx_dev} --[{frame.type.name}]--> {rx_dev} ...", flush=True)
    build_iq(frame.to_bits(code.k), "/tmp/hs_tx.iq")
    txfile="/tmp/hs_tx.iq"
    if tx_dev=="pro":
        subprocess.run(["scp","-q","/tmp/hs_tx.iq",f"{MINI}:/tmp/hs_tx.iq"],stdout=DN,stderr=DN); txfile="/tmp/hs_tx.iq"
    for attempt in range(2):
        p=tx_start(tx_dev, txfile); time.sleep(1.3)
        cap=rx_capture(rx_dev); tx_stop(tx_dev,p)
        rx,snr=stream_decode(cap)
        if rx is not None:
            print(f"     -> decoded {rx.type.name}"+(f" payload={rx.payload!r}" if rx.payload else "")+f"  (SNR {snr:+.1f} dB)", flush=True)
            return rx
        print("     -> no decode, retry", flush=True)
    return None

print("=== Fractor ARQ handshake over two HackRFs (915 MHz) ===")
ok=True
r=send("clone","pro", Frame(FrameType.CONNECT, seq=0), "1) CONNECT"); ok &= (r is not None and r.type is FrameType.CONNECT)
r=send("pro","clone", Frame(FrameType.CONNECT_ACK), "2) CONNECT_ACK"); ok &= (r is not None and r.type is FrameType.CONNECT_ACK)
MSG=b"CQ DE FRACTOR -- first ARQ handshake over the air 73"
r=send("clone","pro", Frame(FrameType.DATA, seq=0, payload=MSG), "3) DATA"); ok &= (r is not None and r.type is FrameType.DATA and r.payload==MSG)
r=send("pro","clone", Frame(FrameType.ACK, ack_seq=0), "4) ACK"); ok &= (r is not None and r.type is FrameType.ACK)
print("\n=== HANDSHAKE", "COMPLETE ✅ (CONNECT/ACK + message delivered bit-exact both ways)" if ok else "INCOMPLETE ❌","===")
