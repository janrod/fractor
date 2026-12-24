"""Which equalizer captures the DISPERSION upside? Same config set as the cost curve, on the
FTX-1F receive channel measured on the bench, paired (every config sees the identical realisation).

Cost curve (clean/faded) said the penalty tracks T/2 SPACING, not span: symbol-spaced n8 was free or
better, every T/2 variant lost on ccir_moderate. If symbol-spaced widening also recovers the
dispersive channel, it is strictly better than T/2 and the default question is easy. If only T/2
recovers it, the two sides genuinely conflict and the answer must be per-link selection.
"""
import os, sys, json, time
os.environ.setdefault("OMP_NUM_THREADS","1"); os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
os.environ.setdefault("MKL_NUM_THREADS","1")
from dataclasses import replace
from multiprocessing import Pool
import numpy as np
sys.path.insert(0,"."); sys.path.insert(0,"scripts/bench/two_station_bench")
OUT="/tmp/eq_twin.jsonl"
RUNGS=[0]   # v4 rungs 1/2 (16-QAM) retired; rung 0 remains; SNRS=[14,18,22,26]; N=40
CONFIGS=[("n6",False,6),("n8",False,8),("n10",False,10),("n12",False,12),("T2n8",True,8),("T2n12",True,12)]
def init(g): job.g=g
def job(a):
    idx,snr,seed=a
    from arq.rate_control import DEFAULT_LADDER
    from arq.phy import RungLink
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link
    from scripts.run_station_sim import make_hf_channel
    import qam_ftx_twin as TW
    rng=np.random.default_rng(seed); rl=RungLink(idx); fs=rl.fs
    bits=rng.integers(0,2,rl.k)
    w=np.asarray(rl.transmit_burst([bits.tolist()]),float)
    w=np.concatenate([np.zeros(int(0.5*fs)),w,np.zeros(int(0.5*fs))])
    y=np.asarray(make_hf_channel(fs,cfo_hz=-38.0,snr4k_db=snr,seed=seed)(TW.through_twin(w,job.g)),float)
    out={}
    for lab,frac,nt in CONFIGS:
        cfg=replace(DEFAULT_LADDER[idx].turbo_config,n_taps=nt); link=build_qam_link(cfg)
        ota=OTALink(link,PassbandModem(),OTALinkConfig(ls=RungLink._OTA_LS,m=RungLink._OTA_M))
        res,_=(ota.receive_burst_fs if frac else ota.receive_burst)(y,rl._meta,1)
        r0=res[0]; b=None if r0 is None else getattr(r0,"message_bits",None)
        out[lab]=int(b is not None and np.array_equal(np.asarray(b,int),bits))
    return {"rung":idx,"snr":snr,"seed":seed,**out}
if __name__=="__main__":
    import qam_ftx_twin as TW
    g=TW.measured_channel()
    jobs=[(idx,snr,40000+13*t+idx) for idx in RUNGS for snr in SNRS for t in range(N)]
    print(f"{len(jobs)} paired trials ({len(jobs)*len(CONFIGS)} decodes) on the measured FTX channel",flush=True)
    open(OUT,"w").close(); t0=time.time()
    with Pool(4,initializer=init,initargs=(g,)) as pool:
        for i,r in enumerate(pool.imap_unordered(job,jobs,chunksize=4),1):
            with open(OUT,"a") as f: f.write(json.dumps(r)+"\n")
            if i%120==0: print(f"  [{i}/{len(jobs)} {100*i/len(jobs):4.1f}% {(time.time()-t0)/60:5.1f}m]",flush=True)
    print(f"done in {(time.time()-t0)/60:.1f} min -> {OUT}")
