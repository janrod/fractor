#!/usr/bin/env python3
"""Falsifier 1 of `prd_fst4_robust_rung_2026-10-12.md` §5a: the robust floors with the station's
decision-directed retry (`RungLink.robust_dd_retry`) against without it. `sim`.

The crawl FER surface's channel (`run_crawl_fer_surface._channel`: `ccir_moderate`, one realisation
per frame, 8 Hz dial, 1.0 s lead / 0.5 s tail noise, noise referenced to the pre-fade transmit
power) and its seeding (`_seed`). One difference: the payload is a real DATA frame (random payload
bytes, CRC-16) rather than random bits, because the retry is CRC-arbitrated and accepts nothing
else. Decoded by `RungLink.receive_burst`, own acquisition; a frame succeeds iff its bits come back.

``EARLY_MS=x`` moves the payload x ms early against its preamble, as real SSB radios deliver it.

Falsifier, written in the PRD before the build: the floor (FER <= 0.10 crossing) of rungs 8 and
21 must move >= 1.0 dB deeper on `moderate` over 128 seeds, else the retry stays opt-in.

    python scripts/run_dd_retry_surface.py --seeds 128 --jobs 10 results/dd_retry_surface/rows.json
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

GRID = {4: np.arange(-15.5, -10.75, 0.5), 7: np.arange(-14.0, -9.75, 0.5),
        8: np.arange(-7.5, -1.75, 0.5), 9: np.arange(-11.0, -5.75, 0.5)}
#: ``--grid crawl``: the crawl FER surface's own grid points (`arq.fer_surface_crawl.SNR_GRID_DB`) over
#: each rung's transition, so the two arms can be dropped into protosim as rows (falsifier 2,
#: `run_dd_retry_protosim.py`). Below a range both arms measured FER 1.0; above it both ~0.
CRAWL_RANGE = {4: (-22.0, -8.0), 7: (-17.0, -10.0), 8: (-11.0, -2.0), 9: (-14.0, -5.0)}
_LINKS: dict = {}


def crawl_grid(rung: int, channel: str = "moderate", lo: float | None = None,
               hi: float | None = None) -> list[float]:
    """The crawl grid over the rung's transition. `moderate` uses the hand-set range above; any
    other channel takes it from the committed surface's own row: from 3 dB below its deepest point
    under FER 0.999 (the retry reaches deeper) to its shallowest point over FER 0.005."""
    from arq.fer_surface_crawl import FER_SURFACE, SNR_GRID_DB
    from arq.rate_control import DEFAULT_LADDER
    if lo is not None and hi is not None:     # an explicit extension (deeper points for the clamp)
        pass
    elif channel == "moderate":
        lo, hi = CRAWL_RANGE[rung]
    else:
        row = FER_SURFACE[DEFAULT_LADDER[rung].fer_key][channel]
        live = [g for g, v in zip(SNR_GRID_DB, row) if v is not None and 0.005 < v < 0.999]
        lo, hi = (min(live) - 3.0, max(live)) if live else CRAWL_RANGE[rung]
    return [float(g) for g in SNR_GRID_DB if lo - 1e-9 <= g <= hi + 1e-9]


def _frame_bits(k: int, rng) -> np.ndarray:
    """A full DATA frame for a ``k``-bit block; on the 96-bit crawl block the compact frame, the
    only DATA layout that fits it."""
    from arq.frame import COMPACT_K, COMPACT_MAX_PAYLOAD, HEADER_BITS, Frame, FrameType
    if k == COMPACT_K:
        payload = bytes(rng.integers(0, 256, COMPACT_MAX_PAYLOAD).astype(np.uint8))
        return np.asarray(Frame(FrameType.DATA, seq=int(rng.integers(0, 32)), session_id=1, payload=payload)
                          .to_compact_bits(k), dtype=int)
    n = (k - HEADER_BITS - 16) // 8
    payload = bytes(rng.integers(0, 256, n).astype(np.uint8))
    return np.asarray(Frame(FrameType.DATA, seq=int(rng.integers(0, 32)), payload=payload)
                      .to_bits(k), dtype=int)


def trial(job: tuple) -> dict:
    channel, rung, snr, seed_i = job
    import run_crawl_fer_surface as C
    from arq.phy import RungLink
    if rung not in _LINKS:
        on = RungLink(rung)
        on.robust_dd_retry = True
        _LINKS[rung] = (RungLink(rung), on)
    off, on = _LINKS[rung]
    seed = C._seed(channel, float(snr), int(seed_i))
    bits = _frame_bits(off.k, np.random.default_rng(seed))
    fs = float(off.fs)
    burst = np.asarray(off.transmit_burst([bits]), dtype=float)
    early = float(os.environ.get("EARLY_MS", "0"))
    if early:
        # Real SSB radios deliver the split-baud payload 1.5-3.5 ms EARLY against its low-baud
        # preamble (`robust_payload_timing_2026-10-01.md`): cut that much at the boundary.
        cut = int(round(off.ota.cfg.lead_silence_s * fs)) + int(off.ota.preamble_samples)
        n = int(round(early * fs / 1000.0))
        burst = np.concatenate([burst[:cut], burst[cut + n:]])
    x = np.concatenate([np.zeros(int(C.LEAD_NOISE_S * fs)), burst,
                        np.zeros(int(C.TAIL_NOISE_S * fs))])
    y = C._channel(channel, fs, float(snr), seed)(x)
    out = {"channel": channel, "rung": rung, "snr": float(snr), "seed": int(seed_i)}
    for arm, L in (("shipped", off), ("dd", on)):
        rx, _ = L.receive_burst(y, 1)
        out[arm] = int(bool(rx and rx[0].bits is not None
                            and np.array_equal(np.asarray(rx[0].bits)[:bits.size], bits)))
    return out


def main() -> None:
    from run_genie_phase_robust import crossing
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seeds", type=int, default=128)
    ap.add_argument("--jobs", type=int, default=10)
    ap.add_argument("--rungs", default="4,7,8,9")
    ap.add_argument("--channel", default="moderate")
    ap.add_argument("--grid", choices=("sweep", "crawl"), default="sweep")
    ap.add_argument("--lo", type=float, default=None, help="with --grid crawl: explicit range bottom")
    ap.add_argument("--hi", type=float, default=None, help="with --grid crawl: explicit range top")
    a = ap.parse_args()
    rungs = [int(v) for v in a.rungs.split(",")]
    grid = ((lambda rg: crawl_grid(rg, a.channel, a.lo, a.hi)) if a.grid == "crawl"
            else (lambda rg: GRID[rg]))
    jobs = [(a.channel, rg, float(s), sd) for rg in rungs for s in grid(rg) for sd in range(a.seeds)]
    with Pool(a.jobs, maxtasksperchild=50) as pool:
        rows = pool.map(trial, jobs, chunksize=4)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    for rg in rungs:
        rr = [r for r in rows if r["rung"] == rg]
        snrs = sorted({r["snr"] for r in rr})
        fer = {arm: [1 - np.mean([r[arm] for r in rr if r["snr"] == s]) for s in snrs]
               for arm in ("shipped", "dd")}
        lost = sum(1 for r in rr if r["shipped"] and not r["dd"])
        print(f"\nrung {rg} ({a.channel}, {a.seeds} paired seeds)\n{'SNR':>7}{'shipped':>9}{'dd':>7}")
        for i, s in enumerate(snrs):
            print(f"{s:>7.1f}{fer['shipped'][i]:>9.3f}{fer['dd'][i]:>7.3f}")
        xs, xd = crossing(snrs, fer["shipped"]), crossing(snrs, fer["dd"])
        verdict = ("" if rg not in (8, 9) else
                   f" -> falsifier {'passes' if xs - xd >= 1.0 else 'FIRES'} (>= 1.0 dB)")
        print(f"FER<=0.10: shipped {xs:+.2f}  dd {xd:+.2f}  gain {xs - xd:+.2f} dB; "
              f"paired frames the retry lost: {lost}{verdict}")


if __name__ == "__main__":
    main()
