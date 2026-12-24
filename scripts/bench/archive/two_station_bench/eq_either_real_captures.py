"""Does 'decode with both, keep the CRC-valid one' hold on the REAL captures, not just in sim?
Decodes every saved burst with the shipping 6-tap and with T/2 n12, per capture, and reports
n6 / T2n12 / either. Read-only; nothing transmits."""
import os, sys, glob, re, json
os.environ.setdefault("OMP_NUM_THREADS","1"); os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
os.environ.setdefault("MKL_NUM_THREADS","1")
from dataclasses import replace
from multiprocessing import Pool
import numpy as np
sys.path.insert(0,".")
SETS=[("/tmp/qam_eq","rx","TX-500 -> FTX-1F (first set)"),
      ("/tmp/qam_eq_tx500_to_ftx1f","rx","TX-500 -> FTX-1F (fresh payloads)"),
      ("/tmp/qam_eq_tx500_to_ic7300","rx","TX-500 -> IC-7300"),
      ("/tmp/qam_eq_ftx1f_to_tx500","rx","FTX-1F -> TX-500"),
      ("/tmp/qam_eq_ic7300_to_tx500","rx","IC-7300 -> TX-500"),
      ("/tmp/qam_eq_ic7300_to_tx500","air","IC-7300 -> AirSpy (+32 dB ref)")]
def cap(bits_path,which):
    for suf in (f"_{which}.npy","_ftx.npy" if which=="rx" else "_air.npy"):
        p=bits_path.replace("_bits.npy",suf)
        if os.path.exists(p): return p
    return None
def job(a):
    p,idx,which=a
    from arq.rate_control import DEFAULT_LADDER
    from arq.phy import RungLink
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link
    bits=np.load(p).astype(int); x=np.load(cap(p,which)).astype(float)
    out={}
    for lab,frac,nt in (("n6",False,6),("T2n12",True,12)):
        cfg=replace(DEFAULT_LADDER[idx].turbo_config,n_taps=nt); link=build_qam_link(cfg)
        ota=OTALink(link,PassbandModem(),OTALinkConfig(ls=RungLink._OTA_LS,m=RungLink._OTA_M))
        res,_=(ota.receive_burst_fs if frac else ota.receive_burst)(x,RungLink(idx)._meta,1)
        r0=res[0]; b=None if r0 is None else getattr(r0,"message_bits",None)
        out[lab]=int(b is not None and np.array_equal(np.asarray(b,int),bits))
    return {"rung":idx,**out}
if __name__=="__main__":
    print(f"{'capture set':>34} {'n':>3} {'n6':>7} {'T2n12':>7} {'either':>7}")
    grand=[]
    for d,which,name in SETS:
        jobs=[(p,int(re.match(r"r(\d+)_",os.path.basename(p)).group(1)),which)
              for p in sorted(glob.glob(os.path.join(d,"r*_t*_bits.npy"))) if cap(p,which)]
        jobs=[j for j in jobs if j[1] in (0,1,2)]
        if not jobs: continue
        with Pool(2) as pool: out=pool.map(job,jobs)
        grand+=out
        a=sum(r["n6"] for r in out); b=sum(r["T2n12"] for r in out)
        u=sum(1 for r in out if r["n6"] or r["T2n12"]); n=len(out)
        print(f"{name:>34} {n:>3} {a:>3}/{n:<3} {b:>3}/{n:<3} {u:>3}/{n:<3}")
    n=len(grand); a=sum(r["n6"] for r in grand); b=sum(r["T2n12"] for r in grand)
    u=sum(1 for r in grand if r["n6"] or r["T2n12"])
    print(f"\n{'ALL real 16QAM captures':>34} {n:>3} {a:>3}/{n:<3} {b:>3}/{n:<3} {u:>3}/{n:<3}")
    print(f"{'':>34}     {100*a/n:5.1f}%  {100*b/n:5.1f}%  {100*u/n:5.1f}%")
