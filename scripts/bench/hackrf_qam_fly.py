import os, sys, subprocess, time
import numpy as np
from scipy.signal import resample_poly
from pathlib import Path  # noqa: E402
sys.path.insert(0,str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
from modem.turbo_qam import build_qam_link, QAMTurboConfig
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from radio.hackrf_iq import complex_to_iq_bytes, iq_to_audio
IQR=2000000; IF=4000.0; AFS=48000.0; PILOT=200000.0
MINI="user@192.0.2.31"; BP="/opt/homebrew/bin"; DN=subprocess.DEVNULL
# Carrier: default 915 MHz; FRACTOR_FREQ=2450000000 runs the E1 2.4 GHz phase-noise bookend
# (Pro=HackRF RX only — the NESDR can't RX 2.4 GHz; same amp-off / distance safety as 915).
FREQ=os.environ.get("FRACTOR_FREQ","915000000")

def fly(cst,rate,tag):
    link=build_qam_link(QAMTurboConfig(constellation=cst,code_rate=rate))
    ota=OTALink(link,PassbandModem(),OTALinkConfig(ls=16,m=16))
    msg=np.random.default_rng(3).integers(0,2,link.code.k)
    audio,meta=ota.transmit(msg)
    up=resample_poly(np.asarray(audio,float),125,3); fz=up*np.exp(2j*np.pi*IF*np.arange(up.size)/IQR); fz=fz/np.max(np.abs(fz))*0.4
    npil=int(0.3*IQR); pil=0.4*np.exp(2j*np.pi*PILOT*np.arange(npil)/IQR)
    frame=np.concatenate([pil,fz]); open("/tmp/qam_dc.iq","wb").write(complex_to_iq_bytes(np.concatenate([frame,np.zeros(frame.size,complex)])))
    subprocess.run(["pkill","-f","hackrf_transfer -t"],stdout=DN,stderr=DN); time.sleep(0.4)
    p=subprocess.Popen(["hackrf_transfer","-t","/tmp/qam_dc.iq","-R","-f",FREQ,"-s","2000000","-x","40","-a","0"],stdout=DN,stderr=DN)
    time.sleep(1.3)
    subprocess.run(["ssh","-o","BatchMode=yes",MINI,f"{BP}/hackrf_transfer -r /tmp/j.iq -f {FREQ} -s 2000000 -l 32 -g 24 -a 0 -n 3000000"],stdout=DN,stderr=DN)
    subprocess.run(["ssh","-o","BatchMode=yes",MINI,f"{BP}/hackrf_transfer -r /tmp/qamrx.iq -f {FREQ} -s 2000000 -l 32 -g 24 -a 0 -n {int(8*IQR)}"],stdout=DN,stderr=DN)
    subprocess.run(["pkill","-INT","-f","hackrf_transfer -t"],stdout=DN,stderr=DN); time.sleep(0.2); subprocess.run(["pkill","-9","-f","hackrf_transfer -t"],stdout=DN,stderr=DN)
    try: p.wait(timeout=3)
    except Exception: p.kill()
    subprocess.run(["scp","-q",f"{MINI}:/tmp/qamrx.iq","/tmp/qamrx.iq"],stdout=DN,stderr=DN)
    r=np.fromfile("/tmp/qamrx.iq",dtype=np.int8); r=r[:len(r)//2*2]; z=(r[0::2]+1j*r[1::2]).astype(complex)
    Z=np.abs(np.fft.fft(z)); f=np.fft.fftfreq(z.size,1/IQR); m=np.abs(f-PILOT)<8000
    k=int(np.argmax(np.where(m,Z,0))); cfo=float(f[k]-PILOT); c0=f[k]
    skirt=Z[np.abs(f-c0)<50].sum()/Z[np.abs(f-c0)<2000].sum()
    zc=z*np.exp(-2j*np.pi*cfo*np.arange(z.size)/IQR)
    bb=zc*np.exp(-2j*np.pi*PILOT*np.arange(z.size)/IQR); win=int(0.02*IQR); c=np.cumsum(np.abs(bb)**2)
    lp=(c[win:]-c[:-win])/win; onsets=np.where(np.diff((lp>0.3*lp.max()).astype(int))==1)[0]
    best=1.0; bsnr=float('nan')
    for onset in onsets[:8]:
        fs=onset+int(0.30*IQR); s1=fs+int((audio.size/AFS+0.4)*IQR)
        if s1>zc.size: continue
        aud=iq_to_audio(complex_to_iq_bytes(zc[fs:s1]),IQR,AFS,IF)
        try: res,info=ota.receive(aud,meta,true_message=msg)
        except Exception: continue
        ber=float(np.mean(res.message_bits!=msg))
        if ber<best: best=ber; bsnr=info.snr4k_db
        if ber==0: break
    print(f"{tag:16s} bits/sym={link.b} skirt {skirt:.2f} CFO {cfo:+.0f}Hz SNR {bsnr:+.1f}dB -> BER {best:.1e} {'*** BIT-EXACT ***' if best==0 else 'smeared'}",flush=True)

for cst,rate,tag in [("qpsk","1/2","QPSK r1/2"),("8psk","1/2","8PSK r1/2"),("16qam","1/2","16QAM r1/2"),("16qam","3/4","16QAM r3/4"),("64qam","2/3","64QAM r2/3"),("64qam","3/4","64QAM r3/4")]:
    fly(cst,rate,tag)
