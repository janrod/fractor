#!/usr/bin/env python3
"""Rung 14 and the robust DD retry: does it belong in `RungLink.ROBUST_DD_RUNGS`? `sim`.

The retry has been default-on since 2026-10-13 on the rungs it was measured to gain on (16, 19, 20, 21:
+0.94 to +3.56 dB on the crawl channels, zero paired frames lost; `dd_crawl_rows_2026-10-13.md`); 17 and
18 were left out for gaining 0.17 / 0.08 dB. Rung 14 landed the next day, and its Step 0 measured the
retry at −15.27 dB@4k against −14.43 on `moderate` (+0.84 dB, `rung26_deep_data_2026-10-14.md`), but
it was never added to the set. This re-measures it the way the set's members were measured:
`run_dd_retry_surface.py`'s channel, seeding and real DATA frames, the retry explicitly OFF in one arm
and explicitly ON (rung 14 added to the set) in the other, paired on the same audio.

Reading rule, written 2026-10-17 before the run: extending the set to rung 14 goes to the owner if its
`moderate` crossing moves at least 0.5 dB deeper (members gained 0.94 dB and up; the excluded rungs
0.17 and less) and the retry loses zero paired frames on every channel measured. Otherwise rung 14
stays out. The retry's CPU on failed frames is reported, not gated.

    JOBS=4 python scripts/run_dd_retry_r26.py results/dd_retry_r26/rows.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
CHANNELS = tuple(os.environ.get("CHANNELS", "moderate,good,poor").split(","))
SEEDS = int(os.environ.get("SEEDS", "128"))
#: `moderate`'s range around the committed crossing (−14.43): the retry reaches about a dB deeper.
RANGE = {"moderate": (-18.0, -11.5), "good": (-17.0, -9.5), "poor": (-18.0, -11.5)}
_LINKS: dict = {}


def trial(job):
    channel, snr, seed_i = job
    import run_crawl_fer_surface as C
    from run_dd_retry_surface import _frame_bits
    from arq.phy import RungLink
    if not _LINKS:
        off = RungLink(14)
        off.robust_dd_retry = False
        on = RungLink(14)
        on.robust_dd_retry = True
        on.ROBUST_DD_RUNGS = RungLink.ROBUST_DD_RUNGS | {26}      # this instance only
        _LINKS["arms"] = (off, on)
    off, on = _LINKS["arms"]
    seed = C._seed(channel, float(snr), int(seed_i))
    bits = _frame_bits(off.k, np.random.default_rng(seed))
    fs = float(off.fs)
    burst = np.asarray(off.transmit_burst([bits]), dtype=float)
    x = np.concatenate([np.zeros(int(C.LEAD_NOISE_S * fs)), burst, np.zeros(int(C.TAIL_NOISE_S * fs))])
    y = C._channel(channel, fs, float(snr), seed)(x)
    out = {"channel": channel, "snr": float(snr), "seed": int(seed_i)}
    for arm, L in (("off", off), ("on", on)):
        t0 = time.process_time()
        rx, _ = L.receive_burst(y, 1)
        out[f"cpu_{arm}"] = round(time.process_time() - t0, 3)
        out[arm] = int(bool(rx and rx[0].bits is not None
                            and np.array_equal(np.asarray(rx[0].bits)[:bits.size], bits)))
    return out


def report(rows) -> int:
    from arq.rate_control import fer_crossing_db
    ok = True
    for ch in CHANNELS:
        r = [x for x in rows if x["channel"] == ch]
        grid = sorted({x["snr"] for x in r})
        fer = {arm: [1 - np.mean([x[arm] for x in r if x["snr"] == g]) for g in grid] for arm in ("off", "on")}
        xc = {arm: fer_crossing_db(grid, fer[arm])[0] for arm in ("off", "on")}
        lost = sum(1 for x in r if x["off"] and not x["on"])
        won = sum(1 for x in r if x["on"] and not x["off"])
        fails = [x for x in r if not x["off"]]
        cpu = (np.median([x["cpu_on"] / max(x["cpu_off"], 1e-6) for x in fails]) if fails else float("nan"))
        gain = (xc["off"] - xc["on"]) if None not in xc.values() else float("nan")
        print(f"{ch:<9} crossing off {xc['off']} on {xc['on']} (gain {gain:+.2f} dB); paired won {won} / lost {lost}; "
              f"CPU on failed frames {cpu:.2f}x")
        ok &= lost == 0
        if ch == "moderate":
            ok &= gain >= 0.5
    print("rung 14 joins the retry set (owner): " + ("the rule holds" if ok else "NO, the rule fails"))
    return 0


def main() -> int:
    if sys.argv[1] == "--report":
        return report(json.loads(Path(sys.argv[2]).read_text()))
    from arq.fer_surface_crawl import SNR_GRID_DB
    jobs = [(ch, float(g), s) for ch in CHANNELS for g in SNR_GRID_DB
            if RANGE[ch][0] - 1e-9 <= g <= RANGE[ch][1] + 1e-9 for s in range(SEEDS)]
    with get_context("spawn").Pool(int(os.environ.get("JOBS", "4")), maxtasksperchild=200) as pool:
        rows = pool.map(trial, jobs, chunksize=4)
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows))
    return report(rows)


if __name__ == "__main__":
    raise SystemExit(main())
