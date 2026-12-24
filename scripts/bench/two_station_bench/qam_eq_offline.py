"""Offline equalizer sweep over saved qam_eq_sweep.py captures (no radio).

Re-decodes every saved FTX-1F (and AirSpy) 16QAM capture across receiver-only equalizer
configurations -- fractionally spaced (T/2) or symbol-spaced, n_taps, n_turbo -- to find the span
that closes rungs v4-1/0 as well as rung v4-2. The configuration picked here is chosen ON these captures,
so it must be confirmed on fresh live captures before it counts as a result.

Usage (repo root): python scripts/bench/two_station_bench/qam_eq_offline.py [dir]   (default /tmp/qam_eq)
"""
import os, sys, glob, re
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
from dataclasses import replace
from multiprocessing import Pool
import numpy as np
sys.path.insert(0, ".")

D = sys.argv[1] if len(sys.argv) > 1 else "/tmp/qam_eq"
# (label, fractionally spaced?, n_taps, n_turbo)
CONFIGS = [("n6 ship", False, 6, 8), ("n8", False, 8, 8), ("n10", False, 10, 8), ("n12", False, 12, 8),
           ("T2 n8", True, 8, 8), ("T2 n12", True, 12, 8), ("T2 n16", True, 16, 8), ("T2 n20", True, 20, 8),
           ("T2 n24", True, 24, 8), ("T2 n32", True, 32, 8), ("T2 n16 it16", True, 16, 16)]


def job(args):
    path, idx, which, (lab, frac, nt, it) = args
    from arq.rate_control import DEFAULT_LADDER
    from arq.phy import RungLink
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link
    # qam_eq_sweep writes <tag>_rx.npy / <tag>_air.npy; the first (TX-500 -> FTX-1F) runs wrote
    # <tag>_ftx.npy for the receiver. Accept either so old capture sets still re-decode.
    cands = [path.replace("_bits.npy", f"_{which}.npy")]
    if which == "rx":
        cands.append(path.replace("_bits.npy", "_ftx.npy"))
    src = next((c for c in cands if os.path.exists(c)), None)
    if src is None:
        raise SystemExit(f"no {which} capture beside {path}")
    x = np.load(src).astype(float)
    bits = np.load(path).astype(int)
    cfg = replace(DEFAULT_LADDER[idx].turbo_config, n_taps=nt, n_turbo=it)
    link = build_qam_link(cfg)
    ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=RungLink._OTA_LS, m=RungLink._OTA_M))
    res, _ = (ota.receive_burst_fs if frac else ota.receive_burst)(x, RungLink(idx)._meta, 1)
    r0 = res[0]; b = None if r0 is None else getattr(r0, "message_bits", None)
    ne = -1 if b is None else int(np.sum(np.asarray(b, int) != bits))
    return (idx, os.path.basename(path), which, lab, ne)


if __name__ == "__main__":
    caps = sorted(glob.glob(os.path.join(D, "r*_t*_bits.npy")))
    jobs = []
    for p in caps:
        idx = int(re.match(r"r(\d+)_", os.path.basename(p)).group(1))
        for c in CONFIGS:
            jobs.append((p, idx, "ftx", c))
        jobs.append((p, idx, "air", CONFIGS[0]))
    with Pool(4) as pool:
        out = pool.map(job, jobs)
    rungs = sorted({o[0] for o in out})
    print(f"{len(caps)} captures, {len(jobs)} decodes. Bit-exact / trials (median bit errors of the failures):")
    for idx in rungs:
        cells = []
        for lab in [c[0] for c in CONFIGS]:
            r = [o[4] for o in out if o[0] == idx and o[2] == "ftx" and o[3] == lab]
            fails = [e for e in r if e != 0]
            cells.append(f"{lab} {sum(e == 0 for e in r)}/{len(r)}" + (f" ({int(np.median(fails))})" if fails else ""))
        air = [o[4] for o in out if o[0] == idx and o[2] == "air"]
        print(f"  rung {idx}: " + "  ".join(cells) + f"  | AirSpy {sum(e == 0 for e in air)}/{len(air)}")
