"""C3: does the SNR the receiver REPORTS depend on which rung carried the frame?

The instrument behind master-plan row C3's per-rung calibration check
(`docs/bench_results/estimator_bias_2026-09-23.md`). Mercury's OLLA was pinned to its floor
mode because its Es/N0 estimator was mode-dependent (fast modes under-reported by 3-10 dB), so
every climb read low and false-downgraded straight back. Fractor's ladder spans coherent
BPSK->16-QAM and split-baud M-ary FSK, two estimator paths, so the same failure is possible.

What is measured, per (channel, rung, true SNR@4k, frame): one frame is transmitted by the
shipped `RungLink`, preceded by ``LEAD_NOISE_S`` and followed by ``TAIL_NOISE_S`` of noise-only
air, passed through the channel, and received by `RungLink.receive_burst` (own acquisition,
never a genie). The value recorded is the one the link layer puts on the wire:
`arq.link.AdaptiveLink._window_snr` over the reception -- the in-burst off-tone N0 estimate
for a split-baud frame whose bits are right, else the gap-method estimate. Both component
estimates are kept as well, plus the frame's REALISED SNR (its faded signal power over the
same noise), so the report can be split into

    reported - true     = what the controller sees against the label the floors are declared in
    reported - realised = the estimator's own error, the fade removed

"frame whose bits are right" is bit-exact comparison against the sent message. The link layer
uses the CRC; on the simulator the two agree except on a CRC collision.

Noise convention: `channel_sim.awgn.snr4k_noise_var(tx_power(x), snr, fs, band="real")` --
TRANSMIT-power referenced on the keyed samples, exactly what `channel_sim.profiles.make_profile`
and `radio.tnc.make_hf_channel` do. The fade is built noiseless (`make_profile(...,
snr4k_db=None)`) so the realised signal power can be read before the noise is added; the
resulting audio is the same process the profile would produce. Both channels carry an
``CFO_HZ`` SSB dial offset. Seeds are (channel, SNR, frame) only -- common random numbers
across rungs at an operating point. Evidence class: sim.

Usage:
    run_estimator_bias.py --out DIR [--frames N] [--procs P] [--channels ...] [--rungs ...]
    run_estimator_bias.py --out DIR --validate      # known-good input first
    run_estimator_bias.py --out DIR --report        # table from the checkpoints
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse
import json
import sys
from multiprocessing import get_context
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CFO_HZ = 8.0
LEAD_NOISE_S = 1.0
TAIL_NOISE_S = 0.5
CHANNELS = ("awgn", "moderate")
CHANNEL_KEY = {c: i for i, c in enumerate(CHANNELS)}
COHERENT = (0, 2, 3, 4, 5, 6, 7, 8)   # rung 1 deleted 2026-12-10 (prd_retire_rung1)
SPLIT_BAUD = (4, 5, 6, 7, 8, 9)
# One absolute grid, shared so rungs can be compared at the same true SNR; each rung runs the
# points from 3 dB below its declared floor to +30 dB (`grid_for`).
GRID_DB = (-23.0, -20.0, -17.0, -14.0, -11.0, -8.0, -5.0, -2.0, 0.0, 3.0, 6.0, 10.0, 14.0,
           18.0, 22.0, 26.0, 30.0)
BELOW_FLOOR_DB = 3.0


def grid_for(rung: int, top_db: float = 30.0, grid=GRID_DB) -> list[float]:
    from arq.rate_control import DEFAULT_LADDER
    floor = DEFAULT_LADDER[rung].snr_floor_db
    return [g for g in grid if floor - BELOW_FLOOR_DB <= g <= top_db]


def seed_for(channel: str, snr: float, frame: int) -> int:
    return 9_000_000 + 1_000_003 * CHANNEL_KEY[channel] + 10_007 * int(round(snr * 10 + 400)) \
        + frame


def channel_audio(channel: str, x: np.ndarray, fs: float, snr: float, seed: int
                  ) -> tuple[np.ndarray, float]:
    """``x`` through ``channel`` at ``snr`` dB@4k -> (received audio, realised SNR@4k dB).

    Realised SNR = the label plus the fade's power gain over the keyed span (first to last keyed
    sample): the SNR the frame actually arrived at, which is what an unbiased in-frame estimator
    should read. The gain is taken over the SPAN, not the keyed-sample mask the label uses,
    because a coherent burst has near-zero samples inside it (6.7 % of rung 3's span) that a
    dial offset's Hilbert shift fills: over the mask it reads -0.28 dB on a lossless channel,
    over the span 0.00."""
    from channel_sim.awgn import snr4k_noise_var, tx_power
    from channel_sim.profiles import dial_offset_hz, make_profile
    from radio.tnc import ssb_cfo

    p_tx = tx_power(x)
    keyed = np.flatnonzero(np.abs(x) > 1e-9)
    span = slice(int(keyed[0]), int(keyed[-1]) + 1)
    if channel == "awgn":
        y0 = ssb_cfo(x, CFO_HZ, fs)
    elif channel == "moderate":
        base = make_profile("ccir_moderate", fs, snr4k_db=None, seed=seed, single_shot=True)
        y0 = dial_offset_hz(base, fs, offset_hz=CFO_HZ)(x)
    else:
        raise ValueError(f"unknown channel {channel!r}")
    y0 = np.asarray(y0, dtype=float)[: x.size]
    gain = float(np.sum(y0[span] ** 2) / np.sum(x[span] ** 2))
    rng = np.random.default_rng(seed + 17)
    sigma2 = snr4k_noise_var(p_tx, snr, fs, band="real")
    y = y0 + np.sqrt(sigma2) * rng.standard_normal(y0.size)
    return y, float(snr + 10.0 * np.log10(max(gain, 1e-30)))


_LINKS: dict = {}


def _link(rung: int):
    from arq.phy import RungLink
    L = _LINKS.get(rung)
    if L is None:
        L = _LINKS[rung] = RungLink(rung)
    return L


def measure_frame(rung: int, channel: str, snr: float, frame: int) -> dict:
    """One frame, shipped transmit + receive -> what the link layer would report for it."""
    from arq.link import AdaptiveLink

    L = _link(rung)
    seed = seed_for(channel, snr, frame)
    m = np.random.default_rng(seed).integers(0, 2, L.k)
    x = np.concatenate([np.zeros(int(LEAD_NOISE_S * L.fs)), L.transmit_burst([m]),
                        np.zeros(int(TAIL_NOISE_S * L.fs))])
    y, realised = channel_audio(channel, x, L.fs, snr, seed)
    rx, _info = L.receive_burst(y, 1)
    ok = bool(rx and rx[0].bits is not None and np.array_equal(np.asarray(rx[0].bits), m))
    # `_window_snr` gates the in-burst value on "the link layer made a Frame of it"; any
    # non-None stands in for that Frame here, and it is non-None exactly when the bits are right.
    reported = AdaptiveLink._window_snr(rx, [object() if ok else None]) if rx else float("nan")
    gap = float(rx[0].snr4k_db) if rx else float("nan")
    inburst = float(getattr(rx[0], "snr4k_inburst_db", float("nan"))) if rx else float("nan")
    return {"rung": rung, "channel": channel, "snr": float(snr), "frame": int(frame),
            "ok": ok, "reported": float(reported), "gap": gap, "inburst": inburst,
            "realised": realised}


def _job(task):
    return measure_frame(*task)


def _ckpt(out: Path, channel: str, rung: int) -> Path:
    return out / f"est_{channel}_r{rung}.json"


def run(out: Path, channels, rungs, frames: int, procs: int, top_db: float) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for channel in channels:
        for rung in rungs:
            path = _ckpt(out, channel, rung)
            have = json.loads(path.read_text()) if path.exists() else []
            done = {(r["snr"], r["frame"]) for r in have}
            tasks = [(rung, channel, s, f) for s in grid_for(rung, top_db) for f in range(frames)
                     if (s, f) not in done]
            if not tasks:
                continue
            print(f"{channel} r{rung}: {len(tasks)} frames", flush=True)
            if procs == 1:
                res = [_job(t) for t in tasks]
            else:
                with get_context("spawn").Pool(procs, maxtasksperchild=50) as pool:
                    res = pool.map(_job, tasks, chunksize=2)
            have += res
            path.write_text(json.dumps(have))
            summarise_print(have)


def summarise(rows: list[dict]) -> list[dict]:
    """Per (channel, rung, snr): decode rate and the median/IQR of reported-true and
    reported-realised, over frames whose report is finite."""
    keys = sorted({(r["channel"], r["rung"], r["snr"]) for r in rows})
    out = []
    for ch, rung, s in keys:
        sel = [r for r in rows if (r["channel"], r["rung"], r["snr"]) == (ch, rung, s)]
        ok = np.array([r["ok"] for r in sel])
        rep = np.array([r["reported"] for r in sel])
        rea = np.array([r["realised"] for r in sel])
        fin = np.isfinite(rep)
        good = fin & ok
        row = {"channel": ch, "rung": rung, "snr": s, "n": len(sel), "decode": float(ok.mean()),
               "finite": float(fin.mean())}
        for tag, mask in (("all", fin), ("ok", good)):
            if mask.any():
                d = rep[mask] - s
                e = rep[mask] - rea[mask]
                row[f"med_{tag}"] = float(np.median(d))
                row[f"iqr_{tag}"] = float(np.subtract(*np.percentile(d, [75, 25])))
                row[f"est_{tag}"] = float(np.median(e))
            else:
                row[f"med_{tag}"] = row[f"iqr_{tag}"] = row[f"est_{tag}"] = float("nan")
        out.append(row)
    return out


def summarise_print(rows: list[dict]) -> None:
    for r in summarise(rows):
        print(f"  {r['channel']:8s} r{r['rung']:<2d} {r['snr']:+5.1f}  dec {r['decode']:.2f}  "
              f"fin {r['finite']:.2f}  rep-true {r['med_all']:+6.2f} (IQR {r['iqr_all']:.2f})  "
              f"decoded {r['med_ok']:+6.2f}  rep-realised {r['est_all']:+6.2f}", flush=True)


def report(out: Path) -> None:
    rows = []
    for p in sorted(out.glob("est_*.json")):
        rows += json.loads(p.read_text())
    summ = summarise(rows)
    (out / "summary.json").write_text(json.dumps(summ, indent=1))
    for ch in CHANNELS:
        print(f"\n### {ch}\n")
        print("| rung | SNR@4k | n | decode | reported − true, median (IQR) | decoded frames only "
              "| reported − realised |")
        print("|---|---|---|---|---|---|---|")
        for r in (x for x in summ if x["channel"] == ch):
            print(f"| {r['rung']} | {r['snr']:+.0f} | {r['n']} | {r['decode']:.2f} | "
                  f"{r['med_all']:+.2f} ({r['iqr_all']:.2f}) | {r['med_ok']:+.2f} | "
                  f"{r['est_all']:+.2f} |")


def validate(out: Path, frames: int) -> None:
    """Known-good input: AWGN at +20 dB (coherent rung 3) and +6 dB (split-baud rung 4),
    both far above their floors. Every frame must decode and the report must read within
    1 dB of the label, or nothing downstream of this harness is to be believed."""
    fail = False
    for rung, snr in ((3, 20.0), (4, 6.0)):
        rows = [measure_frame(rung, "awgn", snr, f) for f in range(frames)]
        s = summarise(rows)[0]
        print(f"validate r{rung} awgn {snr:+.0f}: decode {s['decode']:.2f}, "
              f"reported-true {s['med_all']:+.2f} dB (IQR {s['iqr_all']:.2f})", flush=True)
        if s["decode"] < 1.0 or not abs(s["med_all"]) <= 1.0:
            fail = True
    if fail:
        raise SystemExit("VALIDATION FAILED: the harness does not reproduce a known-good input")
    print("validation passed")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--frames", type=int, default=24)
    ap.add_argument("--procs", type=int, default=1)
    ap.add_argument("--channels", nargs="+", default=list(CHANNELS))
    ap.add_argument("--rungs", nargs="+", type=int, default=list(COHERENT + SPLIT_BAUD))
    ap.add_argument("--top-db", type=float, default=30.0)
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    if a.validate:
        validate(a.out, min(a.frames, 8))
        return
    if a.report:
        report(a.out)
        return
    run(a.out, a.channels, a.rungs, a.frames, a.procs, a.top_db)


if __name__ == "__main__":
    main()
