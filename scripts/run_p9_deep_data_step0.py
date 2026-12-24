#!/usr/bin/env python3
"""Step 0 of `prd_deep_data_2026-10-13.md`: k = 972 waveforms below rung 7. `sim`.

Arms (all 972-bit blocks, k9_r13 convolutional payload, rung 7's or 16's preamble):
* ``r19``: rung 7 as shipped (32-FSK, 34.19 Bd, spacing 1/T), the control;
* ``r19_half``: rung 7 at half the baud with the spacing tracking it (option B);
* ``r16_k972``: rung 4's 2-FSK 50 Bd waveform carrying a 972-bit block (option A).

The crawl harness's channel (`run_crawl_fer_surface._channel`: `ccir_moderate`, 8 Hz dial, 1.0 s lead
/ 0.5 s tail, own acquisition). Per trial the shipped decode and the DD retry's candidates
(`SplitBaudLink.dd_candidates`) are judged bit-exact. A bit-exact match stands in for the frame
CRC the station uses; ``union`` is what the CRC-gated station delivers. Falsifiers are in the PRD §4.

    python scripts/run_p9_deep_data_step0.py --seeds 128 --jobs 4 out.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from dataclasses import replace  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

GRID = {"r19": np.arange(-15.0, -9.75, 0.5), "r19_half": np.arange(-18.0, -12.75, 0.5),
        "r16_k972": np.arange(-17.0, -11.75, 0.5)}
_LINKS: dict = {}


def link(arm: str):
    from modem.split_baud import SplitBaudLink, rung_config
    if arm not in _LINKS:
        if arm == "r19":
            cfg = rung_config(7, message_len=972)
        elif arm == "r19_half":
            c = rung_config(7, message_len=972)
            cfg = replace(c, payload_baud=c.payload_baud / 2,
                          payload_tone_spacing=c.payload_tone_spacing / 2)
        elif arm == "r16_k972":
            cfg = rung_config(4, message_len=972)
        else:
            raise ValueError(arm)
        _LINKS[arm] = SplitBaudLink(cfg)
    return _LINKS[arm]


def trial(job):
    arm, snr, sd = job
    import run_crawl_fer_surface as C
    L = link(arm)
    fs = float(L.cfg.fs)
    seed = C._seed("moderate", float(snr), int(sd)) + 9001
    msg = np.random.default_rng(seed).integers(0, 2, 972)
    x = np.concatenate([np.zeros(int(C.LEAD_NOISE_S * fs)), L.transmit(msg),
                        np.zeros(int(C.TAIL_NOISE_S * fs))])
    y = C._channel("moderate", fs, float(snr), seed)(x)
    soft = L.receive_soft(y)
    bits, _ = L.decode_soft(soft)
    shipped = bool(np.array_equal(bits, msg))
    union = shipped or any(np.array_equal(c, msg) for c in L.dd_candidates(soft, bits))
    return {"arm": arm, "snr": float(snr), "seed": int(sd), "shipped": int(shipped),
            "union": int(union), "airtime_s": x.size / fs - C.LEAD_NOISE_S - C.TAIL_NOISE_S}


def main() -> None:
    from run_genie_phase_robust import crossing
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seeds", type=int, default=128)
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    jobs = [(arm, float(s), sd) for arm, g in GRID.items() for s in g for sd in range(a.seeds)]
    with Pool(a.jobs, maxtasksperchild=50) as pool:
        rows = pool.map(trial, jobs, chunksize=4)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(rows, indent=1))
    res = {}
    for arm in GRID:
        rr = [r for r in rows if r["arm"] == arm]
        snrs = sorted({r["snr"] for r in rr})
        fer = {k: [1 - np.mean([r[k] for r in rr if r["snr"] == s]) for s in snrs]
               for k in ("shipped", "union")}
        air = rr[0]["airtime_s"]
        res[arm] = {k: crossing(snrs, fer[k]) for k in fer}
        print(f"{arm:<10} airtime {air:5.1f} s  payload {(972 - 88) / air:5.1f} bps  "
              f"floor shipped {res[arm]['shipped']:+.2f}  with DD {res[arm]['union']:+.2f} dB")
        print("   FER union " + " ".join(f"{s:+.1f}:{f:.2f}" for s, f in zip(snrs, fer["union"])))
    b = res["r19"]["union"] - res["r19_half"]["union"]
    print(f"\nB (half baud) {b:+.2f} dB below rung 7 -> {'passes' if b >= 2.5 else 'FIRES'} (>= 2.5)")
    print(f"A (r16 at k=972) floor {res['r16_k972']['union']:+.2f} -> "
          f"{'passes' if res['r16_k972']['union'] <= -13.5 else 'FIRES'} (<= -13.5)")


if __name__ == "__main__":
    main()
