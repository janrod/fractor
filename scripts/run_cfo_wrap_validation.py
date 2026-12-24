#!/usr/bin/env python3
"""Validate `OTALinkConfig.cfo_wrap_ref="known"` against the shipped CFO-wrap scan (W1-W3).

`docs/bench_results/p_mid_cfo_wrap_2026-10-08.md` holds the falsifiers, written first.

* W1/W3: every coherent rung's KNEE cells -- where the committed chain surface reads FER between
  0.02 and 0.7 -- through `run_surface_through_chain`'s own task, arms C (shipped) and K (known)
  decoding identical audio. Raw JSONL in `results/cfo_wrap_validation.jsonl`.
* W2: rung 3 across +-150 Hz of dial offset at +20 / 0 / -3 dB@4k on AWGN, 8 seeds, both arms.

    python scripts/run_cfo_wrap_validation.py --jobs 8
    python scripts/run_cfo_wrap_validation.py --report
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
import time
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

import run_surface_through_chain as chainh  # noqa: E402
from arq.fer_surface_chain import FER_SURFACE_CHAIN, SNR_GRID_DB  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402

OUT = _REPO / "results" / "cfo_wrap_validation.jsonl"
KNEE = (0.02, 0.7)
W2_OFFSETS = tuple(float(x) for x in np.linspace(-150.0, 150.0, 9))
W2_SNRS = (20.0, 0.0, -3.0)


def knee_tasks(blocks: int) -> list[dict]:
    by_name = {p.name: i for i, p in enumerate(DEFAULT_LADDER)}
    tasks = []
    for name, chans in FER_SURFACE_CHAIN.items():
        for ch, row in chans.items():
            for snr, fer in zip(SNR_GRID_DB, row):
                if KNEE[0] <= fer <= KNEE[1]:
                    tasks.append({"kind": "knee", "arms": ["C", "K"], "rung": by_name[name],
                                  "channel": ch, "snr": float(snr), "blocks": blocks})
    return tasks


def w2_tasks() -> list[dict]:
    return [{"kind": "w2", "offset": f, "snr": s, "seeds": 8} for f in W2_OFFSETS for s in W2_SNRS]


def _w2(t: dict) -> dict:
    from functools import partial

    from arq.phy import RungLink
    from channel_sim.awgn import add_snr4k_noise, tx_power
    from channel_sim.profiles import dial_offset_hz

    links = {"C": RungLink(3), "K": RungLink(3, cfo_wrap_ref="known")}
    ok = {"C": 0, "K": 0}
    for seed in range(t["seeds"]):
        rng = np.random.default_rng(20260921 + seed + int(1000 * t["offset"]) + int(10 * t["snr"]))
        bits = rng.integers(0, 2, links["C"].k)
        tx = links["C"].transmit_burst([bits])
        fs = float(links["C"].fs)
        shifted = partial(dial_offset_hz, fs=fs, offset_hz=t["offset"])(lambda x: x)(tx)
        win = np.zeros(int(2.0 * tx.size))
        off = int(0.5 * fs)
        win[off:off + shifted.size] = shifted
        noisy, _ = add_snr4k_noise(win, tx_power(tx), t["snr"], fs, rng=rng)
        for arm, link in links.items():
            ok[arm] += int(chainh._decode_ok(link, noisy.astype(np.float32), bits))
    return {**t, "ok": ok}


def _task(t: dict) -> list[dict]:
    if t["kind"] == "w2":
        return [_w2(t)]
    t0 = time.process_time()
    res = chainh.chain_group(t["rung"], t["channel"], t["snr"], t["blocks"], ("C", "K"))
    cpu = time.process_time() - t0
    return [{**t, "C": res["C"]["ok"], "K": res["K"]["ok"], "cpu_s": round(cpu, 1)}]


def _load() -> list[dict]:
    return [json.loads(x) for x in OUT.read_text().splitlines()] if OUT.exists() else []


def report(recs: list[dict]) -> None:
    from scipy.stats import binomtest

    knees = [r for r in recs if r["kind"] == "knee"]
    print("W1 -- knee cells, K (known-symbol wrap) vs C (shipped), paired blocks")
    per_rung: dict[int, list[int]] = {}
    worst = 1.0
    for r in sorted(knees, key=lambda r: (r["rung"], r["channel"], r["snr"])):
        c, k = np.array(r["C"]), np.array(r["K"])
        won, lost = int(np.sum(k & ~c)), int(np.sum(c & ~k))
        p_lose = binomtest(lost, won + lost, 0.5, alternative="greater").pvalue if won + lost else 1.0
        worst = min(worst, p_lose)
        acc = per_rung.setdefault(r["rung"], [0, 0])
        acc[0] += won
        acc[1] += lost
        print(f"  rung {r['rung']:2d} {r['channel']:8s} {r['snr']:+5.0f}  FER C {1 - c.mean():.4f}"
              f"  K {1 - k.mean():.4f}  won {won:2d} lost {lost:2d}  p(K worse) {p_lose:.3g}")
    print("  pooled per rung: " + ", ".join(f"{g}: {w}/{l}" for g, (w, l) in sorted(per_rung.items())))
    print(f"  smallest per-cell p(K worse): {worst:.3g}")
    w2 = [r for r in recs if r["kind"] == "w2"]
    if w2:
        c = sum(r["ok"]["C"] for r in w2)
        k = sum(r["ok"]["K"] for r in w2)
        n = sum(r["seeds"] for r in w2)
        print(f"W2 -- rung 3, +-150 Hz x {W2_SNRS} dB, AWGN: C {c}/{n}  K {k}/{n}")
        for r in sorted(w2, key=lambda r: (r["snr"], r["offset"])):
            if r["ok"]["C"] != r["ok"]["K"]:
                print(f"  differs at {r['offset']:+7.1f} Hz {r['snr']:+.0f} dB: C {r['ok']['C']} K {r['ok']['K']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--blocks", type=int, default=256)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args(argv)
    recs = _load()
    if args.report:
        report(recs)
        return 0
    have = {json.dumps({k: v for k, v in r.items() if k in ("kind", "rung", "channel", "snr",
                                                             "offset")}, sort_keys=True)
            for r in recs}
    tasks = [t for t in w2_tasks() + knee_tasks(args.blocks)
             if json.dumps({k: v for k, v in t.items() if k in ("kind", "rung", "channel", "snr",
                                                                 "offset")}, sort_keys=True)
             not in have]
    print(f"{len(tasks)} tasks", flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with mp.Pool(args.jobs, maxtasksperchild=4) as pool, open(OUT, "a") as fh:
        for i, rs in enumerate(pool.imap_unordered(_task, tasks), 1):
            for r in rs:
                fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"[{i}/{len(tasks)}] {rs[0]['kind']} {rs[0].get('rung', '')} "
                  f"{rs[0].get('channel', '')} {rs[0]['snr']:+.0f}", flush=True)
    report(_load())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
