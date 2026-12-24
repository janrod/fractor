#!/usr/bin/env python3
"""F2 of the turn layer: the new 448 / 560-bit blocks hold their floors on every channel
(`prd_turn_layer_2026-11-09.md` §3.3, §6 F2, Step 0b). `passband-sim`.

Rungs 4 and 5 key one slot-filling block (448 / 560 bits) instead of today's 96-bit frame. Step 0 measured both on
`moderate` (`turn_slots_step0_2026-11-08.md`); this measures `good`, `poor`, `flutter` and `static`, paired with
today's 96-bit arm on the same channel seed, at the v7 header (104 bits). The trial is Step 0's: a real DATA frame
(compact on the 96-bit block), the crawl FER surface's channel and seeding, the station's receiver (timing retry,
decision-directed retry), own acquisition.

    python scripts/run_turn_blocks_f2.py out.json --channel good [--rungs 4,5] [--seeds 256] [--jobs 10]

The falsifier, written before the run (§6 F2): it fires on a channel if a block's FER <= 0.10 crossing is more than
1.5 dB shallower than the 96-bit arm's there, or if its bytes per turn-second at the new crossing is below today's.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE.parent), str(_HERE)]

import run_turn_slots_step0 as s0  # noqa: E402

BLOCK = {4: 448, 5: 560, 14: 1458}   # 14: BACKLOG 2u D5's slot-filling block (R7, `prd_deep_rungs_2026-11-29.md`)
CHANNELS = ("good", "poor", "flutter", "static", "moderate")


def crossing(snrs, fer) -> float:
    """The FER <= 0.10 crossing, or +inf when the arm never reaches it inside the grid (it crosses above the top) and
    -inf when it is below it everywhere (it crosses below the bottom)."""
    from run_genie_phase_robust import crossing as _crossing
    if all(f > 0.10 for f in fer):
        return float("inf")
    if all(f <= 0.10 for f in fer):
        return float("-inf")
    return float(_crossing(snrs, fer))


def verdict(snrs, today: float, block: float) -> tuple[str, float]:
    """``(holds | fires | extend, the shift or its bound)``: the block may sit at most 1.5 dB shallower than today's
    arm. A crossing beyond the grid is a bound, not a value; both beyond the same edge needs a wider grid."""
    lo, hi = min(snrs), max(snrs)
    if np.isfinite(today) and np.isfinite(block):
        d = block - today
        return ("fires" if d > 1.5 else "holds"), d
    if today == block:
        return "extend", float("nan")
    if not np.isfinite(block):
        if block == float("-inf"):                         # the block holds below the grid: it is deeper
            return "holds", lo - (today if np.isfinite(today) else hi)
        d = hi - today if np.isfinite(today) else float("inf")   # the block crosses above the top
        return ("fires" if d > 1.5 else "extend"), d
    if today == float("inf"):                              # today's crosses above the grid, the block inside it
        return "holds", block - hi
    d = block - lo                                         # today's holds below the grid, the block inside it
    return ("fires" if d > 1.5 else "holds"), d


def trial(job: tuple) -> dict:
    channel, rung, snr, seed_i = job
    import run_crawl_fer_surface as C
    from run_dd_retry_surface import _frame_bits
    seed = C._seed(channel, float(snr), int(seed_i))
    out = {"channel": channel, "rung": rung, "snr": float(snr), "seed": int(seed_i)}
    for name, k in (("today", None), ("block", BLOCK[rung])):
        lk = s0.link(rung, k)
        fs = float(lk.fs)
        bits = _frame_bits(lk.k, np.random.default_rng(seed))
        burst = np.asarray(lk.transmit_burst([bits]), dtype=float)
        x = np.concatenate([np.zeros(int(C.LEAD_NOISE_S * fs)), burst, np.zeros(int(C.TAIL_NOISE_S * fs))])
        y = C._channel(channel, fs, float(snr), seed)(x)
        rx, _ = lk.receive_burst(y, 1)
        out[name] = int(bool(rx and rx[0].bits is not None
                             and np.array_equal(np.asarray(rx[0].bits)[:bits.size], bits)))
    return out


def report(rows: list[dict]) -> dict:
    import derive_turn_geometry as g
    summary, fired, extend = {}, [], []
    for channel in sorted({r["channel"] for r in rows}):
        for rung in sorted({r["rung"] for r in rows if r["channel"] == channel}):
            rr = [r for r in rows if r["channel"] == channel and r["rung"] == rung]
            snrs = sorted({r["snr"] for r in rr})
            fer = {n: [1.0 - float(np.mean([r[n] for r in rr if r["snr"] == s])) for s in snrs]
                   for n in ("today", "block")}
            cross = {n: crossing(snrs, fer[n]) for n in fer}
            state, shift = verdict(snrs, cross["today"], cross["block"])
            bps_today = g.today_cell(rung)["bytes_per_turn_s"]
            bps_block = g.cell(rung, 1, BLOCK[rung])["bytes_per_turn_s"]
            fires = state == "fires" or bps_block < bps_today
            if fires:
                fired.append((channel, rung))
            elif state == "extend":
                extend.append((channel, rung))
            summary[f"{channel}/{rung}"] = {"snrs": snrs, "fer": fer, "crossing_db": cross, "shift_db": shift,
                                            "bytes_per_turn_s": {"today": bps_today, "block": bps_block},
                                            "fires": fires, "seeds": len(rr) // len(snrs)}
            print(f"{channel:>8} rung {rung} ({BLOCK[rung]} bits): crossing today {cross['today']:+.2f}, block "
                  f"{cross['block']:+.2f} dB@4k, shift {shift:+.2f} dB; B/turn-s {bps_today:.3f} -> {bps_block:.3f}"
                  f"  {'FIRES' if fires else state}  ({len(rr) // len(snrs)} paired seeds)")
            print("    FER by SNR: " + "  ".join(f"{s:+.1f}: {a:.3f}/{b:.3f}" for s, a, b in zip(snrs, fer["today"],
                                                                                           fer["block"])))
    print("F2 FIRES" if fired else ("F2 needs a wider grid" if extend else "F2 holds"), fired or extend or "")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out")
    ap.add_argument("--channel", choices=CHANNELS, action="append", default=None)
    ap.add_argument("--rungs", default="4,5")
    ap.add_argument("--seeds", type=int, default=256)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--report", action="store_true", help="re-print the report from an existing out file")
    ap.add_argument("--offsets", default=None, help="dB from the floor, comma-separated (default Step 0's +2 ... -3.5)")
    a = ap.parse_args()
    out = Path(a.out)
    if a.report:
        rows = json.loads(out.read_text())["rows"]
        report(rows)
        return
    s0.PREAMBLE.clear()
    channels = a.channel or list(CHANNELS)
    rungs = [int(v) for v in a.rungs.split(",")]
    offsets = [float(v) for v in a.offsets.split(",")] if a.offsets else list(s0.OFFSETS_DB)
    jobs = [(ch, rg, round(s0.floor_db(rg) + off, 2), sd) for ch in channels for rg in rungs
            for off in offsets for sd in range(a.seeds)]
    print(f"{len(jobs)} paired trials on {a.jobs} workers: channels {channels}, rungs {rungs}", flush=True)
    with Pool(a.jobs, maxtasksperchild=50) as pool:
        rows = pool.map(trial, jobs, chunksize=4)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"rows": rows, "summary": report(rows)}, indent=1, default=float))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
