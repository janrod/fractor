"""Gate, run 2: paired comparison of the shipping 6-tap equalizer vs the T/2 n12 candidate.

Run 1 showed T/2 n12 level on clean/faded channels and transformative on the measured FTX channel,
but its per-channel deltas sat inside binomial noise. This run concentrates trials on the waterfall
cells (where outcomes vary at all), drops the saturated ends, and records PER-TRIAL outcomes so the
paired structure (identical seed -> identical waveform, noise and fade for both configs) can be
tested with McNemar rather than treated as independent samples.
"""
import os, sys, json, time
os.environ.setdefault("OMP_NUM_THREADS","1"); os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
os.environ.setdefault("MKL_NUM_THREADS","1")
from dataclasses import replace
from multiprocessing import Pool
import numpy as np
sys.path.insert(0,"."); sys.path.insert(0,"scripts/bench/two_station_bench")
OUT="/tmp/eq_gate2.jsonl"
RUNGS=[0,11]   # v4 rungs 1/2 retired
CHANS=["ccir_moderate","ccir_poor","ccir_good","flat"]
SNRS=[10,14,18,22]
CONFIGS=[("n6",False,6),("T2n12",True,12)]
N=40

def job(a):
    idx,chan,snr,seed=a
    from arq.rate_control import DEFAULT_LADDER
    from arq.phy import RungLink
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link
    from scripts.run_station_sim import make_hf_channel
    rng=np.random.default_rng(seed)
    rl=RungLink(idx); fs=rl.fs
    bits=rng.integers(0,2,rl.k)
    w=np.asarray(rl.transmit_burst([bits.tolist()]),float)
    w=np.concatenate([np.zeros(int(0.5*fs)),w,np.zeros(int(0.5*fs))])
    if chan=="flat":
        y=np.asarray(make_hf_channel(fs,cfo_hz=0.0,snr4k_db=snr,seed=seed)(w),float)
    else:
        from channel_sim.profiles import make_profile
        y=np.asarray(make_profile(chan,fs=fs,snr4k_db=snr,seed=seed,single_shot=True)(w),float)
    out={}
    for lab,frac,nt in CONFIGS:                      # same y for both -> paired
        cfg=replace(DEFAULT_LADDER[idx].turbo_config,n_taps=nt); link=build_qam_link(cfg)
        ota=OTALink(link,PassbandModem(),OTALinkConfig(ls=RungLink._OTA_LS,m=RungLink._OTA_M))
        res,_=(ota.receive_burst_fs if frac else ota.receive_burst)(y,rl._meta,1)
        r0=res[0]; b=None if r0 is None else getattr(r0,"message_bits",None)
        out[lab]=int(b is not None and np.array_equal(np.asarray(b,int),bits))
    return {"chan":chan,"rung":idx,"snr":snr,"seed":seed,**out}

if __name__=="__main__":
    jobs=[(idx,chan,snr,20000+13*t+idx) for chan in CHANS for idx in RUNGS for snr in SNRS for t in range(N)]
    print(f"{len(jobs)} paired trials ({2*len(jobs)} decodes): {CHANS} x rungs {RUNGS} x {SNRS} dB x N={N}",flush=True)
    open(OUT,"w").close(); t0=time.time()
    with Pool(4) as pool:
        for i,r in enumerate(pool.imap_unordered(job,jobs,chunksize=4),1):
            with open(OUT,"a") as f: f.write(json.dumps(r)+"\n")
            if i%200==0: print(f"  [{i}/{len(jobs)} {100*i/len(jobs):4.1f}% {(time.time()-t0)/60:5.1f}m]",flush=True)
    print(f"done in {(time.time()-t0)/60:.1f} min -> {OUT}")
