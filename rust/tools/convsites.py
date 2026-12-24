import sys, time, traceback, collections
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
import numpy as np
from arq.phy import RungLink

orig = np.convolve
log = collections.defaultdict(lambda: [0,0.0,set()])
def patched(a, v, mode='full'):
    st = traceback.extract_stack(limit=3)[-2]
    key = f"{st.filename.split('/')[-1]}:{st.lineno} {st.name}"
    t=time.process_time(); r=orig(a,v,mode); dt=time.process_time()-t
    e=log[key]; e[0]+=1; e[1]+=dt; e[2].add((np.size(a), np.size(v), np.asarray(a).dtype.str, np.asarray(v).dtype.str))
    return r
np.convolve = patched

# Anchored on this file, not a session scratchpad -- the third tool in this directory to carry
# that defect. Captures live in rust/captures/ since 2026-09-13; FRACTOR_CAPTURE_ROOT overrides.
B = os.environ.get(
    "FRACTOR_CAPTURE_ROOT",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "captures") + "/")
cap={8:B+'ic7300_to_tx500_rung8/conf_r8_t0',2:B+'tx500_to_ic7300/conf_r2_t0'}
for rung in (8,2):
    log.clear()
    rl=RungLink(rung); rx=np.load(cap[rung]+'_rx.npy').astype(float)
    rl.receive_burst(rx,1,fs=rl.fs)   # warm
    log.clear()
    t=time.process_time(); rl.receive_burst(rx,1,fs=rl.fs); tot=time.process_time()-t
    print(f"=== rung {rung}: total decode {tot:.4f}s, rx={rx.size} ===")
    tsum=0.0
    for k,(n,dt,shapes) in sorted(log.items(), key=lambda kv:-kv[1][1]):
        tsum+=dt
        print(f"  {dt:.4f}s {100*dt/tot:5.1f}%  x{n}  {k}")
        for s in sorted(shapes)[:3]: print(f"        len(a)={s[0]:<8} len(h)={s[1]:<5} {s[2]}/{s[3]}")
    print(f"  --> np.convolve total {tsum:.4f}s = {100*tsum/tot:.1f}% of decode\n")

pm=RungLink(3).ota.pm; t8=RungLink(3)
print("geometry: sps",pm.sps,"rrc len",pm.rrc.size,"rrc dtype",pm.rrc.dtype,
      "carrier",pm.carrier_hz,"audio_fs",pm.audio_fs,"symbol_rate",pm.symbol_rate)
print("acq preamble_symbols",t8.ota.preamble_symbols,"turbo cfg.preamble_len",t8.ota.turbo.cfg.preamble_len,
      "ls",t8.ota.cfg.ls,"m",t8.ota.cfg.m,"cfo_wrap_candidates",t8.ota.cfg.cfo_wrap_candidates)
