"""Exercise the EXACT proposed diff (otalink_patched.py loaded as modem.otalink) on the real
captures that flipped, on all 12 FTX-1F captures, and on the FTX-twin sim cells that carried the
defect (true ppm 0, and 8-frame bursts at true 60 ppm)."""
import os, sys, glob, re
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import patchedmod  # noqa: F401  (must precede any modem.otalink import)
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists()) / "scripts" / "bench" / "two_station_bench"))
from multiprocessing import Pool
import numpy as np
from dataclasses import replace


def real(args):
    path, idx, frac, nt = args
    import patchedmod  # noqa
    from arq.rate_control import DEFAULT_LADDER
    from arq.phy import RungLink
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link
    assert hasattr(OTALinkConfig, "track_slope_t_min")
    src = next(c for c in (path.replace("_bits.npy", "_rx.npy"), path.replace("_bits.npy", "_ftx.npy")) if os.path.exists(c))
    x = np.load(src).astype(float); bits = np.load(path).astype(int)
    link = build_qam_link(replace(DEFAULT_LADDER[idx].turbo_config, n_taps=nt, n_turbo=8))
    ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=16, m=16))
    res, info = (ota.receive_burst_fs if frac else ota.receive_burst)(x, RungLink(idx)._meta, 1)
    b = None if res[0] is None else getattr(res[0], "message_bits", None)
    ne = -1 if b is None else int(np.sum(np.asarray(b, int) != bits))
    return f"{os.path.basename(os.path.dirname(path))} {os.path.basename(path)[:5]} {'T2' if frac else 'SS'} n{nt}: {ne}e ppm {info.clock_ppm:.0f}"


def sim(args):
    ppm, seed, nf, g = args
    import patchedmod  # noqa
    from arq.rate_control import DEFAULT_LADDER
    from arq.phy import RungLink
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link
    from radio.tnc import make_hf_channel
    import qam_ftx_twin as Q
    rng = np.random.default_rng(seed); rl = RungLink(0)
    msgs = [rng.integers(0, 2, rl.k) for _ in range(nf)]
    w = np.asarray(rl.transmit_burst([m.tolist() for m in msgs]), float)
    w = Q.through_twin(np.concatenate([np.zeros(24000), w, np.zeros(24000)]), g)
    y = np.asarray(make_hf_channel(48000.0, cfo_hz=-38.0, clock_ppm=ppm, snr4k_db=28.0, seed=seed)(w), float)
    ota = OTALink(build_qam_link(replace(DEFAULT_LADDER[0].turbo_config, n_taps=20)), PassbandModem(), OTALinkConfig(ls=16, m=16))
    res, info = ota.receive_burst_fs(y, rl._meta, nf)
    ok = sum(r is not None and np.array_equal(np.asarray(r.message_bits, int), m) for r, m in zip(res, msgs))
    return ppm, nf, ok, float(info.clock_ppm)


if __name__ == "__main__":
    import qam_ftx_twin as Q
    Q.D = "/tmp/qam_diag"; g = Q.measured_channel()
    rj = [("/tmp/qam_eq/r0_t3_bits.npy", 0, True, 20), ("/tmp/qam_eq/r0_t3_bits.npy", 0, True, 12),
          ("/tmp/qam_eq/r1_t2_bits.npy", 1, True, 20), ("/tmp/qam_eq/r1_t2_bits.npy", 1, True, 12),
          ("/tmp/qam_eq/r2_t3_bits.npy", 2, False, 12)]
    for p in sorted(glob.glob("/tmp/qam_eq_tx500_to_ftx1f/r*_t*_bits.npy")):
        rj.append((p, int(re.match(r"r(\d+)_", os.path.basename(p)).group(1)), True, 12))
    sj = [(0.0, 500 + t, 1, g) for t in range(12)] + [(60.0, 1300 + t, 8, g) for t in range(12)] + [(0.0, 1300 + t, 8, g) for t in range(12)]
    with Pool(4) as pool:
        for line in pool.map(real, rj):
            print(line, flush=True)
        out = pool.map(sim, sj)
    for ppm, nf in ((0.0, 1), (0.0, 8), (60.0, 8)):
        r = [o for o in out if o[0] == ppm and o[1] == nf]
        print(f"FTX twin +28 dB, true {ppm:+.0f} ppm, x{nf} frames, T2 n20 (exact diff): {sum(o[2] for o in r)}/{nf*len(r)} bit-exact; adopted slopes {sum(o[3] != 0 for o in r)}/{len(r)}")
