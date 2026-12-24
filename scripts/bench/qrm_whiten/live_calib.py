"""Live re-calibration: DUT sanity (Fractor-alone decode + level) and carrier-alone level
at a couple of FTX-1F RFPOWER settings -> natural SIR + achievable range. Full Fractor drive
(no audio scaling). Both radios into dummies, fail-closed keying."""
import subprocess,sys,time,os,importlib.util
import numpy as np
DEV=int(os.environ.get("TXDEV","3"))
from pathlib import Path  # noqa: E402
B=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
FS,FC="768000","28.580"; FSf=768000
TX=["rigctl","-m","2050","-r","/dev/cu.usbserial-0003","-s","9600"]
IX=["rigctl","-m","1051","-r","/dev/cu.usbserial-0002","-s","38400"]
def run(c,*a,t=6):
    try: return subprocess.run(c+list(a),capture_output=True,text=True,timeout=t)
    except Exception as e: return subprocess.CompletedProcess(c,1,"",str(e))
def tx_t(): return run(TX,"t").stdout.strip()
def ix_t(): return run(IX,"t").stdout.strip()
spec=importlib.util.spec_from_file_location("scd","scripts/sdr_capture_decode.py"); scd=importlib.util.module_from_spec(spec); spec.loader.exec_module(scd)
from arq.frame import Frame, FrameType
ota,code=scd._turbo_ota("bpsk","1/2")
msg=Frame(type=FrameType.DATA,seq=1,payload=b"CQ DE FRACTOR").to_bits(code.k)
audio,meta=ota.transmit(msg); audio=np.asarray(audio,dtype=np.float32)
import sounddevice as sd
def capture(path,secs,gain="off"):
    n=int(FSf*secs)
    cp=subprocess.Popen(["airspyhf_rx","-r",path,"-f",FC,"-a",FS,"-g",gain,"-n",str(n)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return cp
def bandpow(iq,lo,hi):
    w=int(0.05*FSf); pw=np.array([np.mean(np.abs(iq[i:i+w])**2) for i in range(0,iq.size-w,w)])
    c=int(np.argmax(pw))*w; seg=iq[max(0,c-int(0.5*FSf)):c+int(0.5*FSf)]
    S=np.fft.fftshift(np.fft.fft(seg*np.hanning(seg.size))); f=np.fft.fftshift(np.fft.fftfreq(seg.size,1/FSf))
    psd=np.abs(S)**2/seg.size; nf=np.median(psd[(np.abs(f)>3500)&(np.abs(f)<6000)])
    return max(np.sum(psd[(f>=lo)&(f<hi)]-nf),1e-30)

# 1) Fractor-alone (full drive): decode + signal band power
cap=os.path.join(B,"frac_alone.iq"); cp=capture(cap,5.0)
time.sleep(1.2)
try:
    run(TX,"T","1"); time.sleep(0.15); sd.play(audio,scd.AFS,device=DEV); sd.wait()
finally:
    time.sleep(0.1); run(TX,"T","0"); time.sleep(0.3); st=tx_t()
    print(f"TX-500 PTT after: {st!r} ({'SAFE' if st=='0' else 'DANGER'})")
    if st!="0": cp.kill(); sys.exit("ABORT")
cp.wait(timeout=13)
iq=np.fromfile(cap,np.complex64)
res=scd.decode_capture(iq,FSf,0.0,auto_tune=True,usb=True,constellation="bpsk",code_rate="1/2",frames=1)
Ssig=bandpow(iq,-600,600)  # baseband band around signal center (tune ~0)... measure passband instead
# measure in passband audio band via a wide window near +1462
Ssig=bandpow(iq,-2500,2500)
print(f"Fractor-alone signal band power: {10*np.log10(Ssig):.1f} dB  (decode rc={res})")

# 2) carrier-alone at current + max FTX power
for pw in (0.1667, 0.5, 1.0):
    run(IX,"L","RFPOWER",f"{pw:.4f}"); time.sleep(0.3)
    got=run(IX,"l","RFPOWER").stdout.strip()
    cap=os.path.join(B,f"car_p{pw:.2f}.iq"); cp=capture(cap,3.0)
    time.sleep(1.0)
    try:
        run(IX,"T","1"); time.sleep(1.0)
    finally:
        run(IX,"T","0"); time.sleep(0.3); st=ix_t()
        if st!="0": cp.kill(); sys.exit(f"DANGER FTX t={st}")
    cp.wait(timeout=12)
    C=bandpow(np.fromfile(cap,np.complex64),1400,1700)
    sir=10*np.log10(Ssig/C)
    print(f"FTX RFPOWER set {pw:.3f} (got {got}): carrier power {10*np.log10(C):.1f} dB -> natural SIR {sir:+.1f} dB")
run(IX,"L","RFPOWER","0.1667")  # restore
print("both PTT:",tx_t(),ix_t())
