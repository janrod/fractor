"""Every saved capture x receiver config x tracker variant: bit errors, adopted?, reported ppm."""
import os, sys, glob, re, json
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dataclasses import replace
from multiprocessing import Pool
import numpy as np

DIRS = ["/tmp/qam_eq", "/tmp/qam_eq_tx500_to_ftx1f", "/tmp/qam_eq_tx500_to_ic7300", "/tmp/qam_eq_ftx1f_to_tx500"]
CONFIGS = [("n6 ship", False, 6), ("n12", False, 12), ("T2 n12", True, 12), ("T2 n20", True, 20)]
VARIANTS = ["ship", "off", "gate", "gate+complex"]


def job(args):
    path, idx, (lab, frac, nt), variant = args
    import otalink_patch
    from arq.rate_control import DEFAULT_LADDER
    from arq.phy import RungLink
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link
    otalink_patch.apply(variant)
    cands = [path.replace("_bits.npy", "_rx.npy"), path.replace("_bits.npy", "_ftx.npy")]
    src = next(c for c in cands if os.path.exists(c))
    x = np.load(src).astype(float); bits = np.load(path).astype(int)
    cfg = replace(DEFAULT_LADDER[idx].turbo_config, n_taps=nt, n_turbo=8)
    link = build_qam_link(cfg)
    ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=RungLink._OTA_LS, m=RungLink._OTA_M,
                                                       track_timing=(variant != "off")))
    res, info = (ota.receive_burst_fs if frac else ota.receive_burst)(x, RungLink(idx)._meta, 1)
    r0 = res[0]; b = None if r0 is None else getattr(r0, "message_bits", None)
    ne = -1 if b is None else int(np.sum(np.asarray(b, int) != bits))
    return dict(dir=os.path.basename(os.path.dirname(path)), cap=os.path.basename(path)[:5], rung=idx,
                cfg=lab, variant=variant, err=ne, ppm=float(info.clock_ppm))


if __name__ == "__main__":
    jobs = []
    for d in DIRS:
        for p in sorted(glob.glob(os.path.join(d, "r*_t*_bits.npy"))):
            idx = int(re.match(r"r(\d+)_", os.path.basename(p)).group(1))
            for c in CONFIGS:
                for v in VARIANTS:
                    jobs.append((p, idx, c, v))
    print(len(jobs), "decodes", flush=True)
    with Pool(2) as pool:
        out = pool.map(job, jobs, chunksize=4)
    json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "real1.json"), "w"))
    # summary: per dir x cfg x variant: bit-exact count, adopted count
    keys = sorted({(o["dir"], o["cfg"]) for o in out}, key=lambda k: (DIRS.index("/tmp/" + k[0]), CONFIGS.index(next(c for c in CONFIGS if c[0] == k[1]))))
    print(f"{'set':26s} {'cfg':8s} " + "  ".join(f"{v:>14s}" for v in VARIANTS) + "   (bit-exact/N, adopted)")
    for d, c in keys:
        cells = []
        for v in VARIANTS:
            r = [o for o in out if o["dir"] == d and o["cfg"] == c and o["variant"] == v]
            cells.append(f"{sum(o['err'] == 0 for o in r):2d}/{len(r):2d} ad {sum(o['ppm'] != 0 for o in r):2d}")
        print(f"{d:26s} {c:8s} " + "  ".join(f"{x:>14s}" for x in cells))
    # flips relative to ship
    print("\nFrames whose outcome differs from 'ship' (err ship -> variant):")
    for v in VARIANTS[1:]:
        for o in out:
            if o["variant"] != "ship":
                continue
            m = next(x for x in out if x["variant"] == v and x["dir"] == o["dir"] and x["cap"] == o["cap"] and x["cfg"] == o["cfg"])
            if (o["err"] == 0) != (m["err"] == 0):
                print(f"  {v:13s} {o['dir']} {o['cap']} {o['cfg']:7s}: {o['err']}e (ppm {o['ppm']:.0f}) -> {m['err']}e (ppm {m['ppm']:.0f})")
