"""Is the wide-equalizer cost driven by tap COUNT or by T/2 spacing? Map the cost curve.

Run 2 showed T/2 n12 significantly worse than the shipping 6-tap on the 16QAM rungs when the channel
carries no radio dispersion (McNemar p=0.001), while winning hugely on a dispersive one. This maps
cost against span and spacing on clean/faded channels, paired (every config sees the identical
waveform, fade and noise), so a gentler widening can be checked for a free-lunch point.
"""
import os, sys, json, time
os.environ.setdefault("OMP_NUM_THREADS","1"); os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
os.environ.setdefault("MKL_NUM_THREADS","1")
from dataclasses import replace
from multiprocessing import Pool
import numpy as np
sys.path.insert(0,"."); sys.path.insert(0,"scripts/bench/two_station_bench")
OUT="/tmp/eq_cost.jsonl"
RUNGS=[0]   # v4 rungs 1/2 (16-QAM) retired; rung 0 remains
CHANS=["ccir_moderate","ccir_poor","ccir_good","flat"]
SNRS=[14,18,22]
CONFIGS=[("n6",False,6),("n8",False,8),("n10",False,10),("T2n8",True,8),("T2n12",True,12),("T2n16",True,16)]
N=40
def job(a):
    idx,chan,snr,seed=a
    from arq.rate_control import DEFAULT_LADDER
    from arq.phy import RungLink
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link
    from scripts.run_station_sim import make_hf_channel
    rng=np.random.default_rng(seed); rl=RungLink(idx); fs=rl.fs
    bits=rng.integers(0,2,rl.k)
    w=np.asarray(rl.transmit_burst([bits.tolist()]),float)
    w=np.concatenate([np.zeros(int(0.5*fs)),w,np.zeros(int(0.5*fs))])
    if chan=="flat":
        y=np.asarray(make_hf_channel(fs,cfo_hz=0.0,snr4k_db=snr,seed=seed)(w),float)
    else:
        from channel_sim.profiles import make_profile
        y=np.asarray(make_profile(chan,fs=fs,snr4k_db=snr,seed=seed,single_shot=True)(w),float)
    out={}
    for lab,frac,nt in CONFIGS:
        cfg=replace(DEFAULT_LADDER[idx].turbo_config,n_taps=nt); link=build_qam_link(cfg)
        ota=OTALink(link,PassbandModem(),OTALinkConfig(ls=RungLink._OTA_LS,m=RungLink._OTA_M))
        res,_=(ota.receive_burst_fs if frac else ota.receive_burst)(y,rl._meta,1)
        r0=res[0]; b=None if r0 is None else getattr(r0,"message_bits",None)
        out[lab]=int(b is not None and np.array_equal(np.asarray(b,int),bits))
    return {"chan":chan,"rung":idx,"snr":snr,"seed":seed,**out}
if __name__=="__main__":
    jobs=[(idx,chan,snr,30000+13*t+idx) for chan in CHANS for idx in RUNGS for snr in SNRS for t in range(N)]
    print(f"{len(jobs)} paired trials ({len(jobs)*len(CONFIGS)} decodes), configs: {[c[0] for c in CONFIGS]}",flush=True)
    open(OUT,"w").close(); t0=time.time()
    with Pool(4) as pool:
        for i,r in enumerate(pool.imap_unordered(job,jobs,chunksize=4),1):
            with open(OUT,"a") as f: f.write(json.dumps(r)+"\n")
            if i%200==0: print(f"  [{i}/{len(jobs)} {100*i/len(jobs):4.1f}% {(time.time()-t0)/60:5.1f}m]",flush=True)
    print(f"done in {(time.time()-t0)/60:.1f} min -> {OUT}")
