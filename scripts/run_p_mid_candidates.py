#!/usr/bin/env python3
"""Step 0 of BACKLOG P-mid: rung 3's waveform with a lower-rate LDPC, through the station chain.

The candidates copy MIL-STD-188-110C Appendix D's WF3/WF2 step (BPSK r1/3 / r1/4 under the same
probes): rung 3's ``turbo_config`` with only ``code_rate`` changed, k = 972, a QC-LDPC from
:func:`fec.qc_ldpc.make_qc_ldpc` at z = 81 (``docs/reference/prd_p_mid_coherent_low_rate_2026-10-08.md``).

They are injected as extra ``OperatingPoint`` rows **in-process only**: ``DEFAULT_LADDER`` on disk
is untouched and no ``rate_idx`` moves, so this is a bench instrument, not a ladder change. The
audio path is ``run_surface_through_chain``'s own (same seeds, 8 Hz dial, 3x window, own
acquisition, the shipped receiver as arm C, genie-located baseband as arm B), imported rather
than restated so the two cannot drift. Rung 3 runs beside the candidates as the control, and F0
requires it to reproduce ``FER_SURFACE_CHAIN`` cell for cell.

Usage::

    python scripts/run_p_mid_candidates.py --jobs 6          # the PRD's Step 0 sweep
    python scripts/run_p_mid_candidates.py --report          # tables from the JSONL
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import pickle
import sys
import time
from dataclasses import replace
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

import run_surface_through_chain as chainh  # noqa: E402
from arq import phy, rate_control  # noqa: E402
from arq.rate_control import OperatingPoint  # noqa: E402

ANCHOR = 3
#: candidate name -> the `code_rate` string `modem.turbo_qam.get_code` resolves. Step 0's QC
#: codes ("1/3", "1/4") are `make_qc_ldpc` at z = 81 with `QC_BLOCKS` base columns (k = 972);
#: Steps 1/2's are 5G NR base graph 2 (`fec.nr_ldpc`), "@2916" a 3x codeword.
CANDIDATES: dict[str, str] = {
    "cand-bpsk-r13": "1/3",
    "cand-bpsk-r14": "1/4",
    "cand-nr13": "nr-1/3",
    "cand-nr14": "nr-1/4",
    "cand-nr13-k2916": "nr-1/3@2916",
    "cand-nr14-k2916": "nr-1/4@2916",
}
QC_BLOCKS: dict[str, int] = {"1/3": 36, "1/4": 48}
CODE_CACHE_DIR = _REPO / "results" / "p_mid_codes"
DEFAULT_OUT = _REPO / "results" / "p_mid_candidates.jsonl"
#: The PRD's sweep. Moderate on a 1 dB grid (the floor read); AWGN for F1; good for F4.
#: Rung 3 runs every cell too: -2/0/+2 on moderate are F0's reproduction of the shipped surface.
GRID: dict[str, tuple[float, ...]] = {
    "moderate": tuple(float(s) for s in range(-10, 5)),
    "awgn": tuple(float(s) for s in range(-11, 1)),
    "good": tuple(float(s) for s in range(-8, 5, 2)),
}


def _code(name: str):
    """The candidate's LDPC, built once and pickled. The pool SPAWNS its workers on macOS, so
    an unpickled code is rebuilt in every worker: the QC shift search takes 27-165 s and the
    k = 2916 NR generator's Gaussian elimination several minutes."""
    import modem.turbo_qam as tq
    from fec.qc_ldpc import make_qc_ldpc

    rate = CANDIDATES[name]
    path = CODE_CACHE_DIR / f"{name}.pkl"
    if path.exists():
        with open(path, "rb") as fh:
            return pickle.load(fh)
    if rate.startswith("nr-"):
        code = tq.get_code(rate)
    else:
        code = make_qc_ldpc(rate, z=81, n_blocks=QC_BLOCKS[rate], seed=7)
    CODE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        pickle.dump(code, fh)
    return code


def inject() -> dict[str, int]:
    """Append the candidates to the in-memory ladder in this process; return name -> index."""
    import modem.turbo_qam as tq

    base = rate_control.DEFAULT_LADDER
    if any(p.name in CANDIDATES for p in base):
        return {p.name: i for i, p in enumerate(base) if p.name in CANDIDATES}
    anchor = base[ANCHOR]
    extra = []
    for name, rate in CANDIDATES.items():
        tq._CODE_CACHE[rate] = _code(name)
        extra.append(OperatingPoint(name, "turbo", 0.0, 0.0, frozenset({"slow"}),
                                    turbo_config=replace(anchor.turbo_config, code_rate=rate),
                                    note="P-mid Step 0 candidate, in-process only"))
    ladder = tuple(base) + tuple(extra)
    for mod in (rate_control, phy, chainh):
        mod.DEFAULT_LADDER = ladder
    return {p.name: len(base) + i for i, p in enumerate(extra)}


def _task(t: dict) -> dict:
    idx = inject()
    rung = ANCHOR if t["rung"] == "anchor" else idx[t["rung"]]
    t0 = time.process_time()
    if t["arm"] == "C":
        ok = chainh.chain_group(rung, t["channel"], t["snr"], t["blocks"], ("C",))["C"]["ok"]
    else:
        ok = chainh.baseband(rate_control.DEFAULT_LADDER[rung].turbo_config, t["channel"],
                             t["snr"], t["blocks"])
    ok = np.asarray(ok, dtype=bool)
    return {**t, "decoded": int(ok.sum()), "fer": float(1.0 - ok.mean()),
            "ok": [int(v) for v in ok], "cpu_s": round(time.process_time() - t0, 2),
            "evidence": "passband-sim" if t["arm"] == "C" else "sim"}


def _key(r: dict) -> tuple:
    return (r["rung"], r["arm"], r["channel"], float(r["snr"]), int(r["blocks"]))


def load(path: Path) -> dict[tuple, dict]:
    if not path.exists():
        return {}
    return {_key(r): r for r in map(json.loads, path.read_text().splitlines()) if r}


def floor_db(cells: dict[float, float], gate: float = 0.10) -> float | None:
    """Lowest grid SNR from which FER stays <= gate at every higher measured point."""
    snrs = sorted(cells)
    for i, s in enumerate(snrs):
        if all(cells[x] <= gate for x in snrs[i:]):
            return s
    return None


def report(recs: dict[tuple, dict], blocks: int) -> None:
    rungs = ["anchor", *CANDIDATES]
    for channel, grid in GRID.items():
        for arm in ("C", "B"):
            rows = [(r, {s: recs[(r, arm, channel, s, blocks)]["fer"] for s in grid
                         if (r, arm, channel, s, blocks) in recs}) for r in rungs]
            if not any(c for _r, c in rows):
                continue
            print(f"\n{channel}, arm {arm} ({'chain, shipped rx' if arm == 'C' else 'baseband'}), "
                  f"{blocks} blocks/cell")
            print("rung              " + " ".join(f"{s:+7.0f}" for s in grid) + "   floor")
            for r, cells in rows:
                line = " ".join(f"{cells[s]:7.4f}" if s in cells else "      ." for s in grid)
                f = floor_db(cells) if cells else None
                # A floor at the lowest MEASURED point is a bound, not a floor: the grid
                # never reached the arm's waterfall (LESSONS, mid-200-m4).
                edge = "≤" if f is not None and f == min(cells) else ""
                print(f"{r:17s} {line}   {'—' if f is None else f'{edge}{f:+.0f}'}")
    cpu = {}
    for r in recs.values():
        if r["arm"] == "C":
            cpu.setdefault(r["rung"], []).append(r["cpu_s"] / r["blocks"])
    print("\nchain CPU per block (s, process_time, this platform): "
          + ", ".join(f"{k} {np.median(v):.2f}" for k, v in cpu.items()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--blocks", type=int, default=256)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--arms", default="C,B")
    ap.add_argument("--channels", default=None, help="comma list of GRID channels; default all")
    ap.add_argument("--rungs", default=None,
                    help="comma list of candidate names (and/or 'anchor'); default all")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    recs = load(out)
    if args.report:
        report(recs, args.blocks)
        return 0
    rungs = ["anchor", *CANDIDATES] if args.rungs is None else args.rungs.split(",")
    for name in CANDIDATES:      # build the codes once, before the pool forks
        _code(name)
    arms = args.arms.split(",")
    tasks = [{"rung": r, "arm": a, "channel": c, "snr": s, "blocks": args.blocks}
             for c, grid in GRID.items()
             if args.channels is None or c in args.channels.split(",")
             for r in rungs for a in arms
             for s in grid
             if not (a == "B" and c != "moderate")
             and (r, a, c, s, args.blocks) not in recs]
    tasks.sort(key=lambda t: (t["arm"] != "C", list(GRID).index(t["channel"])))
    print(f"{len(tasks)} cells to run, {len(recs)} already in {out}; jobs={args.jobs}", flush=True)
    t0 = time.time()
    with mp.Pool(args.jobs, maxtasksperchild=4) as pool, open(out, "a") as fh:
        for i, r in enumerate(pool.imap_unordered(_task, tasks), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"[{i}/{len(tasks)} {time.time() - t0:5.0f}s] {r['rung']:14s} {r['arm']} "
                  f"{r['channel']:8s} {r['snr']:+4.0f}  FER {r['fer']:.4f}  cpu {r['cpu_s']:.0f}s",
                  flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
