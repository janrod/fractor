"""Re-derive the FTX channel from a CLEAN capture and recompute the sim gate's upside.

qam_ftx_twin fits its channel from an overloaded capture (peak 0.45), so the gate's upside column
measures recovery from overload artifacts. This refits from tonight's clean capture (peak 0.11, OOB
-0.3 dB) and asks the question that matters: on the FTX's TRUE channel, what is T/2 actually worth?
Faithfulness check built in -- the live result at that level was rung 0: symbol-spaced 0/4, T/2 4/4.
"""
import os, sys, json
os.environ.setdefault("OMP_NUM_THREADS","1"); os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
os.environ.setdefault("MKL_NUM_THREADS","1")
from dataclasses import replace
from multiprocessing import Pool
import numpy as np
from scipy.signal import resample_poly
sys.path.insert(0,"."); sys.path.insert(0,"scripts/bench/two_station_bench")
import sinr_tools as T
import qam_structure as Q
from arq.phy import RungLink
NT=161; HF=80
CFG=[("n6",False,6),("n12",False,12),("T2n6",True,6),("T2n12",True,12)]
SNRS=[18,22,26]; RUNGS=[0]   # v4 rungs 1/2 (16-QAM) retired; rung 0 remains; N=12
def clean_channel():
    d="/tmp/qam_eq_tx500_to_ftx1f"
    bits=np.load(f"{d}/r2_t0_bits.npy").astype(int)
    rx=np.load(f"{d}/r2_t0_rx.npy").astype(float)
    tx=np.asarray(RungLink(0).transmit_burst([bits.tolist()]),float); tx=tx/np.abs(tx).max()*0.11
    rxd,lag,txb,f=Q.prep(rx,tx); seg=rxd[lag:lag+txb.size]
    A=np.stack([txb[k:seg.size-2*HF+k] for k in range(NT)],axis=1)
    h=np.linalg.lstsq(A,seg[HF:seg.size-HF],rcond=None)[0]
    g=h[::-1]; return g/np.sqrt(np.sum(np.abs(g)**2))
def init(g): job.g=g
def job(a):
    idx,snr,seed=a
    from arq.rate_control import DEFAULT_LADDER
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
    for lab,frac,nt in CFG:
        cfg=replace(DEFAULT_LADDER[idx].turbo_config,n_taps=nt); link=build_qam_link(cfg)
        ota=OTALink(link,PassbandModem(),OTALinkConfig(ls=RungLink._OTA_LS,m=RungLink._OTA_M))
        res,_=(ota.receive_burst_fs if frac else ota.receive_burst)(y,rl._meta,1)
        r0=res[0]; b=None if r0 is None else getattr(r0,"message_bits",None)
        out[lab]=int(b is not None and np.array_equal(np.asarray(b,int),bits))
    return {"rung":idx,"snr":snr,**out}
if __name__=="__main__":
    g=clean_channel()
    q=T.ls_sinr(np.load("/tmp/qam_eq_tx500_to_ftx1f/r2_t0_rx.npy").astype(float),
                np.asarray(RungLink(0).transmit_burst([np.load('/tmp/qam_eq_tx500_to_ftx1f/r2_t0_bits.npy').astype(int).tolist()]),float),
                ntaps=41,nblocks=1)
    print(f"channel refitted from the clean capture (its own LS41 SINR {q['sinr4k_db']:.1f} dB)")
    jobs=[(i,s,70000+13*t+i) for i in RUNGS for s in SNRS for t in range(N)]
    with Pool(4,initializer=init,initargs=(g,)) as pool: out=pool.map(job,jobs)
    json.dump(out,open("/tmp/clean_twin.json","w"))
    print(f"\nCLEAN FTX twin, {N} paired trials/cell")
    print(f"  {'rung':>4} {'SNR':>4} " + "".join(f"{c[0]:>8}" for c in CFG))
    for i in RUNGS:
        for s in SNRS:
            sub=[r for r in out if r["rung"]==i and r["snr"]==s]
            print(f"  {i:>4} {s:>4} " + "".join(f"{sum(r[c[0]] for r in sub):>4}/{len(sub):<4}" for c in CFG))
    print("\n  totals " + "  ".join(f"{c[0]} {sum(r[c[0]] for r in out)}/{len(out)}" for c in CFG))
    print("  live at this level was rung 0: symbol-spaced 0/4, T/2 4/4 — twin is faithful if it agrees")
