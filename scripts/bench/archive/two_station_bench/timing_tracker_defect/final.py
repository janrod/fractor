"""Confirmation pass for the candidate fix variants on real captures + every sim experiment."""
import os, sys, glob, re, json
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists()) / "scripts" / "bench" / "two_station_bench"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from multiprocessing import Pool
import numpy as np
import real1, sim1

VS = sys.argv[1].split(",") if len(sys.argv) > 1 else ["gate4", "gatea4"]
N = 12


def job(args):
    kind, a = args
    return (kind, real1.job(a) if kind == "real" else sim1.job(a))


if __name__ == "__main__":
    import qam_ftx_twin as Q
    Q.D = "/tmp/qam_diag"; g = Q.measured_channel()
    jobs = []
    for d in real1.DIRS:
        for p in sorted(glob.glob(os.path.join(d, "r*_t*_bits.npy"))):
            idx = int(re.match(r"r(\d+)_", os.path.basename(p)).group(1))
            for c in real1.CONFIGS:
                for v in VS:
                    jobs.append(("real", (p, idx, c, v)))
    for v in VS:
        for t in range(N):
            for snr in (23.0, 28.0):
                for cfg in (("T2 n20", True, 20), ("T2 n12", True, 12)):
                    jobs.append(("sim", ("ftx", 0, 0.0, snr, 500 + t, 1, cfg, v, g)))
            for ppm in (0.0, 60.0, 100.0, 150.0):
                jobs.append(("sim", ("awgn", 0, ppm, 23.0, 900 + t, 8, ("T2 n20", True, 20), v, g)))
            for chan, ppm in (("ftx", 100.0), ("ftx", 300.0), ("echo", 300.0)):
                jobs.append(("sim", (chan, 0, ppm, 28.0, 1100 + t, 1, ("T2 n20", True, 20), v, g)))
            for ppm in (0.0, 60.0):
                jobs.append(("sim", ("ftx", 0, ppm, 28.0, 1300 + t, 8, ("T2 n20", True, 20), v, g)))
            for ppm in (50.0, 200.0, 400.0):
                jobs.append(("sim", ("awgn", 0, ppm, 23.0, 700 + t, 1, ("T2 n20", True, 20), v, g)))
    print(len(jobs), "jobs", flush=True)
    with Pool(4) as pool:
        out = pool.map(job, jobs, chunksize=2)
    json.dump(out, open("final.json", "w"))
    real = [o for k, o in out if k == "real"]; sim = [o for k, o in out if k == "sim"]
    print("REAL captures (bit-exact/N, adopted):")
    for d in real1.DIRS:
        for c, _, _ in real1.CONFIGS:
            cells = []
            for v in VS:
                r = [o for o in real if o["dir"] == os.path.basename(d) and o["cfg"] == c and o["variant"] == v]
                cells.append(f"{v:7s} {sum(o['err']==0 for o in r):2d}/{len(r):2d} ad {sum(o['ppm']!=0 for o in r):2d}")
            print(f"  {os.path.basename(d):24s} {c:8s} " + "   ".join(cells))
    print("SIM:")
    keys = sorted({(o["chan"], o["ppm"], o["snr"], o["nf"], o["cfg"]) for o in sim})
    for chan, ppm, snr, nf, cfg in keys:
        cells = []
        for v in VS:
            r = [o for o in sim if (o["chan"], o["ppm"], o["snr"], o["nf"], o["cfg"], o["variant"]) == (chan, ppm, snr, nf, cfg, v)]
            ok = sum(e == 0 for o in r for e in o["errs"]); n = sum(len(o["errs"]) for o in r)
            ad = [o["rep_ppm"] for o in r if o["rep_ppm"] != 0.0]
            mp = f"{np.mean(ad):+5.0f}±{np.std(ad):3.0f}" if ad else "    -    "
            cells.append(f"{v:7s} {ok:3d}/{n:3d} ad {len(ad):2d}/{len(r):2d} {mp}")
        print(f"  {chan:5s} {ppm:+5.0f} ppm {snr:3.0f} dB x{nf} {cfg:7s} " + "   ".join(cells))
