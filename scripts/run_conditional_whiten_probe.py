"""Conditional-whitening probe (docs/reference/prd_conditional_whitening_2026-10-03.md).

Two instruments on the station-chain audio of `run_surface_through_chain.chain_audio`
(`passband-sim`):

  --detector   how often a carrier-line detector fires (falsifiers F1-F3 of design v1).
               Two rules on 1 s Hann periodograms over 300-2700 Hz, peak/median >= LINE_DB:
               "single" (any one 1 s window, what `StreamingReceiver._narrowband_line` does)
               and "persistent" (the same bin +-2 Hz in two consecutive windows).
  --gap DIR    the reply-gap rule on RECORDED windows (`RF-bench`): peak/median of the first
               GAP_S of every *.npy in each run directory of the CAMPAIGN_DIRs (48 kHz), labelled by the run's qrm.log
               (cw / noise / pulse / clean). Prints one line per window.
  --fallback   design v2's falsifiers V1/V2: the CRC-gated whitening fallback (decode as shipped;
               if that fails AND the first GAP_S of the window holds a line >= LINE_DB, decode
               again whitened) against C, W and their union, with and without a carrier; and
               how often the gap gate arms on the chain's own audio with NO carrier, rungs 0-9.
  --sir        shipped receiver (C) vs always-whiten (W) under an injected CW at 1500 Hz, by
               SIR re the keyed burst's mean power; the union of the two is what a CRC-gated
               whitening fallback delivers.

Results are JSON lines in --out. Measured 2026-10-03: results/conditional_whiten_2026-10-03/.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse
import json
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent))
sys.path.insert(0, str(_HERE))

LINE_DB = 20.0
CW_HZ = 1500.0
GAP_S = 0.3   # a peer cannot key sooner: measured turnaround >= 0.30 s (IC-7300)


def segments(x: np.ndarray, fs: float) -> list[tuple[float, float]]:
    """(peak/median dB, peak frequency) for each whole 1 s window, 300-2700 Hz."""
    n = int(fs)
    w = np.hanning(n)
    f = np.fft.rfftfreq(n, 1.0 / fs)
    sel = (f >= 300.0) & (f <= 2700.0)
    out = []
    for i in range(x.size // n):
        band = (np.abs(np.fft.rfft(x[i * n:(i + 1) * n] * w)) ** 2)[sel]
        med = float(np.median(band))
        k = int(np.argmax(band))
        out.append((10 * np.log10(band[k] / med) if med > 0 else 0.0, float(f[sel][k])))
    return out


def rules(segs: list[tuple[float, float]]) -> tuple[bool, bool, float]:
    single = any(db >= LINE_DB for db, _ in segs)
    persistent = any(a[0] >= LINE_DB and b[0] >= LINE_DB and abs(a[1] - b[1]) <= 2.0
                     for a, b in zip(segs, segs[1:]))
    return single, persistent, max((db for db, _ in segs), default=0.0)


def add_cw(x: np.ndarray, link, bits, sir_db: float, fs: float, seed: int) -> np.ndarray:
    tx = link.transmit_burst([bits])
    p = float(np.mean(tx[np.abs(tx) > 0] ** 2))
    a = np.sqrt(2 * p * 10 ** (-sir_db / 10))
    ph = np.random.default_rng(seed).uniform(0, 2 * np.pi)
    return x + a * np.cos(2 * np.pi * CW_HZ * np.arange(x.size) / fs + ph)


def detector_task(t: dict) -> dict:
    import run_surface_through_chain as rs
    from arq.phy import RungLink
    link = RungLink(t["rung"])
    fs = float(link.fs)
    res = []
    for b in range(t["blocks"]):
        bits, noisy, _off = rs.chain_audio(link, t["channel"], t["snr"], b)
        x = noisy.astype(float)
        if t["sir"] is not None:
            x = add_cw(x, link, bits, t["sir"], fs, 1000 + b)
        res.append(rules(segments(x, fs)))
    return {**t, "single": sum(r[0] for r in res), "persistent": sum(r[1] for r in res),
            "peak_max": float(max(r[2] for r in res)),
            "peak_med": float(np.median([r[2] for r in res])), "n": len(res)}


def sir_task(t: dict) -> dict:
    import run_surface_through_chain as rs
    from arq.phy import RungLink
    c = RungLink(t["rung"])
    w = RungLink(t["rung"], **rs.CHAIN_LINK_KW["W"])
    fs = float(c.fs)
    out = []
    for b in range(t["blocks"]):
        bits, noisy, _off = rs.chain_audio(c, t["channel"], t["snr"], b)
        x = noisy.astype(float)
        if t["sir"] is not None:
            x = add_cw(x, c, bits, t["sir"], fs, 7000 + b)
        x = x.astype(np.float32)
        out.append((rs._decode_ok(c, x, bits), rs._decode_ok(w, x, bits)))
    return {**t, "C_ok": sum(o[0] for o in out), "W_ok": sum(o[1] for o in out),
            "C_only": sum(o[0] and not o[1] for o in out),
            "W_only": sum(o[1] and not o[0] for o in out), "n": len(out)}


def gap_line(x: np.ndarray, fs: float) -> bool:
    s = x[:int(GAP_S * fs)]
    band = np.abs(np.fft.rfft(s * np.hanning(s.size))) ** 2
    fr = np.fft.rfftfreq(s.size, 1 / fs)
    b = band[(fr >= 300) & (fr <= 2700)]
    med = float(np.median(b))
    return bool(med > 0 and 10 * np.log10(float(b.max()) / med) >= LINE_DB)


def fallback_task(t: dict) -> dict:
    import run_surface_through_chain as rs
    from arq.phy import RungLink
    c = RungLink(t["rung"])
    coherent = not getattr(c, "is_robust", False) and not getattr(c, "is_robust", False)
    w = RungLink(t["rung"], **rs.CHAIN_LINK_KW["W"]) if coherent else None
    fs = float(c.fs)
    n = dict(C=0, W=0, U=0, X=0, armed=0, x_runs_w=0, n=0)
    for b in range(t["blocks"]):
        bits, noisy, _off = rs.chain_audio(c, t["channel"], t["snr"], b)
        x = noisy.astype(float)
        if t["sir"] is not None:
            x = add_cw(x, c, bits, t["sir"], fs, 7000 + b)
        armed = bool(gap_line(x, fs))
        n["armed"] += armed
        n["n"] += 1
        if not coherent:
            continue
        x32 = x.astype(np.float32)
        ok_c = rs._decode_ok(c, x32, bits)
        ok_w = rs._decode_ok(w, x32, bits)
        n["C"] += ok_c; n["W"] += ok_w; n["U"] += ok_c or ok_w
        ok_x = ok_c or (armed and ok_w)
        n["X"] += ok_x
        n["x_runs_w"] += (not ok_c) and armed
    return {**t, **n}


def fallback_tasks(blocks: int) -> list[dict]:
    t = []
    for r in (0, 4, 8):                                   # V1: with a carrier, and the no-carrier control
        for ch in ("good", "moderate"):
            for snr in ((18.0, 26.0) if r != 8 else (6.0, 18.0)):
                for sir in (None, 18.0, 12.0, 6.0, 0.0, -6.0):
                    t.append(dict(V="V1", rung=r, channel=ch, snr=snr, sir=sir, blocks=blocks))
    for r in (0, 1, 2, 3, 4, 5, 6, 7, 8, 16, 17, 18, 19, 20, 21):   # V2: own audio, no carrier
        for ch in ("awgn", "moderate"):
            for snr in (-10.0, 6.0, 26.0):
                t.append(dict(V="V2", rung=r, channel=ch, snr=snr, sir=None,
                              blocks=max(4, blocks // 6)))
    return t


def detector_tasks(blocks: int) -> list[dict]:
    t = []
    for r in (0, 4, 8):
        for ch in ("awgn", "good", "moderate"):
            for snr in (10.0, 18.0, 26.0):
                t.append(dict(F="F1", rung=r, channel=ch, snr=snr, sir=None, blocks=blocks))
    for r in (0, 8):
        for ch in ("good", "moderate"):
            for sir in (-6.0, 0.0, 6.0, 12.0):
                t.append(dict(F="F2", rung=r, channel=ch, snr=18.0, sir=sir, blocks=blocks // 2))
    for r in (16, 17, 18, 19, 20, 21):
        for ch in ("awgn", "moderate"):
            t.append(dict(F="F3", rung=r, channel=ch, snr=20.0, sir=None,
                          blocks=max(4, blocks // 4)))
    return t


def sir_tasks(blocks: int) -> list[dict]:
    t = []
    for r in (0, 4, 8):
        for ch in ("good", "moderate"):
            for snr in ((18.0, 26.0) if r != 8 else (6.0, 18.0)):
                for sir in (None, 18.0, 12.0, 6.0, 0.0, -6.0):
                    t.append(dict(rung=r, channel=ch, snr=snr, sir=sir, blocks=blocks))
    return t


def gap_report(roots: list[Path], fs: float = 48000.0) -> None:
    for d in sorted(p for root in roots for p in root.glob("*/") if p.is_dir()):
        q = (d / "qrm.log").read_text() if (d / "qrm.log").exists() else ""
        kind = next((k for k in ("cw", "noise", "pulse") if f"ON  {k}" in q), "clean")
        for f in sorted(d.glob("*.npy")):
            x = np.load(f).astype(float).ravel()
            s = x[:int(GAP_S * fs)]
            if x.size < fs or not np.any(s):
                continue
            band = np.abs(np.fft.rfft(s * np.hanning(s.size))) ** 2
            fr = np.fft.rfftfreq(s.size, 1 / fs)
            b = band[(fr >= 300) & (fr <= 2700)]
            k = int(np.argmax(b))
            print(f"{kind:6s} {d.name[:34]:34s} {f.name[:28]:28s} {x.size / fs:6.1f}s "
                  f"gap{GAP_S} {10 * np.log10(b[k] / np.median(b)):5.1f} dB @ "
                  f"{fr[(fr >= 300) & (fr <= 2700)][k]:.0f} Hz")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--detector", action="store_true")
    mode.add_argument("--sir", action="store_true")
    mode.add_argument("--fallback", action="store_true")
    mode.add_argument("--gap", type=Path, nargs="+", metavar="CAMPAIGN_DIR")
    ap.add_argument("--blocks", type=int, default=None, help="default 24 (detector) / 48 (sir)")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.gap is not None:
        gap_report(a.gap)
        return 0
    if a.out is None:
        ap.error("--out is required with --detector/--sir")
    if a.detector:
        fn, tasks = detector_task, detector_tasks(a.blocks or 24)
    elif a.fallback:
        fn, tasks = fallback_task, fallback_tasks(a.blocks or 48)
    else:
        fn, tasks = sir_task, sir_tasks(a.blocks or 48)
    with Pool(a.jobs, maxtasksperchild=1) as pool, open(a.out, "a") as fh:
        for r in pool.imap_unordered(fn, tasks):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(json.dumps(r), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
