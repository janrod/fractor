"""FTX-1F channel twin (sim): the receive channel MEASURED on a real capture, applied to clean
simulated bursts, so equalizer choices get statistically meaningful trial counts without airtime.

The channel is the 161-tap (+/-8.4 ms at 9.6 kHz) linear fit of the step-0 FTX capture against its
known TX waveform (`qam_structure.prep`), band-limited 150-3050 Hz, i.e. TX-500 chain + FTX-1F
receive filters as they were on 2026-09-12. Noise and a -38 Hz CFO are added after it with the
repo's calibrated `make_hf_channel`. Evidence class: sim (on a measured channel) -- it inherits
nothing the linear fit could not see.

Validation first: the twin must reproduce the live result (shipping n6 fails, T/2 n12 decodes
rung v4-2) before its counts mean anything.

Usage (repo root): python scripts/bench/two_station_bench/qam_ftx_twin.py [capture dir] [N]
"""
import os, sys
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
from dataclasses import replace
from multiprocessing import Pool
import numpy as np
from scipy.signal import resample_poly
sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

D = sys.argv[1] if len(sys.argv) > 1 else "/tmp/qam_diag"
N = int(sys.argv[2]) if len(sys.argv) > 2 else 6
CONFIGS = [("n6 ship", False, 6), ("T2 n12", True, 12), ("T2 n20", True, 20)]
SNRS = (23.0, 28.0)
RUNGS = (0,)   # v4 rungs 1/2 retired
NT = 161; HF = NT // 2


def measured_channel():
    import qam_structure as Q
    tx_ref = np.fromfile(os.path.join(D, "tx_ref.f32"), np.float32).astype(float)
    x = np.load(os.path.join(D, "ftx_audio.npy"))
    rxd, lag, txb, f = Q.prep(x, tx_ref)
    seg = rxd[lag: lag + txb.size]
    A = np.stack([txb[k: seg.size - 2 * HF + k] for k in range(NT)], axis=1)
    h, *_ = np.linalg.lstsq(A, seg[HF: seg.size - HF], rcond=None)
    g = h[::-1]                                   # impulse response, index m+HF for m in [-HF, HF]
    return g / np.sqrt(np.sum(np.abs(g) ** 2))


def through_twin(w, g):
    import sinr_tools as T
    z = T.to_baseband(w)
    zc = T._band(np.convolve(z, g)[HF: HF + z.size])
    z48 = resample_poly(zc, T.DEC, 1); n = np.arange(z48.size)
    return 2 * np.real(z48 * np.exp(2j * np.pi * T.FC * n / T.FS))


def job(args):
    idx, snr, (lab, frac, nt), seed, g = args
    from arq.rate_control import DEFAULT_LADDER
    from arq.phy import RungLink
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link
    from scripts.run_station_sim import make_hf_channel
    rng = np.random.default_rng(seed)
    rl = RungLink(idx); bits = rng.integers(0, 2, rl.k)
    w = np.asarray(rl.transmit_burst([bits.tolist()]), float)
    w = np.concatenate([np.zeros(24000), w, np.zeros(24000)])
    y = np.asarray(make_hf_channel(48000.0, cfo_hz=-38.0, snr4k_db=snr, seed=seed)(through_twin(w, g)), float)
    cfg = replace(DEFAULT_LADDER[idx].turbo_config, n_taps=nt); link = build_qam_link(cfg)
    ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=RungLink._OTA_LS, m=RungLink._OTA_M))
    res, _ = (ota.receive_burst_fs if frac else ota.receive_burst)(y, rl._meta, 1)
    r0 = res[0]; b = None if r0 is None else getattr(r0, "message_bits", None)
    return (idx, snr, lab, b is not None and np.array_equal(np.asarray(b, int), bits))


if __name__ == "__main__":
    g = measured_channel()
    # No tap-energy / peak-tap figures: the fit's regressors are band-limited (150-3050 Hz of a
    # 9.6 kHz baseband), so the out-of-band part of g is arbitrary. Only its in-band response is
    # meaningful, and that is all `through_twin` applies (it band-limits after the convolution).
    print(f"measured channel: {NT}-tap in-band fit of {D}/ftx_audio.npy")
    jobs = [(idx, snr, c, 7000 + 97 * t + idx, g) for idx in RUNGS for snr in SNRS for c in CONFIGS for t in range(N)]
    with Pool(4) as pool:
        out = pool.map(job, jobs)
    print(f"FTX channel twin, {N} trials per cell, bit-exact counts:")
    for snr in SNRS:
        for idx in RUNGS:
            cells = "  ".join(f"{lab} {sum(o[3] for o in out if o[0] == idx and o[1] == snr and o[2] == lab)}/{N}"
                              for lab, _, _ in CONFIGS)
            print(f"  +{snr:.0f} dB  rung {idx}: {cells}")
