#!/usr/bin/env python3
"""W-slot Step 0, leg 1: does filling a robust rung's turn to a fixed slot move its floor? `passband-sim`.

`docs/reference/prd_turn_slots_2026-11-08.md` §3. Each robust rung is measured at today's block (the null, B)
and at the block that fills each fixed slot it fits (15 / 30 / 60 s: candidate A, and A′'s bounded band),
`k = (S − 0.3 s − preamble) × info_bps`, capped where the 10-bit Length field (1023 B) binds. Rungs 7/8/9
fly L96 in every arm (P11, owner gate 2026-11-08); the others their shipped preamble. The trial is
`run_preamble_station_rx.py`'s: a real DATA frame, the crawl FER surface's channel and seeding
(`ccir_moderate`, one realisation per frame, 8 Hz dial, 1.0 s / 0.5 s noise), the station's receiver
(`RungLink.receive_burst`: timing retry and decision-directed retry), own acquisition, every arm of a rung
on the same channel seed (paired).

Falsifier, written in the PRD before the run: a slot arm fires for its rung if its FER <= 0.10 crossing is
more than 1.5 dB shallower than today's arm, or if it carries fewer bytes per keyed second than today's.

    python scripts/run_turn_slots_step0.py results/turn_slots_step0/rung8.json --rungs 8 --seeds 256 --jobs 8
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

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

RUNGS = (4, 5, 6, 7, 8, 9, 14)
SLOTS_S = (15.0, 30.0, 60.0)
#: P11 (owner gate 2026-11-08): rungs 7/8/9 move to L96; every arm here carries it so the slot is the only
#: variable. ``None`` = the rung's shipped preamble.
PREAMBLE = {7: 96, 8: 96, 9: 96}
#: Keying silence and tail around the payload (`RungLink.frame_airtime_s` minus preamble and payload).
FRAME_OVERHEAD_S = 0.3
#: The full layout's header and CRC (frame v7: 88 + 16 bits; v5's 72 + 16 sized Step 0's blocks). Read off the frame
#: module so a header change cannot leave this instrument behind (the review's minor m11).
from arq.frame import HEADER_BITS as _HEADER_BITS  # noqa: E402
HEADER_AND_CRC_BITS = _HEADER_BITS + 16
MAX_LENGTH_OCTETS = 1023
#: dB from the rung's declared floor: today's arm crosses 1-2.5 dB below it on this receiver
#: (`preamble_station_rx_2026-11-08.md`), and a larger block is expected to cross shallower.
OFFSETS_DB = tuple(np.round(np.arange(2.0, -3.51, -0.5), 2))
_LINKS: dict = {}


def info_bps(rung: int) -> float:
    from arq.rate_control import DEFAULT_LADDER
    return float(DEFAULT_LADDER[rung].info_bps)


def floor_db(rung: int) -> float:
    from arq.rate_control import DEFAULT_LADDER
    return float(DEFAULT_LADDER[rung].snr_floor_db)


def link(rung: int, k: int | None):
    """``k=None`` is today's block."""
    from arq.phy import RungLink
    key = (rung, k)
    if key not in _LINKS:
        kw = {} if k is None else {"message_len": int(k)}
        if PREAMBLE.get(rung):
            kw["preamble_len"] = PREAMBLE[rung]
        _LINKS[key] = RungLink(rung, **kw)
    return _LINKS[key]


def arms(rung: int) -> dict[str, int | None]:
    """Today's block, then each slot the rung fits (a frame must carry at least one payload octet)."""
    base = link(rung, None)
    pre_s = float(base.ota.preamble_samples) / float(base.fs)
    out: dict[str, int | None] = {"today": None}
    cap = HEADER_AND_CRC_BITS + 8 * MAX_LENGTH_OCTETS
    for slot in SLOTS_S:
        k = min(int((slot - FRAME_OVERHEAD_S - pre_s) * info_bps(rung)), cap)
        if k < HEADER_AND_CRC_BITS + 8:
            continue
        if k < cap and not 0.0 <= slot - link(rung, k).frame_airtime_s <= SLOT_FILL_TOLERANCE_S:
            k = _fill(rung, slot, cap)
        if k:
            out[f"S{slot:g}"] = k
    return out


#: The rate formula above misses where the code's tail and symbol packing do not scale with k (the 96-bit
#: rungs, measured 2026-11-08: rung 4's 60 s arm keyed 56.0 s, rung 14's 15 s arm 15.21 s). An arm keyed
#: within this much under its slot keeps the formula's k; any other is searched.
SLOT_FILL_TOLERANCE_S = 0.5


def _fill(rung: int, slot: float, cap: int) -> int:
    """The largest k whose frame keys no longer than ``slot`` (airtime is monotone in k); 0 if none fits."""
    lo, hi = HEADER_AND_CRC_BITS + 8, cap
    if link(rung, lo).frame_airtime_s > slot:
        return 0
    if link(rung, hi).frame_airtime_s <= slot:
        return hi
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if link(rung, mid).frame_airtime_s <= slot else (lo, mid)
    return lo


def trial(job: tuple) -> dict:
    rung, snr, seed_i = job
    import run_crawl_fer_surface as C
    from run_dd_retry_surface import _frame_bits
    seed = C._seed("moderate", float(snr), int(seed_i))
    out = {"rung": rung, "snr": float(snr), "seed": int(seed_i)}
    for name, k in arms(rung).items():
        lk = link(rung, k)
        fs = float(lk.fs)
        bits = _frame_bits(lk.k, np.random.default_rng(seed))
        burst = np.asarray(lk.transmit_burst([bits]), dtype=float)
        x = np.concatenate([np.zeros(int(C.LEAD_NOISE_S * fs)), burst, np.zeros(int(C.TAIL_NOISE_S * fs))])
        y = C._channel("moderate", fs, float(snr), seed)(x)
        rx, _ = lk.receive_burst(y, 1)
        out[name] = int(bool(rx and rx[0].bits is not None
                             and np.array_equal(np.asarray(rx[0].bits)[:bits.size], bits)))
    return out


def report(rows: list[dict]) -> dict:
    from run_genie_phase_robust import crossing
    summary = {}
    for rung in sorted({r["rung"] for r in rows}):
        rr = [r for r in rows if r["rung"] == rung]
        snrs = sorted({r["snr"] for r in rr})
        print(f"\nrung {rung}  declared floor {floor_db(rung):+.1f} dB@4k  (moderate, station receiver, "
              f"{len(rr) // len(snrs)} paired seeds)")
        res = {}
        for name, k in arms(rung).items():
            lk = link(rung, k)
            fer = [1.0 - float(np.mean([r[name] for r in rr if r["snr"] == s])) for s in snrs]
            octets = (lk.k - HEADER_AND_CRC_BITS) // 8
            res[name] = {"k": lk.k, "airtime_s": lk.frame_airtime_s, "octets": octets,
                         "octets_per_keyed_s": octets / lk.frame_airtime_s,
                         "fer": dict(zip(map(str, snrs), fer)), "crossing_db": crossing(snrs, fer)}
        ref = res["today"]
        print(f"{'arm':>7}{'k':>7}{'key-down':>10}{'octets':>8}{'B/keyed-s':>11}{'crossing':>10}{'shift':>8}  verdict")
        for name, a in res.items():
            shift = a["crossing_db"] - ref["crossing_db"]
            verdict = ""
            if name != "today":
                fires = (not np.isfinite(shift)) or shift > 1.5 or a["octets_per_keyed_s"] < ref["octets_per_keyed_s"]
                verdict = "FIRES" if fires else "passes"
                a["shift_db"], a["verdict"] = shift, verdict
            print(f"{name:>7}{a['k']:>7}{a['airtime_s']:>9.2f}s{a['octets']:>8}{a['octets_per_keyed_s']:>11.2f}"
                  f"{a['crossing_db']:>+10.2f}{shift:>+8.2f}  {verdict}")
        print("FER by SNR: " + "  ".join(
            f"{s:+.1f}: " + "/".join(f"{res[n]['fer'][str(s)]:.3f}" for n in res) for s in snrs))
        summary[rung] = res
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--rungs", default=",".join(map(str, RUNGS)))
    ap.add_argument("--seeds", type=int, default=256)
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args()
    rungs = [int(v) for v in a.rungs.split(",")]
    jobs = [(rg, round(floor_db(rg) + off, 2), sd) for rg in rungs for off in OFFSETS_DB for sd in range(a.seeds)]
    for rg in rungs:
        print(f"rung {rg}: arms " + ", ".join(f"{n} k={k if k else link(rg, None).k}" for n, k in arms(rg).items()),
              flush=True)
    print(f"{len(jobs)} paired trials on {a.jobs} workers", flush=True)
    with Pool(a.jobs, maxtasksperchild=50) as pool:
        rows = pool.map(trial, jobs, chunksize=4)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"rows": rows, "summary": report(rows)}, indent=1, default=float))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
