#!/usr/bin/env python3
"""Comprehensive TX-500 -> AirSpy campaign: all coherent rungs, robust rungs, multi-frame
bursts (long TX), and a speed-switching sequence. Auto-detects the TX-500 codec, gates on a
coupling pre-check, skips the 162s k=972 floor rungs. Logs JSON (appended per point) + saves
every IQ. Safety: 1 W into dummy, PTT fail-closed + verified 0 after each key-down."""
import subprocess,sys,time,os,json,importlib.util
import numpy as np
from pathlib import Path  # noqa: E402
sys.path.insert(0,str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
from scipy.signal import resample_poly
FC="28.580"; SFS="768000"; SFSf=768000; TUNE=-35.0
CAMP=os.path.dirname(os.path.abspath(__file__)); IQD=os.path.join(CAMP,"iq"); LOG=os.path.join(CAMP,"campaign_log.json")
TX=["rigctl","-m","2050","-r","/dev/cu.usbserial-0003","-s","9600"]
def run(*a,t=6):
    try: return subprocess.run(TX+list(a),capture_output=True,text=True,timeout=t)
    except Exception as e: return subprocess.CompletedProcess(TX,1,"",str(e))
spec=importlib.util.spec_from_file_location("scd","scripts/sdr_capture_decode.py"); scd=importlib.util.module_from_spec(spec); spec.loader.exec_module(scd)
from arq.phy import RungLink
import sounddevice as sd
DEV_TX=[i for i,d in enumerate(sd.query_devices()) if "USB Audio Device" in d['name'] and d['max_output_channels']>=1][0]
print(f"TX-500 codec = device [{DEV_TX}]",flush=True)
rng=np.random.default_rng(2026)
log=[]
def save(): json.dump(log,open(LOG,"w"),indent=1)
def tx_capture_decode(rl, frames, tag):
    audio=np.asarray(rl.transmit_burst(frames),float); dur=audio.size/rl.fs
    pb=np.ascontiguousarray((resample_poly(audio,48000,int(rl.fs)) if int(rl.fs)!=48000 else audio).astype(np.float32))
    capsecs=max(4.0,dur+2.5); cap=os.path.join(IQD,f"{tag}.iq")
    cp=subprocess.Popen(["airspyhf_rx","-r",cap,"-f",FC,"-a",SFS,"-g","off","-n",str(int(SFSf*capsecs))],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    try:
        run("T","1"); time.sleep(0.15); sd.play(pb,48000,device=DEV_TX); sd.wait()
    finally:
        time.sleep(0.1); run("T","0"); time.sleep(0.25); st=run("t").stdout.strip()
    cp.wait(timeout=capsecs+8)
    if st!="0": save(); sys.exit(f"DANGER: PTT={st!r} after {tag}")
    iq=np.fromfile(cap,np.complex64)
    aud=scd.sdr_iq_to_audio(iq,SFSf,rl.fs,tune_hz=TUNE,usb=True)
    res,info=rl.receive_burst(aud,len(frames),fs=rl.fs)
    deliv=sum(1 for r,f in zip(res,frames) if r.bits is not None and np.array_equal(r.bits,np.asarray(f,int)))
    over=None
    try:
        w=int(0.05*SFSf); pw=np.array([10*np.log10(np.mean(np.abs(iq[i:i+w])**2)+1e-20) for i in range(0,iq.size-w,w)]); over=round(float(pw.max()-np.percentile(pw,10)),1)
    except: pass
    return dict(tag=tag,rung=rl.rate_idx,name=rl.name,k=rl.k,fs=int(rl.fs),n_frames=len(frames),dur_s=round(dur,2),
                delivered=deliv,snr4k=round(float(getattr(info,'snr4k_db',float('nan'))),1) if info else None,
                cfo=round(float(getattr(info,'cfo_hz',float('nan'))),1) if info else None,over_floor_db=over,
                bps=round(rl.k/rl.frame_airtime_s),iq=os.path.basename(cap),ptt_safe=(st=="0"))
def frames_for(rl,n): return [rng.integers(0,2,rl.k).tolist() for _ in range(n)]
# --- coupling pre-check ---
pc=tx_capture_decode(RungLink(3),frames_for(RungLink(3),1),"precheck_bpsk"); log.append({**pc,"phase":"precheck"}); save()
print(f"PRE-CHECK rung8 BPSK: over-floor {pc['over_floor_db']} dB, delivered {pc['delivered']}/1, SNR {pc['snr4k']}",flush=True)
if not (pc['over_floor_db'] and pc['over_floor_db']>=8):
    print("COUPLING TOO WEAK (<8 dB) -- position TX-500 near the AirSpy antenna. Stopping.",flush=True); sys.exit(0)
def phase(name, pts):
    print(f"\n== {name} ==",flush=True); print(f"{'tag':>16} {'rung':>4} {'k':>5} {'dur':>6} {'deliv':>6} {'SNR':>6} {'over':>5} {'bps':>6}",flush=True)
    for tag,rl,frs in pts:
        try:
            d=tx_capture_decode(rl,frs,tag); d["phase"]=name; log.append(d); save()
            print(f"{tag:>16} {d['rung']:>4} {d['k']:>5} {d['dur_s']:>5}s {str(d['delivered'])+'/'+str(d['n_frames']):>6} {str(d['snr4k']):>6} {str(d['over_floor_db']):>5} {d['bps']:>6}",flush=True)
        except SystemExit: raise
        except Exception as e: print(f"{tag:>16} ERR {type(e).__name__}: {e}",flush=True); log.append(dict(tag=tag,phase=name,error=str(e))); save()
# A) all coherent rungs, single frame
phase("A_coherent_all",[(f"A_rung{r:02d}",RungLink(r),frames_for(RungLink(r),1)) for r in range(9)])
# B) multi-frame bursts (longer TX) on a few coherent rungs
phase("B_bursts",[(f"B_rung{r:02d}_x{n}",RungLink(r),frames_for(RungLink(r),n)) for r,n in [(8,8),(4,8),(0,6)]])
# C) robust rungs (floor-mode short frames)
phase("C_robust",[(f"C_rung{r:02d}",RungLink(r),frames_for(RungLink(r),1)) for r in (16,17,18)])
# D) speed-switching sequence (simulated rate climb, each decoded)
phase("D_speedswitch",[(f"D_step{i}_rung{r:02d}",RungLink(r),frames_for(RungLink(r),1)) for i,r in enumerate([8,6,4,2,1,0])])
# note skipped floor rungs

save()
deliv=[d for d in log if d.get('delivered') is not None and 'phase' in d and d['phase'] not in('skipped','precheck')]
print(f"\n=== DONE. points delivering all frames: {sum(1 for d in deliv if d['delivered']==d['n_frames'])}/{len(deliv)}. log: campaign_log.json ===",flush=True)
print("final PTT:",run("t").stdout.strip(),flush=True)
