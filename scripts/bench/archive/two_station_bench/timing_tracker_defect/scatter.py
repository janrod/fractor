"""Acquisition-only statistics on every capture (no decode): per-run offset scatter, LS slope,
its t-statistic, and the in-sample score margin the adopt rule sees. Cheap."""
import os, sys, glob, re
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
import numpy as np
from dataclasses import replace
from arq.rate_control import DEFAULT_LADDER
from arq.phy import RungLink
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_qam import build_qam_link

DIRS = ["/tmp/qam_eq", "/tmp/qam_eq_tx500_to_ftx1f", "/tmp/qam_eq_tx500_to_ic7300", "/tmp/qam_eq_ftx1f_to_tx500"]


def fit_stats(ota, mf, s0, meta):
    sps = ota.pm.sps
    known = np.asarray(meta["known"], bool); kval = np.real(np.asarray(meta["kval"]))
    jk = np.where(known)[0]; runs = np.split(jk, np.where(np.diff(jk) != 1)[0] + 1)
    half = sps / 2.0; grid = np.linspace(-half, half, sps + 1); step = grid[1] - grid[0]
    off = 0.0; jc = []; offs = []
    for run in runs:
        v = kval[run]; nominal = s0 + run * sps; cand = off + grid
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
    return a, b, offs, sigma, b / se_b


if __name__ == "__main__":
    rows = []
    for d in DIRS:
        for p in sorted(glob.glob(os.path.join(d, "r*_t*_bits.npy"))):
            idx = int(re.match(r"r(\d+)_", os.path.basename(p)).group(1))
            src = next(c for c in (p.replace("_bits.npy", "_rx.npy"), p.replace("_bits.npy", "_ftx.npy")) if os.path.exists(c))
            x = np.load(src).astype(float)
            cfg = replace(DEFAULT_LADDER[idx].turbo_config, n_taps=20)
            ota = OTALink(build_qam_link(cfg), PassbandModem(), OTALinkConfig(ls=RungLink._OTA_LS, m=RungLink._OTA_M))
            meta = RungLink(idx)._meta
            mf, info = ota._gate_and_acquire(x, meta, int(meta["n"]), None)
            k = np.arange(int(meta["n"])); pos = info.frame_start + ota.pm.sps * k
            a, b, offs, sigma, tb = fit_stats(ota, mf, info.frame_start, meta)
            st = ota._timing_score(mf, pos + a + b * k, meta); sf = ota._timing_score(mf, pos, meta)
            rows.append((os.path.basename(d), os.path.basename(p)[:5], b / 20 * 1e6, offs.std(), offs.min(), offs.max(), sigma, tb, (st / sf - 1) * 100, st > sf))
            print(f"{os.path.basename(d):24s} {os.path.basename(p)[:5]}: slope {b/20*1e6:+5.0f} ppm  offsets std {offs.std():4.2f} [{offs.min():+5.1f},{offs.max():+5.1f}] samp  resid sigma {sigma:4.2f}  t(b) {tb:+5.2f}  score margin {(st/sf-1)*100:+5.2f}%  {'ADOPT' if st > sf else 'reject'}", flush=True)
    ad = [r for r in rows if r[-1]]
    print(f"\nadopted {len(ad)}/{len(rows)}; |t(b)| of adopted: {sorted(round(abs(r[7]),2) for r in ad)}")
    print(f"per-set offset-scatter std (mean over captures): " + ", ".join(f"{d}: {np.mean([r[3] for r in rows if r[0]==os.path.basename(d)]):.2f}" for d in DIRS))
