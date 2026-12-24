"""Tonight's test #1: find the receive level where the FTX-1F leaves its overload state.

The FTX-1F adds ~9 dB of in-burst impairment above a level threshold, generated AFTER its IF filter
(README section 3). LS-SINR tracks level at -2.4 dB per dB; every burst at RXpk <= 0.395 decoded rung 0,
every one at >= -15.0 dBFS failed. This sweeps the transmitted burst peak downward and, for each level,
reports both the decodes and the DETECTOR that says whether the receiver is in the dirty state:

    OOB = (3300-3900 Hz power during the burst) - (same band in the keyed gap)

That band is where the FTX's own IF filter sits ~50 dB down, so in the clean state the burst adds
nothing there (OOB ~ 0 dB) and in the dirty state it lifts ~40 dB. Judge the level by OOB, not by
whether a frame happened to decode.

Env: TX / RX (default tx500 -> ftx1f), PEAKS (default 0.45,0.32,0.22,0.16,0.11), RUNGS (default 2,1,0),
N (trials per cell, default 2), AIRSPY=1 to also capture the SDR reference, OUTDIR.
Fail-closed PTT; every capture saved. Run from the repo root.
"""
import os, sys, json, time
from dataclasses import replace
import numpy as np
from scipy.signal import welch
sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, keyed_capture, airspy_audio, FS
from arq.rate_control import DEFAULT_LADDER
from arq.phy import RungLink
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_qam import build_qam_link

PEAKS = [float(p) for p in os.environ.get("PEAKS", "0.45,0.32,0.22,0.16,0.11").split(",")]
RUNGS = [int(r) for r in os.environ.get("RUNGS", "0").split(",")]
N = int(os.environ.get("N", "2"))
USE_AIR = os.environ.get("AIRSPY", "0") == "1"
CONFIGS = [("n6", False, 6), ("T2n12", True, 12), ("T2n20", True, 20)]


def decode(x, idx, bits, nt, frac):
    cfg = replace(DEFAULT_LADDER[idx].turbo_config, n_taps=nt)
    link = build_qam_link(cfg)
    ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=RungLink._OTA_LS, m=RungLink._OTA_M))
    res, info = (ota.receive_burst_fs if frac else ota.receive_burst)(np.asarray(x, float),
                                                                     RungLink(idx)._meta, 1)
    r0 = res[0]
    b = None if r0 is None else getattr(r0, "message_bits", None)
    if b is None:
        return "nf", info.snr4k_db
    ne = int(np.sum(np.asarray(b, int) != np.asarray(bits, int)))
    return ("OK" if ne == 0 else f"{ne}e"), info.snr4k_db


def levels(x, fs=FS):
    """(RXpk, burst rms dBFS, OOB detector dB). OOB ~0 = clean, ~+40 = the dirty state."""
    w = int(0.1 * fs)
    env = np.array([np.sqrt(np.mean(x[i:i + w] ** 2)) for i in range(0, x.size - w, w)])
    if env.size < 4:
        return float(np.abs(x).max()), float("nan"), float("nan")
    t = int(np.argmax(env)) * w
    burst = x[t:t + int(0.3 * fs)]
    gap = x[max(0, t - int(0.8 * fs)):max(0, t - int(0.3 * fs))]   # keyed but silent, before the burst
    out = [float(np.abs(x).max()), 20 * np.log10(np.sqrt(np.mean(burst ** 2)) + 1e-20)]
    if gap.size > 4096 and burst.size > 4096:
        fb, Pb = welch(burst, fs, nperseg=2048)
        fg, Pg = welch(gap, fs, nperseg=2048)
        m = (fb >= 3300) & (fb < 3900)
        out.append(10 * np.log10(np.mean(Pb[m]) / np.mean(Pg[m])))
    else:
        out.append(float("nan"))
    return tuple(out)


if __name__ == "__main__":
    tx, rx = Rig(os.environ.get("TX", "tx500")), Rig(os.environ.get("RX", "ftx1f"))
    OUT = os.environ.get("OUTDIR", f"/tmp/qam_level_{tx.name}_to_{rx.name}")
    os.makedirs(OUT, exist_ok=True)
    log = []
    print(f"{tx.name} -> {rx.name}, peaks {PEAKS}, rungs {RUNGS}, N={N}")
    print("OOB = in-burst 3300-3900 Hz minus the same band in the keyed gap. ~0 dB clean, ~+40 dirty.\n")
    print(f"{'peak':>5} {'rung':>4} {'t':>2} {'RXpk':>6} {'rms dBFS':>9} {'OOB dB':>7} {'snr4k':>6}  "
          + "  ".join(f"{c[0]:>6}" for c in CONFIGS))
    for peak in PEAKS:
        for idx in RUNGS:
            rl = RungLink(idx)
            for t in range(N):
                bits = np.random.default_rng(6000 + 31 * t + idx).integers(0, 2, rl.k).tolist()
                base = np.asarray(rl.transmit_burst([bits]), np.float32)
                base = base / np.max(np.abs(base)) * peak
                tag = f"p{peak:.2f}_r{idx}_t{t}"
                cap = os.path.join(OUT, tag + "_air.iq") if USE_AIR else None
                rx_a, capped = keyed_capture(tx, rx, base, airspy_path=cap)
                np.save(os.path.join(OUT, tag + "_rx.npy"), rx_a)
                np.save(os.path.join(OUT, tag + "_bits.npy"), np.asarray(bits, np.int8))
                if USE_AIR and capped:
                    np.save(os.path.join(OUT, tag + "_air.npy"), airspy_audio(capped)); os.remove(capped)
                pk, rms, oob = levels(rx_a)
                cells, snr = [], float("nan")
                for lab, frac, nt in CONFIGS:
                    r, s = decode(rx_a, idx, bits, nt, frac); cells.append(f"{r:>6}"); snr = s
                print(f"{peak:>5.2f} {idx:>4} {t:>2} {pk:>6.3f} {rms:>9.1f} {oob:>7.1f} {snr:>6.1f}  "
                      + "  ".join(cells), flush=True)
                log.append({"peak": peak, "rung": idx, "trial": t, "rxpk": pk, "rms_dbfs": rms,
                            "oob_db": oob, "snr4k": float(snr),
                            **{c[0]: v.strip() for c, v in zip(CONFIGS, cells)}})
                json.dump(log, open(os.path.join(OUT, "level_sweep_log.json"), "w"), indent=1)
    for r in (tx, rx):
        if r.keyed():
            r.ptt(False)
    print("\nPTT down:", " ".join(f"{r.name}={'KEYED!' if r.keyed() else 'ok'}" for r in (tx, rx)),
          f"| captures + log in {OUT}")
    print("Read it: the lowest peak whose OOB is ~0 dB is the clean operating point; compare decodes there.")
