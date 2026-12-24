"""Is the measured T/2 "cost" an artifact of sims having perfect sampling phase?

The gate found T/2 n12 slightly WORSE than the shipping symbol-spaced equalizer on clean/faded
channels (p=0.0016, all of it in ccir_moderate). But those sims sample the waveform exactly on the
symbol instants, whereas tonight's bench result points at sampling phase as what T/2 actually fixes
(symbol-spaced hit an error floor no SNR could clear). A simulation with perfect timing therefore
removes the very impairment T/2 exists for -- biasing the comparison against it.

Same cells as the cost curve, paired, run twice: with exact sampling, and with a random fractional
sample offset (band-limited FFT fractional delay) drawn per trial.
"""
import os, sys, json
os.environ.setdefault("OMP_NUM_THREADS","1"); os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
os.environ.setdefault("MKL_NUM_THREADS","1")
from dataclasses import replace
from multiprocessing import Pool
import numpy as np
sys.path.insert(0,"."); sys.path.insert(0,"scripts/bench/two_station_bench")
CHANS=["flat","ccir_moderate","ccir_poor"]; RUNGS=[0]   # v4 rungs 1/2 (16-QAM) retired; rung 0 remains; SNRS=[14,18,22]; N=24
CFG=[("n6",False,6),("T2n6",True,6),("T2n12",True,12)]
def frac_delay(x,d):
    if d==0.0: return x
    X=np.fft.rfft(x); f=np.fft.rfftfreq(x.size)
    return np.fft.irfft(X*np.exp(-2j*np.pi*f*d), x.size)
def job(a):
    idx,chan,snr,seed,shift=a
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
    # a sub-sample timing offset: what a real receiver never gets to choose
    d = rng.uniform(0.0, 1.0) * (fs/rl.pm.symbol_rate if hasattr(rl,'pm') else 20.0) if shift else 0.0
    y = frac_delay(y, d)
    out={}
    for lab,frac,nt in CFG:
        cfg=replace(DEFAULT_LADDER[idx].turbo_config,n_taps=nt); link=build_qam_link(cfg)
        ota=OTALink(link,PassbandModem(),OTALinkConfig(ls=RungLink._OTA_LS,m=RungLink._OTA_M))
        res,_=(ota.receive_burst_fs if frac else ota.receive_burst)(y,rl._meta,1)
        r0=res[0]; b=None if r0 is None else getattr(r0,"message_bits",None)
        out[lab]=int(b is not None and np.array_equal(np.asarray(b,int),bits))
    return {"chan":chan,"rung":idx,"snr":snr,"shift":int(shift),**out}
if __name__=="__main__":
    jobs=[(i,c,s,80000+13*t+i,sh) for sh in (0,1) for c in CHANS for i in RUNGS for s in SNRS for t in range(N)]
    print(f"{len(jobs)} paired trials ({len(jobs)*len(CFG)} decodes)",flush=True)
    with Pool(4) as pool: out=pool.map(job,jobs)
    json.dump(out,open("/tmp/eq_phase.json","w"))
    from scipy.stats import binomtest
    def mc(sub,c):
        b=sum(1 for r in sub if r["n6"]==1 and r[c]==0); cc=sum(1 for r in sub if r["n6"]==0 and r[c]==1)
        return b,cc,(binomtest(cc,b+cc,0.5).pvalue if b+cc else 1.0)
    for sh,name in ((0,"EXACT sampling (as the gate ran it)"),(1,"RANDOM fractional sample offset")):
        sub=[r for r in out if r["shift"]==sh]
        print(f"\n== {name}, n={len(sub)} ==")
        n6=sum(r["n6"] for r in sub)
        print(f"   {'config':>7} {'decoded':>10} {'vs n6':>7} {'b':>4} {'c':>4} {'p':>8}")
        for lab,_,_ in CFG:
            t=sum(r[lab] for r in sub)
            if lab=="n6": print(f"   {lab:>7} {t:>5}/{len(sub):<4} {'--':>7}"); continue
            b,cc,p=mc(sub,lab)
            print(f"   {lab:>7} {t:>5}/{len(sub):<4} {t-n6:>+7} {b:>4} {cc:>4} {p:>8.4f}")
