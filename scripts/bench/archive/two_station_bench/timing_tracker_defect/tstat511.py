"""Slope t-statistics on FTX-twin sim frames (true ppm 0) under the real-part and complex per-run
metrics, plus the same for a clean channel at genuine ppm — where must the gate threshold sit?"""
import os, sys
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists()) / "scripts" / "bench" / "two_station_bench"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from dataclasses import replace
from arq.rate_control import DEFAULT_LADDER
from arq.phy import RungLink
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_qam import build_qam_link
from radio.tnc import make_hf_channel
import qam_ftx_twin as Q
Q.D = "/tmp/qam_diag"
g = Q.measured_channel()


def tstats(ota, mf, s0, meta, use_complex):
    sps = ota.pm.sps
    known = np.asarray(meta["known"], bool); kval = np.real(np.asarray(meta["kval"]))
    jk = np.where(known)[0]; runs = np.split(jk, np.where(np.diff(jk) != 1)[0] + 1)
    half = sps / 2.0; grid = np.linspace(-half, half, sps + 1); step = grid[1] - grid[0]
    off = 0.0; jc = []; offs = []
    for run in runs:
        v = kval[run]; nominal = s0 + run * sps; cand = off + grid
        if use_complex:
            met = np.array([abs(np.sum(v * ota._interp(mf, nominal + d))) for d in cand])
        else:
            met = np.array([abs(np.sum(v * np.real(ota._interp(mf, nominal + d)))) for d in cand])
        ki = int(np.argmax(met)); best = cand[ki]
        if 0 < ki < cand.size - 1:
            y0, y1, y2 = met[ki - 1], met[ki], met[ki + 1]; den = y0 - 2 * y1 + y2
            if den != 0.0: best = cand[ki] + 0.5 * (y0 - y2) / den * step
        off = best; jc.append(float(run.mean())); offs.append(float(best))
    jc = np.array(jc); offs = np.array(offs)
    A = np.vstack([np.ones(jc.size), jc]).T
    a, b = np.linalg.lstsq(A, offs, rcond=None)[0]
    resid = offs - (a + b * jc); sigma = np.sqrt(np.sum(resid ** 2) / (jc.size - 2))
    se_b = sigma / np.sqrt(np.sum((jc - jc.mean()) ** 2))
    return b / 20 * 1e6, b / se_b, offs


def frame(idx, chan, ppm, snr, seed, nf=1):
    rng = np.random.default_rng(seed); rl = RungLink(idx)
    msgs = [rng.integers(0, 2, rl.k) for _ in range(nf)]
    w = np.asarray(rl.transmit_burst([m.tolist() for m in msgs]), float)
    w = np.concatenate([np.zeros(24000), w, np.zeros(24000)])
    if chan == "ftx":
        w = Q.through_twin(w, g)
    ch = make_hf_channel(48000.0, cfo_hz=-38.0, clock_ppm=ppm, snr4k_db=snr, seed=seed)
    return np.asarray(ch(w), float), rl._meta


if __name__ == "__main__":
    cfg = replace(DEFAULT_LADDER[0].turbo_config, n_taps=20)
    ota = OTALink(build_qam_link(cfg), PassbandModem(), OTALinkConfig(ls=16, m=16))
    print("FTX twin, true ppm 0, +28 dB, rung 0 (12 seeds): slope ppm / t under real-part and complex metrics")
    tr, tc = [], []
    for seed in range(500, 512):
        y, meta = frame(0, "ftx", 0.0, 28.0, seed)
        mf, info = ota._gate_and_acquire(y, meta, int(meta["n"]), None)
        pr, t1, o1 = tstats(ota, mf, info.frame_start, meta, False)
        pc, t2, o2 = tstats(ota, mf, info.frame_start, meta, True)
        tr.append(t1); tc.append(t2)
        print(f"  seed {seed}: real {pr:+5.0f} ppm t {t1:+5.2f}  offsets {np.round(o1,1)} | complex {pc:+5.0f} ppm t {t2:+5.2f}")
    print(f"  max |t| real {max(abs(x) for x in tr):.2f}, complex {max(abs(x) for x in tc):.2f}")
    print("\nclean AWGN, genuine ppm, +23 dB, rung 0 (single 630-symbol frame): the t the gate must PASS")
    for ppm in (50.0, 100.0, 200.0, 400.0):
        ts = []
        for seed in range(700, 706):
            y, meta = frame(0, "awgn", ppm, 23.0, seed)
            mf, info = ota._gate_and_acquire(y, meta, int(meta["n"]), None)
            pr, t1, _ = tstats(ota, mf, info.frame_start, meta, False)
            ts.append((pr, t1))
        print(f"  true {ppm:+5.0f}: reported " + " ".join(f"{p:+5.0f}(t{t:+4.1f})" for p, t in ts))
    print("\nclean AWGN, genuine ppm, +23 dB, rung 3 (BPSK, 2904 symbols, 42 runs):")
    cfg8 = replace(DEFAULT_LADDER[3].turbo_config, n_taps=6)
    ota8 = OTALink(build_qam_link(cfg8), PassbandModem(), OTALinkConfig(ls=16, m=16))
    for ppm in (10.0, 30.0, 100.0):
        ts = []
        for seed in range(700, 704):
            y, meta = frame(8, "awgn", ppm, 20.0, seed)
            mf, info = ota8._gate_and_acquire(y, meta, int(meta["n"]), None)
            pr, t1, _ = tstats(ota8, mf, info.frame_start, meta, False)
            ts.append((pr, t1))
        print(f"  true {ppm:+5.0f}: reported " + " ".join(f"{p:+5.0f}(t{t:+5.1f})" for p, t in ts))
