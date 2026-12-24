#!/usr/bin/env python3
"""P11 (owner gate 2026-11-08): the robust preambles measured on the station's own receiver. `passband-sim`.

The two earlier sweeps (`per_rung_preamble_2026-09-28.md`, `preamble_rule_rerun_2026-10-11.md`) decode with
the bare split-baud ``ota.receive`` on random bits: no timing retry and no decision-directed retry, which the
station runs on rungs 4/7/8/9 since 2026-10-13 and which is CRC-arbitrated, so random bits can never win it.
This one copies `run_dd_retry_surface.py`: a real DATA frame, the crawl FER surface's channel and seeding
(`ccir_moderate`, one realisation per frame, 8 Hz dial, 1.0 s / 0.5 s noise), decoded by
``RungLink(rung, preamble_len=L).receive_burst``, own acquisition, every arm on the same seed (paired).

Decision rule, written before the run (BACKLOG 28, P11): a shorter preamble on rung 7, 8 or 9 passes if

* it acquires (timing within a quarter preamble symbol) on >= 0.98 of trials at the rung's declared floor
  (`preamble_rule_rerun_2026-10-11.md`; rung 7's L48 already fails it there, 0.953), and
* at the declared floor and 1 dB below it its paired frame losses against L192 are not significantly more
  (exact one-sided McNemar on the discordant pairs, p < 0.05 fails), and
* its FER at the declared floor is <= 0.10.

    python scripts/run_preamble_station_rx.py results/preamble_station_rx/rows.json --seeds 384 --jobs 6
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import sys  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

RUNGS = (7, 8, 9)
PREAMBLES = (48, 96, 192)
OFFSETS_DB = (0.0, -1.0)
RULE_P_ACQ = 0.98
_LINKS: dict = {}


def floor_db(rung: int) -> float:
    from arq.rate_control import DEFAULT_LADDER
    return float(DEFAULT_LADDER[rung].snr_floor_db)


def _link(rung: int, pre: int):
    from arq.phy import RungLink
    if (rung, pre) not in _LINKS:
        _LINKS[(rung, pre)] = RungLink(rung, preamble_len=pre)
    return _LINKS[(rung, pre)]


def trial(job: tuple) -> dict:
    rung, snr, seed_i = job
    import run_crawl_fer_surface as C
    from run_dd_retry_surface import _frame_bits
    seed = C._seed("moderate", float(snr), int(seed_i))
    out = {"rung": rung, "snr": float(snr), "seed": int(seed_i)}
    for pre in PREAMBLES:
        link = _link(rung, pre)
        fs = float(link.fs)
        bits = _frame_bits(link.k, np.random.default_rng(seed))
        burst = np.asarray(link.transmit_burst([bits]), dtype=float)
        x = np.concatenate([np.zeros(int(C.LEAD_NOISE_S * fs)), burst, np.zeros(int(C.TAIL_NOISE_S * fs))])
        # The same fade and noise realisation for every arm: the seed fixes the channel, the frame
        # lengths differ only by the preamble.
        y = C._channel("moderate", fs, float(snr), seed)(x)
        rx, _ = link.receive_burst(y, 1)
        ok = bool(rx and rx[0].bits is not None and np.array_equal(np.asarray(rx[0].bits)[:bits.size], bits))
        out[f"L{pre}"] = int(ok)
    return out


def mcnemar_one_sided(arm_only_fail: int, ref_only_fail: int) -> float:
    """P(at least ``arm_only_fail`` of the discordant pairs go against the arm | no difference)."""
    n = arm_only_fail + ref_only_fail
    return sum(math.comb(n, i) for i in range(arm_only_fail, n + 1)) / 2 ** n if n else 1.0


def report(rows: list[dict]) -> dict:
    out = {}
    for rung in sorted({r["rung"] for r in rows}):
        fl = floor_db(rung)
        print(f"\nrung {rung}  declared floor {fl:+.1f} dB@4k  (moderate, station receiver, paired)")
        print(f"{'SNR':>7}{'arm':>6}{'n':>6}{'FER':>8}{'arm-only:L192-only':>20}{'p (one-sided)':>15}")
        res = {}
        for snr in sorted({r["snr"] for r in rows if r["rung"] == rung}, reverse=True):
            rr = [r for r in rows if r["rung"] == rung and r["snr"] == snr]
            for pre in PREAMBLES:
                fer = 1.0 - float(np.mean([r[f"L{pre}"] for r in rr]))
                a = sum(1 for r in rr if not r[f"L{pre}"] and r["L192"])
                b = sum(1 for r in rr if r[f"L{pre}"] and not r["L192"])
                p = mcnemar_one_sided(a, b)
                res[f"{snr:g}/L{pre}"] = {"n": len(rr), "fer": fer, "arm_only": a, "ref_only": b, "p": p}
                tail = "" if pre == 192 else f"{a:>12}:{b:<7}{p:>15.3f}"
                print(f"{snr:>7.1f}{'L' + str(pre):>6}{len(rr):>6}{fer:>8.3f}{tail}")
        out[rung] = res
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seeds", type=int, default=384)
    ap.add_argument("--seed0", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--rungs", default=",".join(map(str, RUNGS)))
    ap.add_argument("--offsets", type=float, nargs="*", default=list(OFFSETS_DB),
                    help="dB from each rung's declared floor (deeper legs where the floor itself decodes)")
    a = ap.parse_args()
    rungs = [int(v) for v in a.rungs.split(",")]
    jobs = [(rg, round(floor_db(rg) + off, 2), sd) for rg in rungs for off in a.offsets
            for sd in range(a.seed0, a.seed0 + a.seeds)]
    print(f"{len(jobs)} paired trials x {len(PREAMBLES)} arms on {a.jobs} workers", flush=True)
    with Pool(a.jobs, maxtasksperchild=50) as pool:
        rows = pool.map(trial, jobs, chunksize=4)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"rows": rows, "summary": report(rows)}, indent=1))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
