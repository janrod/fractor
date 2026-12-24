"""Equalizer-span sweep through a real receiver, any TX -> RX pair (the 16QAM root-cause test).

2026-09-12, TX-500 -> FTX-1F: the FTX-1F's receive filters smear a symbol over ~5-6 symbols, past the
QAM rungs' shipping 6-tap equalizer. A fractionally spaced (T/2) n12 equalizer took 16QAM from 0/12
to 9/12 live (README section 3). This harness repeats that for any pair, to answer whether the wider
span is radio-specific or needed by real SSB receivers generally: N bursts of each 16QAM rung, keyed
on TX, captured on RX and on the AirSpy (control), every capture SAVED, each RX capture decoded with
several receiver-only equalizer configurations (the waveform never changes). It also fits each RX
capture's channel against the known TX at 41 and 161 taps -- a big 41 -> 161 gain means a long
(dispersive) receive channel.

Env: TX / RX = tx500 | ftx1f | ic7300 (default tx500 -> ftx1f), PEAK (digital burst peak from
drive_knee.py, default 0.45), N (trials/rung, default 4), RUNGS (default "2,1,0"), OUTDIR, TUNE.
Fail-closed PTT.
"""
import sys, os, json
from dataclasses import replace
import numpy as np
sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, keyed_capture, airspy_audio, FS
import sinr_tools as T
from arq.rate_control import DEFAULT_LADDER
from arq.phy import RungLink
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_qam import build_qam_link

PEAK = float(os.environ.get("PEAK", "0.45")); N = int(os.environ.get("N", "4"))
RUNGS = [int(r) for r in os.environ.get("RUNGS", "0").split(",")]
# (label, n_taps or None = shipping turbo_config, fractionally spaced?)
CONFIGS = [("n6 ship", None, False), ("n12", 12, False), ("T2 ship", None, True),
           ("T2 n12", 12, True), ("T2 n20", 20, True)]


def decode(x, idx, bits, nt, frac):
    if nt is None:
        r = RungLink(idx, frac_spaced=frac); res, info = r.receive_burst(np.asarray(x, float), 1, fs=r.fs)
        b = res[0].bits
    else:
        cfg = replace(DEFAULT_LADDER[idx].turbo_config, n_taps=nt); link = build_qam_link(cfg)
        ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=RungLink._OTA_LS, m=RungLink._OTA_M))
        res, info = (ota.receive_burst_fs if frac else ota.receive_burst)(np.asarray(x, float), RungLink(idx)._meta, 1)
        r0 = res[0]; b = None if r0 is None else getattr(r0, "message_bits", None)
    if b is None:
        return "nf", info.snr4k_db
    ne = int(np.sum(np.asarray(b, int) != np.asarray(bits, int)))
    return ("OK" if ne == 0 else f"{ne}e"), info.snr4k_db


if __name__ == "__main__":
    tx, rx = Rig(os.environ.get("TX", "tx500")), Rig(os.environ.get("RX", "ftx1f"))
    pair = f"{tx.name}_to_{rx.name}"
    OUT = os.environ.get("OUTDIR", f"/tmp/qam_eq_{pair}"); os.makedirs(OUT, exist_ok=True)
    log = []; tally = {}
    print(f"{tx.name} -> {rx.name}  PEAK {PEAK}, N {N}/rung, rungs {RUNGS}. RX decoded with: "
          + ", ".join(c[0] for c in CONFIGS) + "; AirSpy with n6 ship")
    for idx in RUNGS:
        rl = RungLink(idx)
        for t in range(N):
            # SEED shifts the payloads: a confirmation run must not reuse the data a configuration
            # was selected on (the T/2 n12-20 choice was picked across configs on one 12-burst set).
            bits = np.random.default_rng(int(os.environ.get("SEED", "0")) + 1000 * idx + t).integers(0, 2, rl.k).tolist()
            base = np.asarray(rl.transmit_burst([bits]), np.float32); base = base / np.max(np.abs(base)) * PEAK
            tag = f"r{idx}_t{t}"
            rx_a, cap = keyed_capture(tx, rx, base, airspy_path=os.path.join(OUT, tag + "_air.iq"))
            air_a = airspy_audio(cap); os.remove(cap)
            np.save(os.path.join(OUT, f"{tag}_rx.npy"), rx_a); np.save(os.path.join(OUT, f"{tag}_air.npy"), air_a)
            np.save(os.path.join(OUT, f"{tag}_bits.npy"), np.asarray(bits, np.int8))
            a, sa = decode(air_a, idx, bits, None, False)
            q41 = T.ls_sinr(rx_a, base, ntaps=41); q161 = T.ls_sinr(rx_a, base, ntaps=161, nblocks=1)
            row = {"rung": idx, "trial": t, "airspy": a, "airspy_snr": round(float(sa), 1),
                   "ls41": round(float(q41["sinr4k_db"]), 1), "ls161": round(float(q161["sinr4k_db"]), 1)}
            cells = []
            for lab, nt, fr in CONFIGS:
                r, s = decode(rx_a, idx, bits, nt, fr)
                row[lab] = r; row["rx_snr"] = round(float(s), 1); cells.append(f"{lab}:{r:>4}")
                tally.setdefault((idx, lab), []).append(r == "OK")
            tally.setdefault((idx, "AirSpy"), []).append(a == "OK")
            log.append(row)
            print(f"rung {idx} t{t}: {rx.name} snr {row['rx_snr']:5.1f} LS41/161 {row['ls41']:5.1f}/{row['ls161']:5.1f} | "
                  + "  ".join(cells) + f" | AirSpy {a} ({row['airspy_snr']})", flush=True)
    json.dump(log, open(os.path.join(OUT, "eq_sweep_log.json"), "w"), indent=1)
    print(f"\nTally {tx.name} -> {rx.name} (bit-exact / trials):")
    for idx in RUNGS:
        print(f"  rung {idx}: " + "  ".join(f"{lab} {sum(tally[(idx, lab)])}/{len(tally[(idx, lab)])}"
                                            for lab in [c[0] for c in CONFIGS] + ["AirSpy"]))
    print("PTT down:", " ".join(f"{r.name}={'KEYED!' if r.keyed() else 'ok'}" for r in (tx, rx)),
          f"| captures + log in {OUT}")
