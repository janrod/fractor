#!/usr/bin/env python3
"""Step 0 of `prd_req_fallback_2026-10-15.md`: the long-delay fit as a fallback on rungs 1, 2, 10.

`passband-sim`, the station's T/2 receiver. Every block is decoded on the same audio by:
  shipped   the 6 ms decision-directed fit, as today (`RungLink(rung, frac_spaced=True)`);
  plain     the fit off (`run_coherent_dispersion_sweep`'s `DDOFF` receiver);
and the FALLBACK is plain first, shipped only where plain failed: it succeeds if either does, and its
CPU is plain's plus shipped's on plain's failures. Channels: `good` / `moderate` through the chain
generator's `chain_audio` (campaign seeds, 256 blocks, across each rung's waterfall), and R-eq's delay
set (two equal paths 2.8 / 4.2 / 6 ms, `run_coherent_dispersion_sweep.profiles` with SPLIT, its seed
scheme, 64 blocks at +20 / +30 dB).

Falsifier (PRD §3, written before the run): the fallback goes to the owner only if (1) on each rung's
own regime and on `good` its crossing is within 0.2 dB of the better single receiver, (2) on every delay
cell its FER is at most shipped's + 0.02, (3) its median CPU near each floor is at most 1.5x shipped's.

    JOBS=8 python scripts/run_req_fallback.py results/top_rung_2026-10-14/req_fallback.jsonl
    python scripts/run_req_fallback.py --report results/top_rung_2026-10-14/req_fallback.jsonl

R-eq-22 (PRD §5, 2026-10-17): rung 10 alone on fresh seeds, 1 dB steps, 128 delay blocks, a known-good
cell on the original seeds first, and §5's decision rule (the fit off, then the fallback, then shipped):

    RUNGS=10 BLOCK_OFFSET=50000 SNRS=-6,-5,-4,-3,-2,-1,0,1,2,3,4 DELAY_BLOCKS=128 KNOWN_GOOD=1 JOBS=6 \
        python scripts/run_req_fallback.py results/req_eq22/req_eq22.jsonl
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"
os.environ["SPLIT"] = "1"           # the delay set of `run_coherent_dispersion_sweep.profiles`

import json  # noqa: E402
import statistics as st  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from dataclasses import replace  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

#: rung -> SNR grid across its waterfall on `good` / `moderate` (dB@4k)
GRID = {1: (4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0), 2: (4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0),
        10: (-6.0, -4.0, -2.0, 0.0, 2.0, 4.0)}
OWN = {1: "good", 2: "moderate", 10: "moderate"}
DELAYS = ("d2.8_noshift", "d4.2_noshift", "d6_noshift")
DELAY_SNRS = (20.0, 30.0)
RUNGS = tuple(int(r) for r in os.environ.get("RUNGS", "1,2,10").split(","))
#: the first block index; a new offset draws seeds no earlier run used (`_seed` adds it to the SNR term)
BLOCK_OFFSET = int(os.environ.get("BLOCK_OFFSET", "0"))
if os.environ.get("SNRS"):
    GRID = {r: tuple(float(s) for s in os.environ["SNRS"].split(",")) for r in RUNGS}
DELAY_BLOCKS = int(os.environ.get("DELAY_BLOCKS", "64"))


def links(rung: int):
    from arq.phy import RungLink

    shipped = RungLink(rung, frac_spaced=True)
    plain = RungLink(rung, frac_spaced=True)
    plain.ota.turbo.cfg = replace(plain.ota.turbo.cfg, dd_n_taps=None, dd_pre_taps=0,
                                  dd_tap_threshold=0.0)
    return shipped, plain


def decode_pair(shipped, plain, noisy, bits):
    import run_surface_through_chain as rst

    t0 = time.process_time()
    ok_p = bool(rst._decode_ok(plain, noisy, bits))
    t1 = time.process_time()
    ok_s = bool(rst._decode_ok(shipped, noisy, bits))
    t2 = time.process_time()
    return ok_s, ok_p, t2 - t1, t1 - t0


def cell(task: tuple) -> dict:
    rung, chan, snr, blocks, offset = task
    import run_surface_through_chain as rst

    shipped, plain = links(rung)
    ok_s, ok_p, cpu_s, cpu_p, cpu_f = [], [], 0.0, 0.0, 0.0
    span = range(offset, offset + blocks)
    if chan in ("good", "moderate"):
        audio = (rst.chain_audio(shipped, chan, snr, b) for b in span)
    else:
        audio = (delay_audio(shipped, chan, snr, b, rung) for b in span)
    for bits, noisy, _off in audio:
        s, p, ts, tp = decode_pair(shipped, plain, noisy, bits)
        ok_s.append(int(s)); ok_p.append(int(p))
        cpu_s += ts; cpu_p += tp; cpu_f += tp + (0.0 if p else ts)
    n = len(ok_s)
    ok_f = [int(a or b) for a, b in zip(ok_s, ok_p)]
    return {"rung": rung, "channel": chan, "snr": snr, "n": n, "offset": offset,
            "fer_shipped": round(1 - sum(ok_s) / n, 4), "fer_plain": round(1 - sum(ok_p) / n, 4),
            "fer_fallback": round(1 - sum(ok_f) / n, 4),
            "cpu_shipped": round(cpu_s, 2), "cpu_plain": round(cpu_p, 2), "cpu_fallback": round(cpu_f, 2),
            "ok_shipped": ok_s, "ok_plain": ok_p}


def delay_audio(link, chan, snr, b, rung):
    """`run_coherent_dispersion_sweep.cell`'s block construction, its seed scheme."""
    import run_coherent_dispersion_sweep as cds
    import run_surface_through_chain as rst
    from channel_sim.awgn import add_snr4k_noise, tx_power
    from channel_sim.profiles import _watterson_real, dial_offset_hz

    fs = float(link.fs)
    seed = rst._seed(snr, b) + 7919 * rung
    rng = np.random.default_rng(seed)
    bits = rng.integers(0, 2, link.k)
    tx = link.transmit_burst([bits])
    p_tx = tx_power(tx)
    faded = _watterson_real(cds.profiles()[chan], tx, fs, seed)
    faded = dial_offset_hz(lambda x: x, fs, offset_hz=rst.CFO_HZ)(faded)
    win_n = int(round(rst.WINDOW_X * tx.size))
    lo = int(rst.GUARD_S * fs)
    hi = max(lo + 1, win_n - faded.size - lo)
    off = int(rng.integers(lo, hi))
    window = np.zeros(win_n)
    window[off:off + faded.size] = faded
    noisy, _ = add_snr4k_noise(window, p_tx, float(snr), fs, rng=rng)
    return bits, noisy.astype(np.float32), off


def report(path: Path) -> None:
    from arq.rate_control import DEFAULT_LADDER, fer_crossing_db

    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    rows = [x for x in rows if x.get("offset", 0) == BLOCK_OFFSET]
    ok1, ok2, ok3 = True, True, True
    print("crossings (FER <= 0.10): shipped / plain / fallback, dB@4k")
    for rung, grid in GRID.items():
        if rung not in RUNGS:
            continue
        for ch in ("good", "moderate"):
            r = sorted((x for x in rows if x["rung"] == rung and x["channel"] == ch), key=lambda x: x["snr"])
            if len(r) != len(grid):
                continue
            xs = {k: fer_crossing_db(grid, [x[f"fer_{k}"] for x in r]) for k in ("shipped", "plain", "fallback")}
            best = min(v[0] for v in (xs["shipped"], xs["plain"]) if v[0] is not None)
            mark = ""
            if ch in (OWN[rung], "good"):
                good = xs["fallback"][0] is not None and xs["fallback"][0] <= best + 0.2
                ok1 &= good
                mark = "  ok" if good else "  FAILS (1)"
            print(f"  rung {rung:>2} {ch:<8} " + "  ".join(f"{k} {v[1]}{v[0]:+.2f}" if v[0] is not None
                                                        else f"{k} never" for k, v in xs.items()) + mark)
            near = [x for x in r if abs(x["snr"] - DEFAULT_LADDER[rung].snr_floor_db) <= 2.0] or r
            ratio = st.median(x["cpu_fallback"] / max(x["cpu_shipped"], 1e-9) for x in near)
            ok3 &= ratio <= 1.5
            print(f"           CPU fallback / shipped near the floor: {ratio:.2f}x")
    print("delay set: FER shipped / plain / fallback")
    for x in sorted((x for x in rows if x["channel"].startswith("d")), key=lambda x: (x["rung"], x["channel"], x["snr"])):
        good = x["fer_fallback"] <= x["fer_shipped"] + 0.02
        ok2 &= good
        print(f"  rung {x['rung']:>2} {x['channel']:<13} {x['snr']:+5.0f} dB  {x['fer_shipped']:.3f} / "
              f"{x['fer_plain']:.3f} / {x['fer_fallback']:.3f}{'' if good else '  FAILS (2)'}")
    print(f"\n(1) crossings {'hold' if ok1 else 'fail'}; (2) delay cells {'hold' if ok2 else 'fail'}; "
          f"(3) CPU {'holds' if ok3 else 'fails'} -> "
          + ("the fallback goes to the owner" if ok1 and ok2 and ok3 else "parked"))


def report_r22(path: Path, original: Path | None = None) -> None:
    """PRD §5's decision rule for rung 10 on fresh seeds: the fit off, then the fallback, then shipped."""
    from arq.rate_control import DEFAULT_LADDER, fer_crossing_db

    allrows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    kg = [x for x in allrows if x.get("offset", 0) == 0]
    if kg and original is not None and original.exists():
        old = [json.loads(x) for x in original.read_text().splitlines() if x.strip()]
        for k in kg:
            o = [x for x in old if (x["rung"], x["channel"], x["snr"]) == (k["rung"], k["channel"], k["snr"])]
            same = bool(o) and o[0]["ok_shipped"] == k["ok_shipped"] and o[0]["ok_plain"] == k["ok_plain"]
            print(f"known-good rung {k['rung']} {k['channel']} {k['snr']:+.0f} dB on the original seeds: "
                  + ("reproduces block for block" if same else "DOES NOT reproduce"))
    rows = [x for x in allrows if x.get("offset", 0) == BLOCK_OFFSET and x["rung"] == 10]
    grid = GRID[10]
    xs, cpu = {}, {}
    for ch in ("good", "moderate"):
        r = sorted((x for x in rows if x["channel"] == ch), key=lambda x: x["snr"])
        assert len(r) == len(grid), (ch, len(r))
        xs[ch] = {k: fer_crossing_db(grid, [x[f"fer_{k}"] for x in r])[0] for k in ("shipped", "plain", "fallback")}
        near = [x for x in r if abs(x["snr"] - DEFAULT_LADDER[10].snr_floor_db) <= 2.0] or r
        cpu[ch] = (st.median(x["cpu_fallback"] / max(x["cpu_shipped"], 1e-9) for x in near),
                   st.median(x["cpu_plain"] / max(x["cpu_shipped"], 1e-9) for x in near))
        won_p = sum(a > b for x in r for a, b in zip(x["ok_plain"], x["ok_shipped"]))
        won_s = sum(b > a for x in r for a, b in zip(x["ok_plain"], x["ok_shipped"]))
        print(f"rung 10 {ch:<8} crossing shipped {xs[ch]['shipped']:+.2f}  plain {xs[ch]['plain']:+.2f}  "
              f"fallback {xs[ch]['fallback']:+.2f} dB@4k; paired plain won {won_p} / shipped won {won_s}; "
              f"CPU near the floor: fallback {cpu[ch][0]:.2f}x, plain {cpu[ch][1]:.2f}x shipped")
    d = [x for x in rows if x["channel"].startswith("d")]
    n_d = sum(x["n"] for x in d)
    lost = sum(round((x["fer_plain"] - x["fer_shipped"]) * x["n"]) for x in d)
    print(f"delay set: {n_d} blocks; the fit off decodes {lost} fewer than shipped")
    for x in sorted(d, key=lambda x: (x["channel"], x["snr"])):
        print(f"  {x['channel']:<13} {x['snr']:+5.0f} dB  FER shipped {x['fer_shipped']:.3f} plain "
              f"{x['fer_plain']:.3f} fallback {x['fer_fallback']:.3f}")
    off_x = all(xs[c]["plain"] <= min(xs[c]["shipped"], xs[c]["fallback"]) + 0.2 for c in xs)
    off_d = lost <= 0.02 * n_d and all(x["fer_plain"] <= x["fer_shipped"] + 0.05 for x in d)
    fb_x = all(xs[c]["fallback"] <= min(xs[c]["shipped"], xs[c]["plain"]) + 0.2 for c in xs)
    fb_d = all(x["fer_fallback"] <= x["fer_shipped"] + 0.02 for x in d)
    fb_c = all(v[0] <= 1.5 for v in cpu.values())
    print(f"(1) the fit off: crossings {'hold' if off_x else 'fail'}, delay set {'holds' if off_d else 'fails'}")
    print(f"(2) the fallback: crossings {'hold' if fb_x else 'fail'}, delay cells {'hold' if fb_d else 'fail'}, "
          f"CPU {'holds' if fb_c else 'fails'}")
    verdict = ("the fit off goes to the owner" if off_x and off_d else
               "the fallback goes to the owner" if fb_x and fb_d and fb_c else "the shipped fit stays")
    print("R-eq-22 verdict: " + verdict)


def main() -> int:
    if sys.argv[1] == "--report":
        if RUNGS == (10,) and BLOCK_OFFSET:
            report_r22(Path(sys.argv[2]), Path(os.environ["ORIGINAL"]) if os.environ.get("ORIGINAL") else None)
        else:
            report(Path(sys.argv[2]))
        return 0
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    tasks = [(r, ch, s, 256, BLOCK_OFFSET) for r, g in GRID.items() if r in RUNGS
             for ch in ("good", "moderate") for s in g]
    tasks += [(r, d, s, DELAY_BLOCKS, BLOCK_OFFSET) for r in RUNGS for d in DELAYS for s in DELAY_SNRS]
    tasks.sort(key=lambda t: t[2])                     # low SNR (slow, failing) first
    if os.environ.get("KNOWN_GOOD"):                   # the original seeds first: must reproduce
        tasks.insert(0, (10, "moderate", -2.0, 256, 0))
    with Pool(int(os.environ.get("JOBS", "8")), maxtasksperchild=1) as pool, open(out, "w") as fh:
        for i, r in enumerate(pool.imap_unordered(cell, tasks), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"[{i}/{len(tasks)}] rung {r['rung']:>2} {r['channel']:<13} {r['snr']:+5.0f} dB  "
                  f"shipped {r['fer_shipped']:.3f} plain {r['fer_plain']:.3f} fallback {r['fer_fallback']:.3f}",
                  flush=True)
    if RUNGS == (10,) and BLOCK_OFFSET:
        report_r22(out, Path(os.environ["ORIGINAL"]) if os.environ.get("ORIGINAL") else None)
    else:
        report(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
