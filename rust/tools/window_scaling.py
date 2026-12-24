"""Window-length scaling probe for one receive_burst (CONFOUNDED -- see
rust/PROFILE.md "Relation to the port PRD"). Kept so the numbers cited there are
reproducible, NOT because the experiment succeeded: this capture carries signal
across its whole span, so cropping does not isolate a single frame and every
window below 6.0 s fails to decode down a different code path.
"""
import sys, os, time
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
import numpy as np
from arq.phy import RungLink
B='/private/tmp/claude-501/-Users-user-Dev-fractor/cd5d8ac0-fa14-4989-9ed4-f0bb8c8fef61/scratchpad/sweep/'
stem=B+'ic7300_to_tx500_rung8/conf_r8_t0'
rx=np.load(stem+'_rx.npy').astype(float); want=np.load(stem+'_bits.npy')
rl=RungLink(3); fs=rl.fs
print("full capture %.2f s ; rung-8 frame airtime %.3f s"%(rx.size/fs, rl.frame_airtime_s))
# locate the burst via energy envelope
w=int(0.05*fs); e=np.convolve(rx**2, np.ones(w)/w, 'same')
thr=0.1*e.max(); on=np.flatnonzero(e>thr)
b0,b1=on[0],on[-1]
print("burst spans %.2f..%.2f s (%.2f s of signal)"%(b0/fs,b1/fs,(b1-b0)/fs))
rl.receive_burst(rx,1,fs=fs)  # warm
print("\n  window_s   samples   t_decode   bitexact")
for L in (1.6,2.0,2.5,3.0,4.0,6.0,rx.size/fs):
    n=int(L*fs)
    start=max(0,min(b0-int(0.3*fs), rx.size-n))
    seg=np.ascontiguousarray(rx[start:start+n])
    if seg.size<n: continue
    ts=[]
    for _ in range(3):
        t=time.process_time(); res,_i=rl.receive_burst(seg,1,fs=fs); ts.append(time.process_time()-t)
    ok=res[0].bits is not None and np.array_equal(res[0].bits,want)
    print("  %7.2f  %8d   %.4f s   %s"%(L,n,min(ts),ok))
