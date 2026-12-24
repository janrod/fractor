"""Discriminating live QRM test: FTX-1F carrier at max power, CONTINUOUS over the receive
window; TX-500 Fractor scaled to sweep SIR; verify clean timing each capture (burst envelope
+ frame_start); decode whiten OFF vs ON. Both into dummies, fail-closed. TX codec = device 3."""
import subprocess,sys,time,os,importlib.util
import numpy as np
from pathlib import Path  # noqa: E402
B=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
DEV=3; FS,FC="768000","28.580"; FSf=768000
TX=["rigctl","-m","2050","-r","/dev/cu.usbserial-0003","-s","9600"]
IX=["rigctl","-m","1051","-r","/dev/cu.usbserial-0002","-s","38400"]
def run(c,*a,t=6):
    try: return subprocess.run(c+list(a),capture_output=True,text=True,timeout=t)
    except Exception as e: return subprocess.CompletedProcess(c,1,"",str(e))
spec=importlib.util.spec_from_file_location("scd","scripts/sdr_capture_decode.py"); scd=importlib.util.module_from_spec(spec); spec.loader.exec_module(scd)
from arq.frame import Frame, FrameType
from fec.ldpc import LDPCCode; from fec.interleaver import Interleaver; from fec.bp_decoder import BPDecoder
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
PM=PassbandModem()
def make_ota(whiten):
    code=LDPCCode.from_802_11n("1/2")
    return OTALink(TurboLink(code,Interleaver(code.n,seed=1),BPDecoder(code.H,max_iter=30,alpha=0.8),TurboLinkConfig(n_taps=2,n_turbo=8,auto_taps=True)),PM,OTALinkConfig(ls=16,m=16,whiten_qrm=whiten)),code
o0,code=make_ota(False); msg=Frame(type=FrameType.DATA,seq=1,payload=b"CQ DE FRACTOR").to_bits(code.k)
audio,meta=o0.transmit(msg); audio=np.asarray(audio,dtype=np.float32)
import sounddevice as sd
def bandpow(iq,lo,hi):
    w=int(0.05*FSf); pw=np.array([np.mean(np.abs(iq[i:i+w])**2) for i in range(0,iq.size-w,w)])
    c=int(np.argmax(pw))*w; seg=iq[max(0,c-int(0.5*FSf)):c+int(0.5*FSf)]
    S=np.fft.fftshift(np.fft.fft(seg*np.hanning(seg.size))); f=np.fft.fftshift(np.fft.fftfreq(seg.size,1/FSf))
    psd=np.abs(S)**2/seg.size; nf=np.median(psd[(np.abs(f)>3500)&(np.abs(f)<6000)])
    return max(np.sum(psd[(f>=lo)&(f<hi)]-nf),1e-30)
def decode(iq,whiten):
    o,_=make_ota(whiten)
    aud=scd.sdr_iq_to_audio(iq,FSf,scd.AFS,tune_hz=0.0,usb=True)
    try:
        res,info=o.receive_burst(aud,meta,1); fr=Frame.from_bits(res[0].message_bits) if res[0] is not None else None
        return (fr is not None and fr.payload==b"CQ DE FRACTOR"), info.frame_start
    except Exception as e: return False,None
# calibrate: full-drive signal power + max-power carrier power -> SIR(scale)
run(IX,"L","RFPOWER","0.83"); time.sleep(0.3)
# measure signal power at full drive from the earlier calib (or take -1.7 dB); recompute here quickly is costly, reuse analytic
Ssig_full_dB=-1.7; Ccar_dB=-16.4; sir_full=Ssig_full_dB-Ccar_dB  # +14.7
print(f"natural SIR (full drive, max carrier): {sir_full:+.1f} dB. Sweeping Fractor scale for lower SIR.")
print(f"{'target SIR':>10} {'scale':>6} {'burst_env':>9} | {'whiten OFF':>16} | {'whiten ON':>16}")
for sir in (12,6,0,-3,-6,-9):
    scale=10**((sir-sir_full)/20.0); aud=audio*scale
    cap=os.path.join(B,f"live_sir{sir:+d}.iq"); n=int(FSf*5.0)
    cp=subprocess.Popen(["airspyhf_rx","-r",cap,"-f",FC,"-a",FS,"-g","off","-n",str(n)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    try:
        run(IX,"T","1"); time.sleep(0.2)          # carrier on, continuous
        run(TX,"T","1"); time.sleep(0.15); sd.play(aud,scd.AFS,device=DEV); sd.wait()
    finally:
        time.sleep(0.1); run(TX,"T","0"); time.sleep(0.2); run(IX,"T","0"); time.sleep(0.3)
        a,b=run(TX,"t").stdout.strip(),run(IX,"t").stdout.strip()
        if a!="0" or b!="0": cp.kill(); sys.exit(f"DANGER TX={a} FTX={b}")
    cp.wait(timeout=13)
    iq=np.fromfile(cap,np.complex64)
    # timing sanity: where is the burst envelope peak (should be ~1.5-3s, not 3.7-5s)
    w=int(0.1*FSf); env=np.array([np.mean(np.abs(iq[i:i+w])**2) for i in range(0,iq.size-w,w)]); tpk=int(np.argmax(env))*0.1
    off=decode(iq,False); on=decode(iq,True)
    print(f"{sir:+10d} {scale:6.3f} {tpk:8.1f}s | {'OK' if off[0] else 'fail':>6} st{str(off[1]):>7} | {'OK' if on[0] else 'fail':>6} st{str(on[1]):>7}")
run(IX,"L","RFPOWER","0.1667")
print("both PTT:",run(TX,"t").stdout.strip(),run(IX,"t").stdout.strip())
