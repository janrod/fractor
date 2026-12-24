"""Gate for the default change: does a wider T/2 equalizer COST anything where it isn't needed?

Compares the shipping symbol-spaced 6-tap equalizer against T/2 n12/n16/n20 across the coherent
rungs, on clean and CCIR-faded channels (no transmitter/receiver dispersion), and -- for the upside
-- on the FTX-1F receive channel measured on the bench 2026-09-12. Receiver-only: the transmitted
waveform is identical in every cell. Writes one JSON line per cell as it goes.
"""
import os, sys, json, time
os.environ.setdefault("OMP_NUM_THREADS","1"); os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
os.environ.setdefault("MKL_NUM_THREADS","1")
from dataclasses import replace
from multiprocessing import Pool
import numpy as np
sys.path.insert(0,"."); sys.path.insert(0,"scripts/bench/two_station_bench")

OUT="/tmp/eq_regression.jsonl"
RUNGS=[0,11,3]   # v4 rungs 1/2 retired
CONFIGS=[("n6 ship",False,6),("T2 n12",True,12),("T2 n16",True,16),("T2 n20",True,20)]
CHANS=["ccir_moderate","ccir_poor","flat","ccir_good","ftx_twin"]  # make_profile uses PROFILE_FACTORIES names
SNRS=[2,6,10,14,18,22,26]
N=12

def _twin():
    import qam_ftx_twin as TW
    return TW.measured_channel()

def job(a):
    idx,chan,snr,(lab,frac,nt),seed=a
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
    elif chan=="ftx_twin":
        import qam_ftx_twin as TW
        y=np.asarray(make_hf_channel(fs,cfo_hz=-38.0,snr4k_db=snr,seed=seed)(TW.through_twin(w,job.g)),float)
    else:
        from channel_sim.profiles import make_profile
        y=np.asarray(make_profile(chan,fs=fs,snr4k_db=snr,seed=seed,single_shot=True)(w),float)
    cfg=replace(DEFAULT_LADDER[idx].turbo_config,n_taps=nt); link=build_qam_link(cfg)
    ota=OTALink(link,PassbandModem(),OTALinkConfig(ls=RungLink._OTA_LS,m=RungLink._OTA_M))
    res,_=(ota.receive_burst_fs if frac else ota.receive_burst)(y,rl._meta,1)
    r0=res[0]; b=None if r0 is None else getattr(r0,"message_bits",None)
    return idx,chan,snr,lab,int(b is not None and np.array_equal(np.asarray(b,int),bits))

def init(g):
    job.g=g

if __name__=="__main__":
    from channel_sim.profiles import PROFILE_FACTORIES
    missing=[c for c in CHANS if c not in ("flat","ftx_twin") and c not in PROFILE_FACTORIES]
    if missing: sys.exit(f"unknown profiles {missing}; available: {sorted(PROFILE_FACTORIES)}")
    g=_twin()
    open(OUT,"w").close()
    t0=time.time(); done=0
    total=len(RUNGS)*len(CHANS)*len(SNRS)*len(CONFIGS)*N
    print(f"{total} decodes: rungs {RUNGS} x {len(CHANS)} channels x {len(SNRS)} SNRs x {len(CONFIGS)} configs x N={N}",flush=True)
    with Pool(4,initializer=init,initargs=(g,)) as pool:
        for chan in CHANS:
            for idx in RUNGS:
                for snr in SNRS:
                    jobs=[(idx,chan,snr,c,9000+7*t+idx) for c in CONFIGS for t in range(N)]
                    out=pool.map(job,jobs)
                    cell={"chan":chan,"rung":idx,"snr":snr,
                          "res":{lab:sum(o[4] for o in out if o[3]==lab) for lab,_,_ in CONFIGS},"n":N}
                    with open(OUT,"a") as f: f.write(json.dumps(cell)+"\n")
                    done+=len(jobs)
                    print(f"[{done}/{total} {100*done/total:4.1f}% {(time.time()-t0)/60:5.1f}m] "
                          f"{chan:>13} rung {idx} @{snr:>3} dB: "
                          +"  ".join(f"{lab} {cell['res'][lab]}/{N}" for lab,_,_ in CONFIGS),flush=True)
    print(f"done in {(time.time()-t0)/60:.1f} min -> {OUT}")
