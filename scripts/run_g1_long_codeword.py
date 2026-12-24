#!/usr/bin/env python3
"""BACKLOG N4 lever (b), Step 0: do longer LDPC codewords buy the coherent rungs their G1 floor drop?

The question
------------
Under one criterion (FER <= 0.10 on ``ccir_moderate``, ``scripts/run_g1_scoring.py``) the coherent
rungs sit 6-9 dB above their own AWGN floors, and the receiver's genie gap is at most 1.9 dB
(``docs/bench_results/genie_ladder_shipped_rx_2026-10-04.md``). Most of the distance to 30% of
Shannon is therefore the fade, not the receiver. Every coherent rung carries ONE n = 1944 LDPC
codeword per frame: 0.32-1.45 s of air, about one coherence time of a 0.5 Hz Doppler spread. A
frame mostly sees one fade state, so FER at 0.10 is an outage probability. The incumbent answer is
a codeword (or interleaver) spanning several coherence times: Mercury's DATAC17 / QAM16C2 fly
(15936, 9456) and (16200, 9720) LDPC; MIL-STD-188-110's long interleaver is 4.8 s; FreeDV 700D
recovered ~3 dB with a multi-second interleaver (``docs/design.md`` §3). This measures whether a
4x longer codeword, same construction, same receiver, moves the floor.

Arms (all at symbol-rate complex baseband, genie frame timing -- the surface's arm B, ``sim``):

  ship   the rung's own ``turbo_config`` through ``build_qam_link`` (802.11n n=1944 at r1/2,
         ``make_qc_ldpc('3/4', z=81, seed=7)`` at r3/4) -- reproduces ``FER_SURFACE_BASEBAND``.
  q1944  ``make_qc_ldpc(rate, z=81, seed=7)`` -- the long arm's construction at the shipped length,
         so ship -> q1944 is construction and q1944 -> q7776 is length alone (r1/2 only; at r3/4
         q1944 IS ship).
  q7776  ``make_qc_ldpc(rate, z=324, seed=7)``: n = 7776, 4x the block, same rate, pilots,
         modulation, turbo iterations, decoder budget (25 BP iterations, alpha 0.8).

Seeds are the campaign's (``20260826 + 100003*round(10*snr) + block``), so arm ship is the
emitted cell block for block and every arm sees the same noise/fade seed per block.

Falsifiers, written 2026-10-07 BEFORE the sweep ran
---------------------------------------------------
* **F0 (gate).** Arm ship must reproduce ``FER_SURFACE_BASEBAND`` exactly (same seeds, same code,
  same config, 256 blocks) at every shared grid cell it runs. Otherwise nothing here is read.
* **F1 (the lever).** If q7776 does not move rung v4-4's ``moderate`` FER <= 0.10 crossing by
  >= 1.0 dB against q1944, longer codewords cannot carry rung v4-4 to 30% (it needs 1.6 dB at the
  chain) and lever (b) is dead for the rungs that need 2.4-5.3 dB.
* **F2 (mechanism).** If the AWGN crossing moves by as much as the ``moderate`` one (within
  0.3 dB), the gain is finite-length coding gain, not diversity, and will not grow with depth.
* **F3 (cost).** If receive CPU per information bit (``time.process_time``, BLAS pinned to one
  thread) rises more than 1.5x at q7776, the lever spends G4's Pi budget and must say so.

Prediction, also written first (a hypothesis, for scoring the falsifiers against):
rung v4-4 (0.59 s -> 2.35 s frame) +1.5 to +3 dB on ``moderate``; rung 0 (0.32 -> 1.26 s) +1.5 to
+3 dB; rung 3 (1.45 -> 5.8 s) +1 to +2 dB; AWGN +0.2 to +0.5 dB on all three.

Addendum written 2026-10-07 after the `moderate`/AWGN leg launched and BEFORE the `good` leg ran:
rungs 0-1 carry ``max_doppler_hz = 0.15``, so the station only flies them on a `good`-class
(0.1 Hz) channel, and G1 for them is honestly scored there. **F1-good:** at 0.1 Hz the coherence
time is several seconds, so a 1.1-2.2 s codeword is still about one fade. Prediction: +0.5 to
+1.5 dB on rungs v4-4 and 0, i.e. **smaller than on `moderate`**. If the `good` gain is >= the
`moderate` gain, the mechanism is not time diversity and this note's reading is wrong.

Usage
-----
    python scripts/run_g1_long_codeword.py --build-codes          # once; caches H/G to results/
    python scripts/run_g1_long_codeword.py --jobs 8 --blocks 256  # the sweep (resumable JSONL)
    python scripts/run_g1_long_codeword.py --report
"""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import multiprocessing as mp  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from channel_sim import get_profile  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from channel_sim.watterson import WattersonChannel  # noqa: E402
from fec.bp_decoder import BPDecoder  # noqa: E402
from fec.interleaver import Interleaver  # noqa: E402
from fec.ldpc import LDPCCode  # noqa: E402
from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402
from modem.turbo_qam import QAMTurboLink, build_qam_link  # noqa: E402

SYMBOL_RATE = float(SHIPPED_SYMBOL_RATE)
SEED_BASE = 20260826
CODE_DIR = _REPO / "results" / "g1_long_codeword" / "codes"
OUT = _REPO / "results" / "g1_long_codeword" / "runs.jsonl"
RUNGS = (11, 3, 0)
#: The q-arms per code rate, as make_qc_ldpc lift sizes. r3/4 has no q1944 (it IS ship).
Q_ARMS = {"1/2": {"q1944": 81, "q7776": 324, "q15552": 648},
          "3/4": {"q7776": 324, "q15552": 648},
          "5/6": {"q7776": 324, "q15552": 648}}   # 8x and 5/6: Step 1 (2026-10-10), cached by --build-codes
#: SNR grids (dB@4k), centred on each rung's FER_SURFACE_BASEBAND crossing on moderate; the
#: AWGN grid sits on the AWGN waterfall. Integers so arm ship shares cells with the surface.
GRID = {
    (4, "moderate"): (-2, -1, 0, 1, 2, 3, 4, 5, 6, 7),
    (8, "moderate"): (-5, -4, -3, -2, -1, 0, 1, 2),
    (0, "moderate"): (8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20),
    # AWGN grids corrected 2026-10-07 after the first cells read FER 1.000 below the waterfall
    # (rung 3's sits under -2 dB, rung v4-4's between -2 and 0); the low cells already run are kept.
    (4, "awgn"): (-4, -3.5, -3, -2.5, -2, -1.5, -1, -0.5, 0),
    (8, "awgn"): (-7, -6.5, -6, -5.5, -5, -4.5, -4, -3.5, -3, -2.5, -2),
    (0, "awgn"): (5, 5.5, 6, 6.5, 7, 7.5, 8),
    # The `good` leg (F1-good), added before it ran: rungs 0-1's own eligible regime.
    (4, "good"): (0, 1, 2, 3, 4, 5, 6, 7, 8),
    (0, "good"): (10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20),
}


def _rate(rung: int) -> str:
    return DEFAULT_LADDER[rung].turbo_config.code_rate


def _girth_at_least_6_blas(H: np.ndarray) -> bool:
    """`fec.qc_ldpc.girth_at_least_6`, exact, through float32 BLAS. The library's int64 H^T H
    runs without BLAS and takes tens of minutes at n = 7776; column overlaps are integers far
    below 2**24, so float32 is exact here."""
    Hf = np.asarray(H, dtype=np.float32)
    gram = Hf.T @ Hf
    np.fill_diagonal(gram, 0)
    return float(gram.max(initial=0)) <= 1.0


def build_codes() -> None:
    import fec.qc_ldpc as qc
    qc.girth_at_least_6 = _girth_at_least_6_blas
    make_qc_ldpc = qc.make_qc_ldpc
    CODE_DIR.mkdir(parents=True, exist_ok=True)
    for rate, arms in Q_ARMS.items():
        for arm, z in arms.items():
            dst = CODE_DIR / f"{arm}_{rate.replace('/', '')}.npz"
            if dst.exists():
                print("cached", dst.name)
                continue
            t = time.time()
            c = make_qc_ldpc(rate, z=z, seed=7)
            m = np.random.default_rng(0).integers(0, 2, c.k)
            assert c.is_codeword(c.encode(m)), "encode does not satisfy H"
            np.savez_compressed(dst, H=c.H, G=c.G, info_cols=c.info_cols,
                                parity_cols=c.parity_cols, z=c.z)
            print(f"built {dst.name}: n={c.n} k={c.k} rate={c.k / c.n:.4f} in {time.time() - t:.0f} s")


_LINKS: dict = {}


def link_for(rung: int, arm: str) -> QAMTurboLink:
    key = (rung, arm)
    if key in _LINKS:
        return _LINKS[key]
    cfg = DEFAULT_LADDER[rung].turbo_config
    if arm == "ship":
        link = build_qam_link(cfg)
    else:
        d = np.load(CODE_DIR / f"{arm}_{_rate(rung).replace('/', '')}.npz")
        code = LDPCCode(H=d["H"], G=d["G"], info_cols=d["info_cols"],
                        parity_cols=d["parity_cols"], z=int(d["z"]))
        # build_qam_link's own wiring: interleaver seed 1, 25 BP iterations, alpha 0.8.
        link = QAMTurboLink(code, Interleaver(code.n, seed=1),
                            BPDecoder(code.H, max_iter=25, alpha=0.8), cfg)
    _LINKS[key] = link
    return link


def run_cell(task: dict) -> dict:
    """One (rung, arm, channel, snr) cell: the campaign's `_measure`, line for line."""
    rung, arm, channel, snr, b0, b1 = (task[k] for k in ("rung", "arm", "channel", "snr", "b0", "b1"))
    link = link_for(rung, arm)
    code = link.code
    P = None if channel == "awgn" else get_profile(channel)
    ok, cpu = [], 0.0
    for b in range(b0, b1):
        rng = np.random.default_rng(SEED_BASE + 100003 * int(round(snr * 10)) + b)
        m = rng.integers(0, 2, code.k)
        stream, meta = link.modulate(m)
        p_tx = tx_power(stream)
        faded = stream if P is None else WattersonChannel(P, fs=SYMBOL_RATE, rng=rng).apply(stream)
        y, s2 = add_snr4k_noise(faded, p_tx, snr, SYMBOL_RATE, rng)
        t = time.process_time()
        res = link.demodulate(y, meta, noise_var=s2, true_message=m)
        cpu += time.process_time() - t
        ok.append(int(not np.any(res.message_bits != m)))
    return dict(task, ok=ok, k=int(code.k), n=int(code.n), symbols=int(meta["n"]), cpu_s=cpu)


def tasks(blocks: int, chunk: int) -> list[dict]:
    out = []
    for rung in RUNGS:
        arms = ["ship"] + list(Q_ARMS[_rate(rung)])
        for channel in ("moderate", "awgn", "good"):
            for snr in GRID.get((rung, channel), ()):
                for arm in arms:
                    for b0 in range(0, blocks, chunk):
                        out.append(dict(rung=rung, arm=arm, channel=channel, snr=float(snr),
                                        b0=b0, b1=min(blocks, b0 + chunk)))
    return out


def _key(t: dict) -> tuple:
    return (t["rung"], t["arm"], t["channel"], float(t["snr"]), t["b0"], t["b1"])


def sweep(jobs: int, blocks: int, chunk: int) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if OUT.exists():
        done = {_key(json.loads(line)) for line in OUT.open()}
    todo = [t for t in tasks(blocks, chunk) if _key(t) not in done]
    # Long-code cells are ~4x the work: start them first so the tail is short.
    todo.sort(key=lambda t: (t["arm"] != "q7776", t["rung"] != 8))
    print(f"{len(todo)} chunks to run ({len(done)} cached), {jobs} jobs", flush=True)
    t0 = time.time()
    with mp.get_context("spawn").Pool(jobs, maxtasksperchild=8) as pool, OUT.open("a") as f:
        for i, r in enumerate(pool.imap_unordered(run_cell, todo), 1):
            f.write(json.dumps(r) + "\n")
            f.flush()
            if i % 20 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)}  {time.time() - t0:.0f} s", flush=True)


def load() -> dict:
    cells: dict = {}
    for line in OUT.open():
        r = json.loads(line)
        c = cells.setdefault((r["rung"], r["arm"], r["channel"], float(r["snr"])),
                             dict(ok=[], cpu=0.0, k=r["k"], n=r["n"], sym=r["symbols"], b0=[]))
        c["ok"] += r["ok"]
        c["cpu"] += r["cpu_s"]
        c["b0"].append(r["b0"])
    return cells


def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def report() -> None:
    from arq.fer_surface_chain import FER_SURFACE_BASEBAND, SNR_GRID_DB
    from run_g1_scoring import crossing_db
    cells = load()
    print("## F0 -- arm ship against FER_SURFACE_BASEBAND (same seeds, 256 blocks)\n")
    f0_bad = 0
    for (rung, arm, ch, snr), c in sorted(cells.items()):
        if arm != "ship" or snr not in SNR_GRID_DB:
            continue
        row = FER_SURFACE_BASEBAND.get(DEFAULT_LADDER[rung].name, {}).get(ch)
        if row is None:
            continue
        want = row[SNR_GRID_DB.index(snr)]
        got = 1 - np.mean(c["ok"])
        same = abs(got - want) < 1e-3
        f0_bad += not same
        print(f"  rung {rung} {ch} {snr:+.0f}: {got:.4f} vs emitted {want:.4f}  {'ok' if same else 'DIFF'}")
    print(f"F0 {'HELD' if not f0_bad else 'FAILED'} ({f0_bad} differing cells)\n")
    print("## FER by arm\n")
    print("| rung | channel | SNR@4k | " + " | ".join(("ship", "q1944", "q7776")) + " |")
    print("|---|---|---|---|---|---|")
    keys = sorted({(r, ch, s) for (r, a, ch, s) in cells})
    for (r, ch, s) in keys:
        vals = []
        for a in ("ship", "q1944", "q7776"):
            c = cells.get((r, a, ch, s))
            vals.append("—" if c is None else f"{1 - np.mean(c['ok']):.3f} ({len(c['ok'])})")
        print(f"| {r} | {ch} | {s:+.1f} | " + " | ".join(vals) + " |")
    print("\n## Crossings (FER <= 0.10, sustained, log-interpolated) and paired McNemar at each cell\n")
    print("| rung | channel | arm | n | crossing dB@4k | vs q1944/ship dB | CPU s per kbit |")
    print("|---|---|---|---|---|---|---|")
    for rung in RUNGS:
        for ch in ("moderate", "awgn", "good"):
            base = None
            for a in ("ship", "q1944", "q7776"):
                pts = sorted((s, 1 - np.mean(c["ok"])) for (r, aa, cc, s), c in cells.items()
                             if r == rung and aa == a and cc == ch)
                if not pts:
                    continue
                x, cen = crossing_db([p[0] for p in pts], [p[1] for p in pts])
                cs = [c for (r, aa, cc, s), c in cells.items() if r == rung and aa == a and cc == ch]
                kbits = sum(len(c["ok"]) * c["k"] for c in cs) / 1000.0
                cpu = sum(c["cpu"] for c in cs) / kbits
                ref = "q1944" if (a == "q7776" and _rate(rung) == "1/2") else "ship"
                if a in ("ship", "q1944") and x is not None:
                    base = base or {}
                    base[a] = x
                d = (x - base[ref]) if (a == "q7776" and base and ref in base and x is not None) else None
                n = cs[0]["n"]
                xs = "never" if x is None else (("≤ " if cen == "<=" else "") + f"{x:+.2f}")
                print(f"| {rung} | {ch} | {a} | {n} | {xs} | "
                      f"{'' if d is None else f'{-d:+.2f} (gain)'} | {cpu:.3f} |")
    print("\nPaired cells (same seed per block): q7776 wins / loses against the reference arm")
    for (r, a, ch, s), c in sorted(cells.items()):
        if a != "q7776":
            continue
        ref = cells.get((r, "q1944" if _rate(r) == "1/2" else "ship", ch, s))
        if ref is None:
            continue
        w = sum(1 for x, y in zip(c["ok"], ref["ok"]) if x and not y)
        lo = sum(1 for x, y in zip(c["ok"], ref["ok"]) if y and not x)
        if w + lo:
            from scipy.stats import binomtest
            p = binomtest(w, w + lo).pvalue
            print(f"  rung {r} {ch} {s:+.1f}: {w}:{lo}  p = {p:.2g}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build-codes", action="store_true")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--blocks", type=int, default=256)
    ap.add_argument("--chunk", type=int, default=32)
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args(argv)
    if a.build_codes:
        build_codes()
        return 0
    if a.report:
        report()
        return 0
    sweep(a.jobs, a.blocks, a.chunk)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
