"""Ground-truth sim: does the tracker adopt spurious slopes on a dispersive channel with a
KNOWN zero clock offset, and does it still track genuine offsets on a clean one?

channels: awgn (flat), echo (2-ray, 1.0 ms @ 0.7), ftx (measured 161-tap FTX-1F twin)
Usage: sim1.py <exp> [N]   exp in {disp0, clean_ppm, burst_ppm, disp_ppm}
"""
import os, sys, json
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists()) / "scripts" / "bench" / "two_station_bench"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dataclasses import replace
from multiprocessing import Pool
import numpy as np

EXP = sys.argv[1] if len(sys.argv) > 1 else "disp0"
N = int(sys.argv[2]) if len(sys.argv) > 2 else 12
G = None


def measured_channel():
    import qam_ftx_twin as Q
    Q.D = "/tmp/qam_diag"
    return Q.measured_channel()


def job(args):
    chan, idx, ppm, snr, seed, n_frames, (lab, frac, nt), variant, g = args
    import otalink_patch
    from arq.rate_control import DEFAULT_LADDER
    from arq.phy import RungLink
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link
    from radio.tnc import make_hf_channel
    otalink_patch.apply(variant)
    rng = np.random.default_rng(seed)
    rl = RungLink(idx)
    msgs = [rng.integers(0, 2, rl.k) for _ in range(n_frames)]
    w = np.asarray(rl.transmit_burst([m.tolist() for m in msgs]), float)
    w = np.concatenate([np.zeros(24000), w, np.zeros(24000)])
    if chan == "ftx":
        import qam_ftx_twin as Q
        w = Q.through_twin(w, g)
        ch = make_hf_channel(48000.0, cfo_hz=-38.0, clock_ppm=ppm, snr4k_db=snr, seed=seed)
    elif chan == "echo":
        ch = make_hf_channel(48000.0, cfo_hz=-38.0, echo_ms=1.0, echo_gain=0.7, clock_ppm=ppm, snr4k_db=snr, seed=seed)
    else:
        ch = make_hf_channel(48000.0, cfo_hz=-38.0, clock_ppm=ppm, snr4k_db=snr, seed=seed)
    y = np.asarray(ch(w), float)
    cfg = replace(DEFAULT_LADDER[idx].turbo_config, n_taps=nt, n_turbo=8)
    link = build_qam_link(cfg)
    ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=RungLink._OTA_LS, m=RungLink._OTA_M,
                                                       track_timing=(variant != "off")))
    res, info = (ota.receive_burst_fs if frac else ota.receive_burst)(y, rl._meta, n_frames)
    errs = []
    for r, m in zip(res, msgs):
        b = None if r is None else getattr(r, "message_bits", None)
        errs.append(-1 if b is None else int(np.sum(np.asarray(b, int) != m)))
    return dict(chan=chan, rung=idx, ppm=ppm, snr=snr, seed=seed, nf=n_frames, cfg=lab, variant=variant,
                errs=errs, rep_ppm=float(info.clock_ppm))


if __name__ == "__main__":
    g = measured_channel()
    jobs = []
    if EXP == "disp0":      # dispersive channels, true ppm = 0: spurious adoption + decode loss
        for chan in ("ftx", "echo", "awgn"):
            for snr in (23.0, 28.0):
                for cfg in (("T2 n20", True, 20), ("T2 n12", True, 12)):
                    for v in ("ship", "off", "gate", "gate+complex"):
                        for t in range(N):
                            jobs.append((chan, 0, 0.0, snr, 500 + t, 1, cfg, v, g))
    elif EXP == "clean_ppm":  # flat channel, genuine ppm: reported ppm accuracy + decode
        for ppm in (0.0, 50.0, 100.0, 200.0, 400.0, -200.0):
            for cfg in (("T2 n20", True, 20), ("n6 ship", False, 6)):
                for v in ("ship", "off", "gate", "gate+complex"):
                    for t in range(N):
                        jobs.append(("awgn", 0, ppm, 23.0, 700 + t, 1, cfg, v, g))
    elif EXP == "burst_ppm":  # 8-frame bursts, flat channel: the re-anchoring claim
        for ppm in (0.0, 30.0, 60.0, 100.0, 150.0):
            for v in ("ship", "off", "gate", "gate+complex"):
                for t in range(N):
                    jobs.append(("awgn", 0, ppm, 23.0, 900 + t, 8, ("T2 n20", True, 20), v, g))
    elif EXP == "disp_ppm":   # dispersive channel WITH genuine ppm: does the gate cost decodes?
        for chan in ("ftx", "echo"):
            for ppm in (100.0, 300.0):
                for v in ("ship", "off", "gate", "gate+complex"):
                    for t in range(N):
                        jobs.append((chan, 0, ppm, 28.0, 1100 + t, 1, ("T2 n20", True, 20), v, g))
    elif EXP == "burst_disp":  # 8-frame bursts through the FTX twin, ppm 0 and 60
        for ppm in (0.0, 60.0):
            for v in ("ship", "off", "gate", "gate+complex"):
                for t in range(N):
                    jobs.append(("ftx", 0, ppm, 28.0, 1300 + t, 8, ("T2 n20", True, 20), v, g))
    print(EXP, len(jobs), "jobs", flush=True)
    with Pool(4) as pool:
        out = pool.map(job, jobs, chunksize=2)
    json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), f"sim1_{EXP}.json"), "w"))
    keys = sorted({(o["chan"], o["ppm"], o["snr"], o["cfg"]) for o in out})
    vs = ["ship", "off", "gate", "gate+complex"]
    print(f"{'chan':5s} {'ppm':>6s} {'snr':>4s} {'cfg':8s} " + "  ".join(f"{v:>26s}" for v in vs) + "   (frames bit-exact/N | adopted | mean rep ppm of adopted)")
    for chan, ppm, snr, cfg in keys:
        cells = []
        for v in vs:
            r = [o for o in out if (o["chan"], o["ppm"], o["snr"], o["cfg"], o["variant"]) == (chan, ppm, snr, cfg, v)]
            ok = sum(e == 0 for o in r for e in o["errs"]); n = sum(len(o["errs"]) for o in r)
            ad = [o["rep_ppm"] for o in r if o["rep_ppm"] != 0.0]
            mp = f"{np.mean(ad):+6.0f}±{np.std(ad):4.0f}" if ad else "     -     "
            cells.append(f"{ok:3d}/{n:3d} ad {len(ad):2d}/{len(r):2d} {mp}")
        print(f"{chan:5s} {ppm:+6.0f} {snr:4.0f} {cfg:8s} " + "  ".join(f"{c:>26s}" for c in cells), flush=True)
