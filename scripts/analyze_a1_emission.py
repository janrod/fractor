"""A1: the emission's width THROUGH THE PA, from an AirSpy HF+ leakage capture.

Pairs with `run_active_sounding.py --receivers airspyhf` (the bench's local measurement
receiver, `docs/reference/bench_inventory.md`): the harness keys each rung's real waveform
through the interlocked path at each RF-power step and records `utc_key_on/off` per block;
the AirSpy records the whole session as complex float32 at 768 kS/s, tuned to the dial.

Per block, over its steady interior (1 s after key-on to 0.5 s before key-off):
  * the IQ is shifted so the dial sits at 0 Hz and low-passed to a ±6 kHz span;
  * a Welch PSD at `RBW_HZ` resolution is taken, and the NOISE PSD measured over the silent
    receiver lead-in is SUBTRACTED before any power integral -- leakage coupling means noise is
    a real share of the band, and it would inflate the 99% width;
  * `bw26_hz` = outermost frequencies where the signal PSD is within 26 dB of its peak
    (47 CFR §97.3(a)(8), the USA's definition), `bw99_hz` = 0.5%..99.5% of signal power
    (ITU RR 1.153 / 電波法施行規則, Japan's definition) -- the same two conventions
    `modem.spectrum.occupied_bandwidth` applies to the generated waveform (2648 / 2333 Hz for
    the coherent family), so the through-PA figures compare directly;
  * `margin_db` = peak signal PSD over the noise PSD. The −26 dB edge is only measurable with
    real headroom below it; a block under `MIN_MARGIN_DB` is flagged, not reported as a width;
  * `adc_peak` of the raw capture over the block: near 1.0 means the AirSpy clipped.

Evidence class `RF-bench` (a real PA into a dummy load, received by leakage). A compliance
claim still needs its jurisdiction: US −26 dB ≤ 2800 Hz (§97.307), JA 99% ≤ 3000 Hz.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy import signal

FS = 768_000
SPAN_HZ = 6_000.0
RBW_HZ = 10.0
MIN_MARGIN_DB = 40.0          # the −26 dB edge needs ~14 dB of clean headroom beneath it
LIMITS = {"US_bw26_hz": 2800.0, "JA_bw99_hz": 3000.0}


def _utc(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def _load(cap: Path, t0: float, t1: float) -> np.ndarray:
    """Complex samples between capture-relative seconds t0..t1 (memory-mapped)."""
    mm = np.memmap(cap, dtype=np.complex64, mode="r")
    a, b = max(0, int(t0 * FS)), min(mm.size, int(t1 * FS))
    return np.asarray(mm[a:b])


def _baseband_psd(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    dec = int(FS // (4 * SPAN_HZ))                         # 768k -> 24 kS/s
    y = signal.decimate(x, dec, ftype="fir", zero_phase=True)
    fs2 = FS / dec
    f, p = signal.welch(y, fs=fs2, nperseg=int(fs2 / RBW_HZ), return_onesided=False,
                        scaling="density")
    order = np.argsort(f)
    f, p = f[order], p[order]
    keep = np.abs(f) <= SPAN_HZ
    return f[keep], p[keep]


def widths(f: np.ndarray, p_sig: np.ndarray) -> dict:
    """bw26 and bw99 of a noise-subtracted PSD (same conventions as modem.spectrum)."""
    s = np.clip(p_sig, 0.0, None)
    peak = s.max()
    idx = np.flatnonzero(s >= peak * 10 ** (-26 / 10))
    bw26 = float(f[idx[-1]] - f[idx[0]]) if idx.size else float("nan")
    c = np.cumsum(s) / s.sum()
    lo, hi = np.searchsorted(c, 0.005), np.searchsorted(c, 0.995)
    return {"bw26_hz": round(bw26, 1), "bw99_hz": round(float(f[hi] - f[lo]), 1),
            "f_lo26_hz": round(float(f[idx[0]]), 1), "f_hi26_hz": round(float(f[idx[-1]]), 1)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session", help="the run_active_sounding --out-dir")
    ap.add_argument("--noise-s", type=float, default=8.0,
                    help="seconds of silent lead-in used for the noise PSD")
    args = ap.parse_args(argv)
    d = Path(args.session)
    man = _load_manifest(d / "manifest.json")
    cap = d / "airspyhf" / "capture.cf32"
    job = next(j for j in man.get("receivers", man.get("jobs", []))
               if j.get("label") == "airspyhf")
    t_cap0 = float(job["t_start_unix"])
    _fn, p_noise = _baseband_psd(_load(cap, 2.0, 2.0 + args.noise_s))
    rows = []
    for b in man["blocks"]:
        if "utc_key_on" not in b:
            continue
        t_on, t_off = _utc(b["utc_key_on"]) - t_cap0, _utc(b["utc_key_off"]) - t_cap0
        x = _load(cap, t_on + 1.0, t_off - 0.5)
        if x.size < FS:
            continue
        f, p = _baseband_psd(x)
        sig = p - p_noise
        margin = 10 * np.log10(p.max() / np.median(p_noise))
        row = {"rung": b["rung"], "drive": b["drive"], "rf_power": b.get("rf_power"),
               "meters": {k: b[k] for k in b if k.startswith(("po_", "alc_", "swr_", "power"))},
               "adc_peak": round(float(np.max(np.abs(x))), 3),
               "margin_db": round(float(margin), 1), **widths(f, sig)}
        row["valid"] = bool(margin >= MIN_MARGIN_DB and row["adc_peak"] < 0.9)
        row["US_pass"] = row["valid"] and row["bw26_hz"] <= LIMITS["US_bw26_hz"]
        row["JA_pass"] = row["valid"] and row["bw99_hz"] <= LIMITS["JA_bw99_hz"]
        rows.append(row)
    print("A1 — emission through the PA (RF-bench, AirSpy HF+ by leakage)")
    print(f"{'rung':>4} {'drive':>6} {'margin dB':>9} {'adc':>5} {'bw26 Hz':>8} {'bw99 Hz':>8}"
          f"  US≤2800  JA≤3000")
    for r in rows:
        flag = "" if r["valid"] else "  (NOT VALID: margin or clipping)"
        print(f"{r['rung']:>4} {r['drive']:>6.2f} {r['margin_db']:>9.1f} {r['adc_peak']:>5.2f} "
              f"{r['bw26_hz']:>8.0f} {r['bw99_hz']:>8.0f}  {str(r['US_pass']):>7}  "
              f"{str(r['JA_pass']):>7}{flag}")
    (d / "a1_emission.json").write_text(json.dumps(rows, indent=2))
    return 0


def _load_manifest(path):
    """The manifest with its rungs in v5 numbering (`active_sounding_plan.load_manifest`)."""
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parent))
    from active_sounding_plan import load_manifest
    return load_manifest(path)


if __name__ == "__main__":
    sys.exit(main())
