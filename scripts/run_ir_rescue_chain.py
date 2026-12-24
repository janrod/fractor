#!/usr/bin/env python3
"""Does one exact IR increment rescue a frame the shipped receiver lost? (`passband-sim`)

The measurement IR-HARQ stands or falls on, taken BEFORE any protocol wiring
(`docs/reference/prd_ir_harq_extension_2026-09-30.md`). Each block goes through the station chain
exactly as `scripts/run_surface_through_chain.py` builds it -- `RungLink.transmit_burst` with its
keying bracket, the Watterson fade on the analytic passband, an 8 Hz dial offset, the frame at a
random offset in a 3x window, AWGN referenced to the keyed samples -- and is received by the
bare `RungLink(rung)`, the shipped receiver. For every block the receiver LOSES, it records:

* ``ir_m``   -- does the failed reception's stored ``channel_llr`` plus the first ``m`` exact
  extension bits (`fec.ir_extension.IRExtension`) decode to the transmitted frame? m in SIZES.
* ``chase``  -- the baseline IR must beat: a full retransmission of the same bits through an
  independent channel realisation, Chase-combined with the first look (``ChaseCombiner``).
* ``retx``   -- the retransmission on its own (no combining).

Falsifier, written before the run: a 432-bit increment costs ~0.5 of a frame (two ride in one
k=972 frame with their target bytes), and a full retransmission rescues with probability ~0.9
at a rung's floor, i.e. ~1.1 frames per recovery. So IR pays iff P(rescue | lost, m=432) > 0.45.
At or below 0.45 at a rung's operating points, IR loses to plain retransmission there and is
not worth wiring for that rung.

    python scripts/run_ir_rescue_chain.py --blocks 256 --jobs 6
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
import time
from functools import partial
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO))

from arq.phy import RungLink  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from fec.bp_decoder import BPDecoder  # noqa: E402
from fec.harq import ChaseCombiner  # noqa: E402
from fec.ir_extension import IRExtension  # noqa: E402

CFO_HZ, WINDOW_X, GUARD_S, SEED_BASE = 8.0, 3.0, 0.5, 20260930
SIZES = (216, 432, 864)
#: rung -> SNR@4k points bracketing its chain waterfall on ccir_moderate (arq/fer_surface_chain)
POINTS = {8: (-2.0, 0.0, 2.0), 7: (0.0, 2.0, 4.0), 4: (2.0, 4.0, 6.0), 5: (6.0, 8.0, 10.0)}


def _window(link, bits, snr: float, seed: int) -> np.ndarray:
    """One received window (after `run_surface_through_chain.chain_audio`, explicit bits+seed)."""
    from channel_sim.profiles import compose, dial_offset_hz, make_profile

    fs = float(link.fs)
    rng = np.random.default_rng(seed)
    tx = link.transmit_burst([bits])
    p_tx = tx_power(tx)
    fading = compose(make_profile("ccir_moderate", fs, snr4k_db=None, seed=seed, single_shot=True),
                     partial(dial_offset_hz, fs=fs, offset_hz=CFO_HZ))
    faded = fading(tx)
    win_n = int(round(WINDOW_X * tx.size))
    lo = int(GUARD_S * fs)
    hi = max(lo + 1, win_n - faded.size - lo)
    off = int(rng.integers(lo, hi))
    window = np.zeros(win_n)
    window[off:off + faded.size] = faded
    noisy, _ = add_snr4k_noise(window, p_tx, float(snr), fs, rng=rng)
    return noisy.astype(np.float32)


def _ok(rx, bits) -> bool:
    got = rx.bits if rx is not None else None
    return bool(got is not None and np.asarray(got).size >= bits.size
                and np.array_equal(np.asarray(got, dtype=int)[:bits.size], bits))


def _cell(task: tuple[int, float, int, int]) -> list[dict]:
    rung, snr, b0, b1 = task
    link = RungLink(rung)
    code = link.code
    ext = IRExtension(code)
    out = []
    for b in range(b0, b1):
        seed = SEED_BASE + 100003 * int(round(snr * 10)) + 7919 * rung + b
        bits = np.random.default_rng(seed).integers(0, 2, link.k)
        rx, _ = link.receive_burst(_window(link, bits, snr, seed), 1)
        r0 = rx[0] if rx else None
        rec = {"rung": rung, "snr": snr, "b": b, "ok": _ok(r0, bits)}
        if not rec["ok"]:
            llr = getattr(r0, "channel_llr", None) if r0 is not None else None
            rec["have_llr"] = llr is not None
            if llr is not None:
                for m in SIZES:
                    ok, msg = ext.decode(llr, ext.increment(bits, m))
                    rec[f"ir_{m}"] = bool(ok and np.array_equal(msg, bits))
            # the retransmission baseline: same bits, an independent realisation
            rx2, _ = link.receive_burst(_window(link, bits, snr, seed + 50_000_000), 1)
            r1 = rx2[0] if rx2 else None
            rec["retx"] = _ok(r1, bits)
            l2 = getattr(r1, "channel_llr", None) if r1 is not None else None
            if llr is not None and l2 is not None:
                comb = ChaseCombiner(BPDecoder(code.H, max_iter=link.decoder_iters,
                                               alpha=link.decoder_alpha), code.n)
                comb.add(0, llr)
                o = comb.add(0, l2)
                rec["chase"] = bool(o.success) and np.array_equal(
                    np.asarray(code.message_bits(o.bits)).astype(int), bits)
        out.append(rec)
    return out


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--blocks", type=int, default=256)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--rungs", default="3,13,11,12")
    ap.add_argument("--out", default=str(_REPO / "results" / "ir_rescue_chain.json"))
    a = ap.parse_args(argv)
    rungs = [int(x) for x in a.rungs.split(",")]
    chunk = 16
    tasks = [(r, s, b, min(b + chunk, a.blocks)) for r in rungs for s in POINTS[r]
             for b in range(0, a.blocks, chunk)]
    t0 = time.time()
    with mp.Pool(a.jobs, maxtasksperchild=4) as pool:
        recs = [x for part in pool.imap_unordered(_cell, tasks) for x in part]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(recs))
    print(f"{len(recs)} blocks in {time.time() - t0:.0f} s -> {a.out}  (evidence class: passband-sim)")
    print("rung  SNR   FER    lost  IR216        IR432              IR864        chase        retx")
    for r in rungs:
        for s in POINTS[r]:
            cell = [x for x in recs if x["rung"] == r and x["snr"] == s]
            lost = [x for x in cell if not x["ok"]]
            n = len(lost)
            def frac(key):
                k = sum(1 for x in lost if x.get(key))
                return k, n
            row = f"{r:>4} {s:+5.1f} {n / max(len(cell), 1):6.3f} {n:5d}"
            for key in ("ir_216", "ir_432", "ir_864", "chase", "retx"):
                k, nn = frac(key)
                lo, hi = wilson(k, nn)
                row += f"  {k:3d}/{nn:<3d}" + (f"[{lo:.2f},{hi:.2f}]" if key == "ir_432" else "")
            print(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
