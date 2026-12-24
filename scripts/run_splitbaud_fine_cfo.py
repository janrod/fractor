#!/usr/bin/env python3
"""Does the split-baud acquirer's CFO estimate track a dial offset, and what does it cost?

The defect (2026-09-22)
-----------------------
``modem.split_baud.SplitBaudLink`` builds its ``FSKAcquirer`` with ``cfo_step_hz=2.5``
over ``cfo_range_hz=60``. The *grid* is 2.5 Hz but the *resolution* is the preamble
symbol's matched-filter lobe — pre-baud 23.81 at fs 4000 gives a 41.7 ms symbol and a
~24 Hz lobe — so the grid is an order of magnitude finer than anything the coarse
correlator can resolve. Detection never noticed; the estimate's accuracy is what this
harness measures, against the offset a real radio actually puts on the signal (an
IC-7300's ±0.5 ppm TCXO is **±7 Hz at 14 MHz**).

The fix under test
------------------
``FSKAcquirer(fine_cfo_baseline_s=...)`` — a coherent dechirp against the known
preamble, cut into segments no longer than the bound and accumulated **non-coherently**,
copying ``OTALink._refine_cfo``'s fix in commit ``a49e119``. It is receiver-only: the
transmitted burst does not move (``modem/tests/test_split_baud.py`` asserts that
byte-for-byte), and ``fine_cfo_baseline_s=None`` reproduces the pre-fix receiver.

What each leg answers
---------------------
``sanity``
    Every rung × arm decodes a known-good input before any other number is reported
    (CLAUDE.md: never trust a harness that has not decoded one).
``sweep``
    The estimator's error, detection, timing and decode, per rung × arm × dial offset,
    on paired seeds — one arm's trial sees the same message, the same fade and the same
    offset as the other's, so a difference between arms is the receiver and nothing
    else. Each rung runs at its own declared floor, which is where a CFO error has the
    least margin to hide in. Offsets run to ±60 Hz, the acquirer's design capture range.
``bound``
    The coherence bound, swept rather than picked: {0.25, 0.5, 0.75, 1.0, 2.0 s, the
    whole preamble, off}. One segment == the whole-preamble coherent periodogram.
``artefact``
    The control that settles what a "dial offset" is. It runs every point twice — once
    with the offset applied through the analytic signal (a real mistune) and once by
    multiplying the *real* audio by a cosine, which leaves an equal-power image at −f.
    The cosine arm reproduces the withdrawn 2026-09-22 diagnosis exactly (rung 7:
    58/64 → 27/64 at 1 Hz, estimate pinned near +0.5 Hz whatever is applied) while the
    analytic arm is flat. Kept as a leg, not a footnote: the same defect class was found
    twice in one night, here and in ``to_receiver_iq`` (``7d8dc81``).

Conventions: paired seeds across arms; BLAS threads pinned before ``numpy`` (CLAUDE.md);
the worker pool terminated by handle in a ``finally``; no bare ``except`` anywhere in a
trial. Evidence class ``passband-sim`` — nothing here has been on the air.
"""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import json
import multiprocessing as mp
import sys
import time
from dataclasses import replace
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channel_sim.profiles import make_profile  # noqa: E402
from modem.split_baud import (ROBUST_CRAWL_RUNGS, SplitBaudLink,  # noqa: E402
                              _analytic, rung_config)

FS = 4000.0
PROFILE = "ccir_moderate"
SANITY_SNR_DB = 10.0

# The dial offsets. 0/±1/±3 are the diagnosis's own points, ±7 is the IC-7300's real
# error at 14 MHz (±0.5 ppm after warm-up), ±15/±30 are well past it, and ±60 is the
# acquirer's declared capture range — the point of that row is that it still works.
OFFSETS_HZ = (0.0, 1.0, -1.0, 3.0, -3.0, 7.0, -7.0, 15.0, -15.0, 30.0, -30.0, 60.0, -60.0)

# Coherence bounds for the sweep. `None` is the pre-fix receiver; `WHOLE` is a bound past
# the 8.06 s preamble, i.e. one segment and a plain coherent periodogram.
WHOLE_S = 99.0
BOUNDS = (None, 0.25, 0.5, 0.75, 1.0, 2.0, WHOLE_S)

# Rung -> block size. Every rung is measured at its OWN declared floor — where a CFO
# error has the least margin to hide in — read back from `ROBUST_CRAWL_RUNGS` rather
# than written here, and the geometry comes from `rung_config` for the same reason:
# rung 7 was re-pointed from `payload_m=8` to `payload_m=32` on 2026-09-22 (`df163f6`)
# and a harness holding its own copy would have gone on measuring the retired one.
RUNGS: dict[int, int] = {4: 96, 5: 96, 6: 96, 7: 972}


def floor_db(rung: int) -> float:
    """The rung's declared SNR@4k floor, from the one place that owns it."""
    return float(ROBUST_CRAWL_RUNGS[rung]["design_snr_db"])


def build(rung: int, bound: float | None) -> SplitBaudLink:
    """Rung index + coherence bound -> link. Only the receiver's bound varies."""
    return SplitBaudLink(replace(rung_config(rung, message_len=RUNGS[rung], fs=FS),
                                 fine_cfo_baseline_s=bound))


def apply_dial_offset(audio: np.ndarray, cfo_hz: float, fs: float = FS) -> np.ndarray:
    """A single-sideband dial offset on real passband audio.

    Via the analytic signal, so the result is the audio translated by ``+cfo_hz`` — what
    a mistuned receiver sees. A dial offset translates a spectrum; it does not mirror it.

    :func:`mirrored_offset` is the wrong way to do this, kept as a control because the
    wrong way is what produced the withdrawn diagnosis: it costs rung 7 **58/64 → 27/64
    at 1 Hz** and pins the estimate near +0.5 Hz at every offset, neither of which is a
    property of the receiver.
    """
    if cfo_hz == 0.0:
        return np.asarray(audio, dtype=float)
    t = np.arange(audio.size)
    return np.real(_analytic(audio) * np.exp(2j * np.pi * cfo_hz * t / fs))


def mirrored_offset(audio: np.ndarray, cfo_hz: float, fs: float = FS) -> np.ndarray:
    """The defective form of the above: multiply the REAL audio by a cosine.

    That is ``½[x(t) shifted +f] + ½[x(t) shifted −f]`` — an equal-power image at −f,
    so the spectrum stays symmetric about the original. There is no offset for any
    estimator to find and the image is a 0 dB co-channel interferer. Only the
    ``artefact`` leg calls this; it is a control, never a channel.
    """
    if cfo_hz == 0.0:
        return np.asarray(audio, dtype=float)
    t = np.arange(audio.size)
    return np.asarray(audio, dtype=float) * np.cos(2 * np.pi * cfo_hz * t / fs)


def _trial(job: tuple[int, float | None, float, float, int]) -> tuple:
    """One paired trial: ``(rung, bound, snr4k_db, offset_hz, seed)`` -> measurements.

    The seed fixes the message and the fade, so the same ``(rung, snr, offset, seed)``
    is the same physical trial in every arm; only the receiver's bound differs.
    """
    rung, bound, snr_db, offset_hz, seed = job
    mirrored = seed < 0                     # the `artefact` leg's control arm
    seed = ~seed if mirrored else seed
    link = build(rung, bound)
    msg = np.random.default_rng(7000 + seed).integers(0, 2, link.message_bits)
    channel = make_profile(PROFILE, fs=FS, snr4k_db=snr_db, seed=100 + seed)
    shift = mirrored_offset if mirrored else apply_dial_offset
    rx = shift(channel(link.transmit(msg)), offset_hz)
    decoded, info = link.receive(rx)
    true_start = int(round(link.cfg.lead_silence_s * FS))
    return (rung, bound, snr_db, offset_hz,
            int(np.array_equal(decoded, msg)),
            float(info.cfo_hz - offset_hz),
            int(info.timing - true_start),
            float(info.metric))


def run(jobs: list[tuple], n_jobs: int) -> list[tuple]:
    """Fan out, terminating the pool by handle on every exit path."""
    if n_jobs <= 1:
        return [_trial(j) for j in jobs]
    pool = mp.Pool(n_jobs, maxtasksperchild=1)
    try:
        return pool.map(_trial, jobs, chunksize=4)
    finally:
        pool.terminate()
        pool.join()


def aggregate(rows: list[tuple], pre_sps: dict[int, int]) -> dict:
    """Group trials by (rung, bound, snr, offset) into the reported statistics."""
    agg: dict[tuple, dict] = {}
    for rung, bound, snr, off, ok, err, tim, metric in rows:
        a = agg.setdefault((rung, bound, snr, off),
                           {"n": 0, "ok": 0, "err": [], "tim": [], "metric": []})
        a["n"] += 1
        a["ok"] += ok
        a["err"].append(err)
        a["tim"].append(tim)
        a["metric"].append(metric)
    out = {}
    for key, a in agg.items():
        err = np.abs(np.asarray(a["err"]))
        tim = np.abs(np.asarray(a["tim"]))
        # Detection = the coarse stage landed within one preamble symbol of the truth.
        # It is the statistic the fix must not regress; the fine stage never touches it.
        guard = pre_sps[key[0]]
        out[key] = {
            "n": a["n"], "decoded": a["ok"], "decode_frac": a["ok"] / a["n"],
            "cfo_err_median_hz": float(np.median(err)),
            "cfo_err_p90_hz": float(np.percentile(err, 90)),
            "cfo_err_max_hz": float(err.max()),
            "timing_err_median": float(np.median(tim)),
            "detect_frac": float(np.mean(tim <= guard)),
            "metric_mean": float(np.mean(a["metric"])),
        }
    return out


def _key(k: tuple) -> str:
    rung, bound, snr, off = k
    return f"r{rung}|{'off' if bound is None else f'{bound:g}'}|{snr:g}|{off:+g}"


# =========================================================================== #
# Legs.
# =========================================================================== #
def leg_sanity(rungs: list[int], bounds: list[float | None], seeds: int,
               n_jobs: int, pre_sps: dict[int, int]) -> dict:
    jobs = [(r, b, SANITY_SNR_DB, 0.0, s)
            for r in rungs for b in bounds for s in range(seeds)]
    agg = aggregate(run(jobs, n_jobs), pre_sps)
    bad = {_key(k): v["decode_frac"] for k, v in agg.items() if v["decode_frac"] < 1.0}
    return {"snr4k_db": SANITY_SNR_DB, "seeds": seeds, "trials": len(jobs),
            "all_error_free": not bad, "failures": bad}


def leg_sweep(rungs: list[int], bounds: list[float | None], offsets: list[float],
              seeds: int, n_jobs: int, pre_sps: dict[int, int]) -> dict:
    jobs = [(r, b, floor_db(r), off, s)
            for r in rungs for b in bounds for off in offsets for s in range(seeds)]
    t0 = time.time()
    agg = aggregate(run(jobs, n_jobs), pre_sps)
    return {"profile": PROFILE, "fs": FS, "seeds": seeds, "trials": len(jobs),
            "wall_s": round(time.time() - t0, 1),
            "rows": {_key(k): v for k, v in sorted(agg.items(), key=str)}}


def leg_artefact(rungs: list[int], bounds: list[float | None], offsets: list[float],
                 seeds: int, n_jobs: int, pre_sps: dict[int, int]) -> dict:
    """Both ways of applying an offset, same seeds, same rungs, same arms.

    The control arm is encoded as a negative seed (``~s``) so it shares ``_trial`` and
    therefore shares the message, the fade and the receiver with its twin — the two rows
    differ in one line of arithmetic and nothing else.
    """
    jobs = [(r, b, floor_db(r), off, sgn(s))
            for r in rungs for b in bounds for off in offsets
            for s in range(seeds) for sgn in (lambda x: x, lambda x: ~x)]
    t0 = time.time()
    rows = run(jobs, n_jobs)
    agg: dict[tuple, dict] = {}
    for (rung, bound, snr, off, ok, err, _tim, _metric), job in zip(rows, jobs):
        key = (rung, bound, off, "mirrored" if job[4] < 0 else "single-sideband")
        a = agg.setdefault(key, {"n": 0, "decoded": 0, "est": []})
        a["n"] += 1
        a["decoded"] += ok
        a["est"].append(err + off)
    out = {}
    for key, a in agg.items():
        rung, bound, off, how = key
        out[f"r{rung}|{'off' if bound is None else f'{bound:g}'}|{off:+g}|{how}"] = {
            "n": a["n"], "decoded": a["decoded"],
            "cfo_est_median_hz": round(float(np.median(a["est"])), 3),
        }
    return {"profile": PROFILE, "fs": FS, "seeds": seeds, "trials": len(jobs),
            "wall_s": round(time.time() - t0, 1),
            "rows": {k: out[k] for k in sorted(out)}}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--leg", default="sweep",
                    choices=["sanity", "sweep", "bound", "artefact"])
    ap.add_argument("--rungs", default="4,7")
    ap.add_argument("--bounds", default="off,0.75",
                    help="comma list; 'off' = the pre-fix receiver, 'whole' = one segment")
    ap.add_argument("--offsets", default="",
                    help="comma list of dial offsets in Hz (default: the standard set)")
    ap.add_argument("--seeds", type=int, default=32)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    rungs = [int(r) for r in args.rungs.split(",")]
    bounds: list[float | None] = []
    for b in args.bounds.split(","):
        b = b.strip()
        bounds.append(None if b == "off" else (WHOLE_S if b == "whole" else float(b)))
    offsets = ([float(o) for o in args.offsets.split(",")] if args.offsets
               else list(OFFSETS_HZ))
    pre_sps = {r: build(r, None)._pre_fsk.sps for r in rungs}

    if args.leg == "sanity":
        res = leg_sanity(rungs, bounds, args.seeds, args.jobs, pre_sps)
    elif args.leg == "bound":
        res = leg_sweep(rungs, list(BOUNDS), offsets, args.seeds, args.jobs, pre_sps)
    elif args.leg == "artefact":
        res = leg_artefact(rungs, bounds, offsets, args.seeds, args.jobs, pre_sps)
    else:
        res = leg_sweep(rungs, bounds, offsets, args.seeds, args.jobs, pre_sps)

    res["leg"] = args.leg
    res["evidence_class"] = "passband-sim"
    text = json.dumps(res, indent=2, sort_keys=True)
    print(text)
    if args.out:
        Path(args.out).write_text(text)


if __name__ == "__main__":
    main()
