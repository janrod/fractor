#!/usr/bin/env python3
"""Why do the 64-QAM rungs never close on fading — bad channel estimates, or fade outage?

Speed roadmap lever 3 (`docs/archive/project_tracker.md`), the one the roadmap calls genuine research.
The ladder tops out at 16-QAM because 64-QAM reaches FER = 0 at no SNR on a Watterson channel
(`docs/archive/capability_audit.md` §1: never error-free over a +7.8...+23.8 dB sweep, FER 0.25 at
+23.8 dB). That is a *symptom*. Two very different diseases produce it, and they have opposite
treatments, so the first job is to tell them apart rather than to start fixing:

**Estimation-limited.** The constellation is decodable but the receiver's channel estimate is
not accurate enough to open it. 64-QAM has nine amplitude levels and a minimum distance far
smaller than 16-QAM's, so gain and phase errors a coarser constellation shrugs off are fatal
here, and the lean geometry spends only ~11% of its symbols on pilots. If this is the disease,
the treatment is engineering: denser or better-placed pilots, smarter interpolation across a
fade, per-iteration re-estimation from decoder soft decisions. Costly, but tractable.

**Fundamental fade outage.** During a deep fade *no* estimate helps, because the signal is
simply not there. If this is the disease, better estimation buys nothing, and the treatment is
diversity in time: interleaving across fades, and Chase combining a retransmission with the
first copy's soft information (`fec.harq.ChaseCombiner`). Note where that leads — if 64-QAM
fails by outage rather than by decodability, then selecting on expected goodput and combining
repeats is not a workaround for lever 3, it *is* the answer to it, and the two levers are one.

The instrument is already in the equalizer: ``QAMTurboLink.demodulate(genie_data_syms=...)``
re-estimates the channel from the true transmitted symbols — perfect decisions — through the
same least-squares estimator the live receiver uses. That is the best any estimator built on
this pilot structure could do. The gap between it and the pilot-based receiver is the
estimation loss, and what remains under it is outage.

Read the output as a decomposition, not a score:

- data-aided closes, pilot-based does not  -> estimation-limited, and the gap in dB is the
  size of the prize for better estimation.
- both fail together                       -> outage; stop trying to estimate the fade away.
- both close                               -> the failure is elsewhere (framing, code rate,
  turbo schedule), and this diagnosis is pointing at the wrong thing.


SNR axis — INSTANTANEOUS, not a link curve (P1, engineering review 2026-09-05 R3)
--------------------------------------------------------------------------------
On the FADING rows the noise is scaled from the faded frame's own power, so every frame is
renormalised to its realisation and the flat-fading outage is divided out. That is
deliberate and correct for a **paired** diagnosis — the arms share frames and noise,
so the contrast between them is what the script reports — but it means the absolute
SNR on the axis is an instantaneous, post-fade figure. The `awgn` rows have no fade, so `faded is stream` there and the reference is already
the transmit power — the label applies to the fading rows only. It is **not** comparable to a
ladder floor or to any SNR@4k curve elsewhere in the repo, which are
transmit-power referenced (`channel_sim.awgn.tx_power`); the two differ by 7.6 dB at
FER 0.05 (rung 3, `good`, 2400 sps, N=200).

Usage:
    python scripts/run_csi_wall_diagnosis.py --blocks 64
    python scripts/run_csi_wall_diagnosis.py --blocks 128 --profiles good moderate
See docs/archive/project_tracker.md (speed roadmap lever 3), docs/archive/capability_audit.md §1.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
import time
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Pin each worker to one BLAS thread, BEFORE numpy is imported — inlined rather than
# imported from a helper precisely because it must run first, and an import that pulls in
# numpy on the way would be too late. These sweeps are embarrassingly parallel across
# processes, so NumPy's own threading inside each worker is pure contention: measured 4
# workers x 4 BLAS threads on 4 vCPUs (load 14), and pinning to 1 thread each made an
# identical workload **2.4x faster** back-to-back under the same background load. The effect
# grows with core count, so this matters more on a big machine, not less.
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

from channel_sim import get_profile
from channel_sim.watterson import WattersonChannel
from modem.turbo_qam import QAMTurboConfig, build_qam_link

SYMBOL_RATE = 2400.0
OFF_DB = 10 * np.log10(SYMBOL_RATE / 4000.0)

# The lean good-channel geometry, matching run_ceiling_fading_validation.py, so the only
# thing that differs between that measurement and this one is what the receiver knows.
LEAN = dict(preamble_len=60, pilot_len=12, data_block=96, n_taps=4, half_window=8, n_turbo=10)

# (label, constellation, code rate, n_kept). 16-QAM r1/2 is the control: it is in the ladder
# and does close, so it must show a small estimation gap. A control that misbehaves means the
# diagnosis is broken, not that the finding is interesting.
RUNGS = [
    ("16qam-r12 (control)", "16qam", "1/2", 1620),
    ("16qam-r34", "16qam", "3/4", None),
    ("64qam-r12", "64qam", "1/2", None),
    ("64qam-r23", "64qam", "2/3", None),
    ("64qam-r34", "64qam", "3/4", None),
]


def _run(task):
    """FER with pilot-based and with data-aided channel estimation, at one operating point.

    Both are measured on the *same* received waveform, block by block: identical data,
    identical fading realization, identical noise. Only what the receiver is allowed to know
    differs, so the difference between the two FERs is the estimation loss and nothing else.
    """
    label, cst, rate, n_kept, profile, snr4k_db, n_blocks, seed = task
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    link = build_qam_link(QAMTurboConfig(constellation=cst, code_rate=rate,
                                         n_kept=n_kept, **LEAN))
    code = link.code
    P = None if profile == "awgn" else get_profile(profile)
    esn0 = 10 ** ((snr4k_db - OFF_DB) / 10)
    err_pilot = err_genie = 0
    ber_pilot = ber_genie = 0.0
    for b in range(n_blocks):
        rng = np.random.default_rng(seed + 100003 * int(round(snr4k_db * 10)) + b)
        m = rng.integers(0, 2, code.k)
        stream, meta = link.modulate(m)
        faded = (np.asarray(stream, dtype=complex) if P is None
                 else WattersonChannel(P, fs=SYMBOL_RATE, rng=rng).apply(stream))
        s2 = float(np.mean(np.abs(faded) ** 2)) / esn0
        y = faded + np.sqrt(s2 / 2) * (rng.standard_normal(len(stream))
                                       + 1j * rng.standard_normal(len(stream)))
        r1 = link.demodulate(y, meta, noise_var=s2, true_message=m)
        err_pilot += int(np.any(r1.message_bits != m))
        ber_pilot += float(np.mean(r1.message_bits != m))
        true_syms = np.asarray(stream)[meta["data_pos"]]
        r2 = link.demodulate(y, meta, noise_var=s2, true_message=m,
                             genie_data_syms=true_syms)
        err_genie += int(np.any(r2.message_bits != m))
        ber_genie += float(np.mean(r2.message_bits != m))
    bps = code.k / link.frame_symbols() * SYMBOL_RATE
    return (label, profile, snr4k_db, bps, err_pilot / n_blocks, err_genie / n_blocks,
            ber_pilot / n_blocks, ber_genie / n_blocks)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blocks", type=int, default=64)
    ap.add_argument("--profiles", nargs="*", default=["good", "moderate"])
    ap.add_argument("--snr-grid", nargs="*", type=float,
                    default=[10, 14, 18, 22, 26, 30], help="SNR@4k, dB")
    ap.add_argument("--seed", type=int, default=20260826)
    ap.add_argument("--jobs", type=int, default=0)
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    args.outdir.mkdir(parents=True, exist_ok=True)

    tasks = [(lbl, c, r, nk, prof, snr, args.blocks, args.seed)
             for prof in args.profiles for lbl, c, r, nk in RUNGS
             for snr in args.snr_grid]
    jobs = args.jobs or mp.cpu_count()
    print(f"CSI wall diagnosis — {len(RUNGS)} rungs x {len(args.snr_grid)} SNR x "
          f"{len(args.profiles)} profiles, {args.blocks} blocks/point, {jobs} workers")
    print("pilot = the live receiver.  data-aided = channel re-estimated from the true "
          "symbols,\nthe best any estimator on this pilot structure could do. The gap is "
          "estimation loss;\nwhat survives under data-aided is fade outage.\n")

    t0 = time.time()
    got = {}
    with mp.Pool(jobs) as pool:
        for i, r in enumerate(pool.imap_unordered(_run, tasks, chunksize=1), 1):
            got[(r[1], r[0], r[2])] = r
            if i % 5 == 0 or i == len(tasks):
                el = time.time() - t0
                print(f"  {i}/{len(tasks)}  {el:5.0f}s elapsed  "
                      f"{el / i * (len(tasks) - i):5.0f}s left", flush=True)

    print("SNR axis: instantaneous (per-frame power normalisation on the FADING\n           rows; the awgn rows are already transmit-referenced) — not a link curve")
    out = {"blocks": args.blocks, "snr_grid": args.snr_grid,
           "evidence": "sim",
           # Per-frame power normalisation on the FADING rows only; the awgn rows
           # have no fade and are already transmit-referenced (P1 D-3).
           "snr_convention": "instantaneous", "points": {}}
    for prof in args.profiles:
        print(f"\n=== {prof} ===")
        head = "  ".join(f"{s:+5.0f}" for s in args.snr_grid)
        print(f"  {'rung':<20} {'bps':>5}  {'SNR@4k dB':<12} {head}")
        for lbl, *_ in RUNGS:
            rows = [got[(prof, lbl, s)] for s in args.snr_grid]
            bps = rows[0][3]
            for which, idx in (("FER pilot", 4), ("FER d-aided", 5),
                               ("BER pilot", 6), ("BER d-aided", 7)):
                cells = "  ".join(f"{r[idx]:5.3f}" for r in rows)
                print(f"  {lbl:<20} {bps:>5.0f}  {which:<12} {cells}")
            verdict = _verdict([r[4] for r in rows], [r[5] for r in rows],
                               [r[6] for r in rows], [r[7] for r in rows])
            print(f"  {'':<20} {'':>5}  {'->':<12} {verdict}\n")
            for snr, r in zip(args.snr_grid, rows):
                out["points"][f"{prof}/{lbl}/{snr:+.0f}"] = {
                    "bps": r[3], "fer_pilot": r[4], "fer_data_aided": r[5],
                    "ber_pilot": r[6], "ber_data_aided": r[7]}
        print()

    dst = args.outdir / "csi_wall_diagnosis.json"
    dst.write_text(json.dumps(out, indent=2, default=float))
    print(f"Summary written to {dst}")
    return 0


def _verdict(fer_p: list[float], fer_g: list[float],
             ber_p: list[float], ber_g: list[float]) -> str:
    """Name the disease, or refuse to.

    FER alone is not enough and an earlier version of this got it wrong. Where a rung is far
    above its waterfall every frame fails whether or not the receiver is handed perfect
    decisions, so both FERs read 1.00 and "perfect decisions do not help" looks true — while
    the underlying BER is in fact falling by a third. Saturated statistics carry no
    information about a mechanism, so the verdict falls back to BER wherever FER is pinned.
    """
    best_p, best_g = min(fer_p), min(fer_g)
    if best_p == 0.0:
        return "closes as shipped — not the wall"
    if best_g == 0.0:
        return ("ESTIMATION-LIMITED — data-aided closes, pilot-based does not; "
                "better channel estimation is the prize")
    if best_g < best_p - 0.05:
        return (f"PARTLY ESTIMATION-LIMITED — data-aided FER floor {best_g:.2f} vs pilot "
                f"{best_p:.2f}; perfect decisions help but do not close it")
    # FER saturated for both: ask BER whether perfect decisions were doing anything at all.
    bp, bg = min(ber_p), min(ber_g)
    if bp > 0.0 and bg < 0.7 * bp:
        return (f"ESTIMATION MATTERS BUT DOES NOT CLOSE IT — FER pinned for both, yet BER "
                f"{bp:.3f} -> {bg:.3f} on perfect decisions. Better estimation alone will "
                f"not open this rung; a BER floor this high says the turbo loop is not "
                f"converging, not that a fade is hiding the signal")
    if bp > 0.05:
        return (f"NOT CONVERGING — BER floor {bp:.3f} barely moves on perfect decisions. "
                f"Neither estimation nor diversity; the receiver is not working at this rung")
    return ("OUTAGE — perfect decisions do not help and BER is otherwise low; estimation is "
            "not the wall, time diversity is (interleaving, Chase combining)")


if __name__ == "__main__":
    raise SystemExit(main())
