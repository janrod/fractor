"""Concurrent audio I/O helper (separate InputStream + OutputStream) — the fix for
sd.play/sd.rec killing each other's shared global stream. Retest FTX-1F hearing TX-500."""
import subprocess,sys,time,threading
import numpy as np, sounddevice as sd
DEV_TX=3; DEV_RX=4; fs=48000
TX=["rigctl","-m","2050","-r","/dev/cu.usbserial-0003","-s","9600"]
IX=["rigctl","-m","1051","-r","/dev/cu.usbserial-0002","-s","38400"]
def run(c,*a,t=6):
    try: return subprocess.run(c+list(a),capture_output=True,text=True,timeout=t)
    except Exception as e: return subprocess.CompletedProcess(c,1,"",str(e))
def concurrent(play_audio, rec_secs, tx_dev=DEV_TX, rx_dev=DEV_RX, play_delay=1.3, key=True, key_rig=None):
    rx_ch=min(2,sd.query_devices(rx_dev)['max_input_channels']); recbuf=[]
    instream=sd.InputStream(device=rx_dev,channels=rx_ch,samplerate=fs,dtype='float32',
                            callback=lambda ind,n,t,s: recbuf.append(ind.copy()))
    keyed=[False]
    def play():
        time.sleep(play_delay)
        rig=key_rig if key_rig is not None else TX
        if key: run(rig,"T","1"); keyed[0]=True; time.sleep(0.2)
        out=sd.OutputStream(device=tx_dev,channels=1,samplerate=fs,dtype='float32'); out.start()
        out.write(np.ascontiguousarray(play_audio.reshape(-1,1))); out.stop(); out.close()
        if key: time.sleep(0.1); run(rig,"T","0")
    instream.start(); th=threading.Thread(target=play); th.start()
    time.sleep(rec_secs); th.join(); instream.stop(); instream.close()
    return np.concatenate(recbuf)[:,0] if recbuf else np.zeros(1)
if __name__=="__main__":
    tone=(0.5*np.sin(2*np.pi*1234*np.arange(int(fs*2.5))/fs)).astype(np.float32)
    a=concurrent(tone,4.8,key=True)
    st=run(TX,"t").stdout.strip(); print("TX-500 PTT after:",st)
    def spec(seg):
        S=np.abs(np.fft.rfft(seg*np.hanning(seg.size)))**2; f=np.fft.rfftfreq(seg.size,1/fs); return f,S
    f,Si=spec(a[int(0.1*fs):int(1.1*fs)]); fo,So=spec(a[int(2.2*fs):int(3.2*fs)])
    def bpow(S,f,lo,hi): return 10*np.log10(np.mean(S[(f>=lo)&(f<hi)])+1e-12)
    print(f"FTX-1F RX band(300-2700): idle {bpow(Si,f,300,2700):+.1f}  during-TX {bpow(So,fo,300,2700):+.1f} dB")
    tone_bin=bpow(So,fo,1180,1290); floor=bpow(So,fo,2600,3800)
    print(f"1234Hz tone during TX: {tone_bin:+.1f} dB, floor {floor:+.1f} dB -> tone/floor {tone_bin-floor:+.1f} dB")
    fpk=fo[(fo>500)&(fo<2700)][np.argmax(So[(fo>500)&(fo<2700)])]; print(f"loudest bin during TX: {fpk:.0f} Hz")
