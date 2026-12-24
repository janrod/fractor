#!/usr/bin/env python3
"""P-emit: a rung's emission width THROUGH THE PA, keyed at the station's own drive, on the AirSpy.

BACKLOG P-emit (G2, `RF-bench`). The A1 method (`scripts/analyze_a1_emission.py`, 2026-09-27) on the
two-machine bench: the transmitter keys one burst through `bench_rigs.keyed_play` (power cap, the
read-back dial through the band plan and the antenna interlock, verified release), the AirSpy HF+
records cf32 IQ at 768 kS/s TUNED TO THE DIAL, and the width is measured with A1's own helpers
(noise PSD from the silent lead-in subtracted, RBW 10 Hz, the −26 dB and 99% conventions).

    make    RUNG N OUT      N frames of ladder rung RUNG (or r27, the in-process 64-QAM candidate) at
                            the station's NATURAL drive (`arq.phy.cap_natural_drive`), as 48 kHz audio
    key     RIG FILE [--read-alc]  key a LOCAL rig with FILE as made; optionally read ALC mid-burst
    measure IQ              keyed interior vs the lead-in: margin, ADC peak, bw26, bw99

US: −26 dB width ≤ 2800 Hz (47 CFR §97.307). JA: 99% power ≤ 3000 Hz. A block whose margin is under
A1's 40 dB is not read.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
sys.path[:0] = [str(REPO), str(REPO / "scripts"), str(Path(__file__).resolve().parent)]

FS = 48000


def make(rung: str, n: int, out: str) -> None:
    from scipy.signal import resample_poly
    from arq.phy import RungLink, cap_natural_drive
    if rung == "r27":
        from qam_tx_airspy import link_for
        link = link_for("r27")
    else:
        link = RungLink(int(rung), frac_spaced=True)
    rng = np.random.default_rng(20261018 + sum(map(ord, rung)))
    n = 1 if link.is_robust else int(n)
    audio = np.asarray(link.transmit_burst([rng.integers(0, 2, link.k) for _ in range(n)]), np.float64)
    audio = np.asarray(cap_natural_drive(audio), np.float64)
    fs = int(round(float(link.fs)))
    if fs != FS:
        audio = resample_poly(audio, FS, fs)
    np.save(out + ".npy", audio.astype(np.float32))
    print(f"rung {rung}: {n} frame(s), {audio.size / FS:.2f} s, peak {np.max(np.abs(audio)):.3f} -> {out}.npy")


def key(rig_name: str, path: str, read_alc: bool = False) -> None:
    """One keyed burst through `bench_rigs.keyed_play`; ``read_alc`` reads the rig's ALC meter
    0.5 s into the playback (P-drive Step 0, `prd_drive_calibration_2026-10-18.md`)."""
    from bench_rigs import Rig, keyed_play
    sig = np.load(path).astype(np.float32)
    print(f"{rig_name}: keying {sig.size / FS:.2f} s at peak {np.max(np.abs(sig)):.3f}", flush=True)
    if read_alc:
        f, alc = keyed_play(Rig(rig_name), sig, read_during=("l", "ALC"))
        print(f"{rig_name}: ALC {alc}", flush=True)
    else:
        f = keyed_play(Rig(rig_name), sig)
    print(f"{rig_name}: unkeyed, verified ({f / 1e6:.4f} MHz)", flush=True)


def measure(iq_path: str) -> dict:
    import analyze_a1_emission as a1
    x = np.fromfile(iq_path, dtype=np.complex64)
    blk = int(0.1 * a1.FS)
    env = np.array([np.mean(np.abs(x[i:i + blk]) ** 2) for i in range(0, x.size - blk, blk)])
    floor = np.median(env[:10])
    on = np.flatnonzero(env > 10 * floor)
    if on.size < 10:                         # under 1 s keyed: nothing to measure
        print(f"{Path(iq_path).name}: no key-down found (peak/floor {env.max() / floor:.1f})")
        return {}
    t_on, t_off = on[0] * blk / a1.FS, (on[-1] + 1) * blk / a1.FS
    lead = x[int(0.2 * a1.FS): int(max(0.6, t_on - 0.5) * a1.FS)]
    dur = t_off - t_on                       # A1's interior (+1.0 / -0.5 s), scaled for a short burst
    body = x[int((t_on + min(1.0, 0.25 * dur)) * a1.FS): int((t_off - min(0.5, 0.1 * dur)) * a1.FS)]
    _f, p_noise = a1._baseband_psd(lead)
    f, p = a1._baseband_psd(body)
    row = {"capture": Path(iq_path).name, "key_s": round(t_off - t_on, 2),
           "adc_peak": round(float(np.max(np.abs(body))), 3),
           "margin_db": round(float(10 * np.log10(p.max() / np.median(p_noise))), 1),
           **a1.widths(f, p - p_noise)}
    row["valid"] = bool(row["margin_db"] >= a1.MIN_MARGIN_DB and row["adc_peak"] < 0.9)
    row["US_pass"] = bool(row["bw26_hz"] <= a1.LIMITS["US_bw26_hz"])
    row["JA_pass"] = bool(row["bw99_hz"] <= a1.LIMITS["JA_bw99_hz"])
    print(row)
    return row


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "make":
        make(sys.argv[2], int(sys.argv[3]), sys.argv[4])
    elif cmd == "key":
        key(sys.argv[2], sys.argv[3], read_alc="--read-alc" in sys.argv[4:])
    elif cmd == "measure":
        measure(sys.argv[2])
    else:
        sys.exit(__doc__)
