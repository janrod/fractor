#!/usr/bin/env python3
"""Does the Gaussian Doppler model flatter the modem? Measured path vs its twin.

`docs/bench_results/sounding_campaign_2026-09-18.md` found that real HF Doppler
spectra are **not** Gaussian — 4-8x a width-matched control, on every path — and
that the correlation which follows decays about 20% faster than the model
predicts at half a coherence time. `channel_sim` assumes Gaussian. Every
breakpoint curve, every goodput surface and the rate-control seed all rest on it.

So: run the same waveform through a **measured** fading process and through the
Watterson channel of the **same 2-sigma width**, and see whether the frame error
rate differs. Same speed, same power, different shape.

    python3 scripts/run_measured_vs_gaussian.py --blocks 400

**Paired, deliberately.** For a given frame index and Es/N0 both arms get the
identical message bits and the identical noise realisation, so the only
difference between them is the fading process. An unpaired comparison would need
far more blocks to see a fraction of a dB through the Monte-Carlo scatter.

**What it cannot say.** A measured carrier process is one tap, so this tests
fading shape and nothing about delay spread or equalizer span (PRD §3). The
modem configuration is `run_breakpoint_sweep.py`'s, so the numbers sit beside the
published curves rather than beneath a different receiver.

**Two fairness controls, both run before believing the first result.** A worse
frame error rate on the measured arm could come from something other than the
spectrum shape, and two candidates are checkable directly:

* *Interpolation density.* Both arms spline up from a low-rate grid, so a coarser
  grid on one side would penalise it. `watterson` holds 8.0 samples per 2-sigma
  width as an invariant; the stored processes carry 12-35 at the corpus's
  spreads. The measured arm is better resolved, so this asymmetry runs against
  the finding rather than producing it.
* *Fade depth.* Equal average power does not imply equal amplitude statistics,
  and deeper fades would hurt the modem regardless of spectrum shape. Measured
  against twin across the corpus: envelope cv 0.504-0.556 vs 0.502-0.550,
  P(depth < -10 dB) 0.086-0.116 vs 0.085-0.110, P(< -20 dB) 0.0079-0.0132 vs
  0.0099-0.0124 — overlapping throughout, and on one process the measured arm
  fades *less* deeply. The amplitude distributions are indistinguishable; what
  differs is the time structure, which is what the pairing exists to isolate.

**One realisation per process, deliberately stated.** Each process contributes a
single 400 s stretch of real fading, replayed identically at every Es/N0 point,
while the twin draws a fresh Gaussian realisation per point. That is not a bias —
the measured stretch *is* the channel — but it does mean a single process's gap
carries the luck of that stretch. The figure to quote is the median across
processes, each a different path and hour.

Outcome is informative either way. No difference retires the concern and
strengthens the published curves; a difference is a correction to results that
currently drive rate-control decisions. Either way the conclusion is a finding,
not a licence — changing a profile or a default on it is a separate gate.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channel_sim.awgn import tx_power  # noqa: E402
from channel_sim.measured import (  # noqa: E402
    gaussian_twin,
    list_processes,
    load_process,
)
from fec.bp_decoder import BPDecoder  # noqa: E402
from fec.interleaver import Interleaver  # noqa: E402
from fec.ldpc import LDPCCode  # noqa: E402
from modem.turbo_link import TurboLink, TurboLinkConfig  # noqa: E402

SYMBOL_RATE = 2400.0

# The receiver settings `run_breakpoint_sweep.py` uses for the `poor` profile
# (2 ms / 1 Hz). The corpus runs 0.7-2.05 Hz, so this is the matching row; both
# arms get it, which is what the comparison requires.
LINK_CFG = dict(n_taps=8, half_window=12, pilot_len=24, data_block=40)


def fer_curve(link, code, meta, grid, n_blocks, seed, gaussian: bool, fs: float):
    """FER against Es/N0 for one arm. The fading is rebuilt per Es/N0 point.

    The per-frame RNG is derived from ``(seed, frame index, Es/N0 index)`` and
    NOT from a stream, so the measured arm and the twin arm draw byte-identical
    messages and noise. Only the fading differs.

    **Why the fading restarts at every grid point.** The measured process is 400 s
    long and a whole sweep asks for more than that, so left running it would wrap
    and replay the same fades — while the Gaussian twin, being generated, never
    runs out. That asymmetry would hand the twin more independent fading than the
    path it is twinned to. Restarting both at each point keeps them comparable and
    makes each point repeatable; the cost is that the points are correlated with
    one another, which matters for the shape of a curve and not for the gap
    between two curves measured on the same fading.
    """
    out = []
    for gi, ebn0 in enumerate(grid):
        fading = (gaussian_twin(meta, fs, seed=seed + gi) if gaussian
                  else load_process(meta.name, fs, on_exhaust="wrap"))
        esn0 = code.rate * 10 ** (ebn0 / 10)
        frame_err = 0
        for bi in range(n_blocks):
            rng = np.random.default_rng([seed, gi, bi])
            m = rng.integers(0, 2, code.k)
            # NOT `meta`: that name holds the process metadata for the whole
            # sweep, and rebinding it here replaced it with the modem's frame
            # metadata from the second Es/N0 point onward. A one-point grid never
            # reached the second iteration, so the bug looked intermittent.
            stream, frame_meta = link.modulate(m)
            p_tx = tx_power(stream)                 # transmit-power convention (R3)
            faded = fading.apply(stream)
            s2 = p_tx / esn0
            y = faded + np.sqrt(s2 / 2) * (
                rng.standard_normal(len(stream)) + 1j * rng.standard_normal(len(stream)))
            res = link.demodulate(y, frame_meta, noise_var=s2, true_message=m)
            frame_err += int(np.any(res.message_bits != m))
        out.append(frame_err / n_blocks)
    return out


def db_gap_at(grid, a, b, target=0.1):
    """Es/N0 difference between two FER curves at ``target``, by interpolation.

    Returns ``None`` when either curve does not bracket the target — the honest
    answer when the grid was in the wrong place, rather than an extrapolation.
    """
    def crossing(curve):
        for i in range(len(curve) - 1):
            y0, y1 = curve[i], curve[i + 1]
            if (y0 - target) * (y1 - target) <= 0 and y0 != y1:
                t = (y0 - target) / (y0 - y1)
                return grid[i] + t * (grid[i + 1] - grid[i])
        return None
    ca, cb = crossing(a), crossing(b)
    if ca is None or cb is None:
        return None
    return ca - cb


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blocks", type=int, default=300)
    ap.add_argument("--grid", default="2,4,6,8,10,12")
    ap.add_argument("--processes", default=None,
                    help="comma-separated process names (default: the whole corpus)")
    ap.add_argument("--seed", type=int, default=20260919)
    ap.add_argument("--out", default="results/measured_vs_gaussian.json")
    args = ap.parse_args(argv)

    grid = [float(x) for x in args.grid.split(",")]
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)   # exactly run_breakpoint_sweep.py

    names = ([n.strip() for n in args.processes.split(",")] if args.processes
             else [m.name for m in list_processes()])
    rows = []
    print(f"{len(names)} processes, {args.blocks} blocks per point, grid {grid}")
    for name in names:
        meta = next(m for m in list_processes() if m.name == name)
        link = TurboLink(code, il, dec, TurboLinkConfig(preamble_len=200, n_turbo=8,
                                                        **LINK_CFG))
        fer_m = fer_curve(link, code, meta, grid, args.blocks, args.seed, False, SYMBOL_RATE)
        fer_g = fer_curve(link, code, meta, grid, args.blocks, args.seed, True, SYMBOL_RATE)
        gap = db_gap_at(grid, fer_m, fer_g)
        rows.append({"process": name, "spread_hz": meta.spread_hz,
                     "gaussian_ratio": meta.gaussian_ratio, "grid": grid,
                     "fer_measured": fer_m, "fer_gaussian": fer_g,
                     "db_gap_at_fer_0.1": gap})
        gs = "n/a" if gap is None else f"{gap:+.2f} dB"
        print(f"  {name:<24} fd={meta.spread_hz:5.3f} gauss x{meta.gaussian_ratio:.1f}")
        print(f"    measured FER {['%.3f' % v for v in fer_m]}")
        print(f"    gaussian FER {['%.3f' % v for v in fer_g]}")
        print(f"    gap at FER 0.1: {gs}  (positive = the measured path is WORSE)")
        sys.stdout.flush()

    gaps = [r["db_gap_at_fer_0.1"] for r in rows if r["db_gap_at_fer_0.1"] is not None]
    summary = {"n_processes": len(rows), "blocks": args.blocks,
               "median_db_gap": float(np.median(gaps)) if gaps else None,
               "gaps": gaps, "evidence": "sim",
               "note": "measured single-tap fading vs width-matched Gaussian twin; "
                       "paired messages and noise; run_breakpoint_sweep receiver config"}
    if gaps:
        print(f"\nmedian gap at FER 0.1: {np.median(gaps):+.2f} dB over {len(gaps)} "
              f"processes (positive = the Gaussian model is optimistic)")
    else:
        print("\nno curve bracketed FER 0.1 — move the grid")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
