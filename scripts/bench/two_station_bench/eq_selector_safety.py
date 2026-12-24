"""Is the proposed per-link selector safe? Can the 41-vs-161-tap fit gain tell RADIO dispersion
(where T/2 wins big) from IONOSPHERIC multipath (where T/2 costs)?

The README recommends selecting the wide T/2 equalizer per link, keyed off the channel-fit gain that
separated the radios on air (FTX-1F receiving +4.1 dB vs TX-500 +0.1). But ccir_poor carries ~2 ms of
real delay spread, which may produce the same statistic - in which case the selector would switch T/2
on exactly where the gate measured it losing. Uses the KNOWN transmitted waveform (a genie upper
bound: a practical pilot-based estimator can only be worse), so a failure to separate here is fatal
to the idea, while success is necessary but not sufficient.
"""
import os, sys, json
os.environ.setdefault("OMP_NUM_THREADS","1"); os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
os.environ.setdefault("MKL_NUM_THREADS","1")
from multiprocessing import Pool
import numpy as np
sys.path.insert(0,"."); sys.path.insert(0,"scripts/bench/two_station_bench")
CHANS=["flat","ccir_good","ccir_moderate","ccir_poor","ftx_twin"]
SNRS=[14,18,22]; N=24; RUNG=0
def init(g): job.g=g
def job(a):
    chan,snr,seed=a
    import sinr_tools as T
    from arq.phy import RungLink
    from scripts.run_station_sim import make_hf_channel
    rng=np.random.default_rng(seed); rl=RungLink(RUNG); fs=rl.fs
    bits=rng.integers(0,2,rl.k)
    w=np.asarray(rl.transmit_burst([bits.tolist()]),float)
    tx=w.copy()
    w=np.concatenate([np.zeros(int(0.5*fs)),w,np.zeros(int(0.5*fs))])
    if chan=="flat":
        y=np.asarray(make_hf_channel(fs,cfo_hz=0.0,snr4k_db=snr,seed=seed)(w),float)
    elif chan=="ftx_twin":
        import qam_ftx_twin as TW
        y=np.asarray(make_hf_channel(fs,cfo_hz=-38.0,snr4k_db=snr,seed=seed)(TW.through_twin(w,job.g)),float)
    else:
        from channel_sim.profiles import make_profile
        y=np.asarray(make_profile(chan,fs=fs,snr4k_db=snr,seed=seed,single_shot=True)(w),float)
    q41=T.ls_sinr(y,tx,ntaps=41,nblocks=1); q161=T.ls_sinr(y,tx,ntaps=161,nblocks=1)
    return {"chan":chan,"snr":snr,"ls41":q41["sinr4k_db"],"ls161":q161["sinr4k_db"],
            "gain":q161["sinr4k_db"]-q41["sinr4k_db"]}
if __name__=="__main__":
    import qam_ftx_twin as TW
    g=TW.measured_channel()
    jobs=[(c,s,50000+13*t) for c in CHANS for s in SNRS for t in range(N)]
    with Pool(4,initializer=init,initargs=(g,)) as pool: out=pool.map(job,jobs)
    json.dump(out,open("/tmp/eq_selector.json","w"))
    print(f"41->161 tap fit gain (dB), {N} bursts per cell, rung {RUNG}\n")
    print(f"{'channel':>14} {'SNR':>4} {'mean':>7} {'sd':>6} {'min':>7} {'p10':>7} {'p90':>7} {'max':>7}")
    for c in CHANS:
        for s in SNRS:
            v=np.array([r["gain"] for r in out if r["chan"]==c and r["snr"]==s])
            print(f"{c:>14} {s:>4} {v.mean():>7.2f} {v.std():>6.2f} {v.min():>7.2f} "
                  f"{np.percentile(v,10):>7.2f} {np.percentile(v,90):>7.2f} {v.max():>7.2f}")
        print()
    print("Separation check (all SNRs pooled):")
    tw=np.array([r["gain"] for r in out if r["chan"]=="ftx_twin"])
    for c in CHANS:
        if c=="ftx_twin": continue
        v=np.array([r["gain"] for r in out if r["chan"]==c])
        print(f"  ftx_twin p10 {np.percentile(tw,10):.2f} vs {c:>14} p90 {np.percentile(v,90):.2f}"
              f"  -> {'SEPARATES' if np.percentile(tw,10) > np.percentile(v,90) else 'OVERLAPS'}")
