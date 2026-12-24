#!/usr/bin/env python3
"""Extend the FER surface to the Doppler range real paths actually occupy.

**The gap this fills.** `arq/fer_surface.py` is measured on two channel classes,
`good` (0.1 Hz) and `moderate` (0.5 Hz). Above 0.5 Hz
`arq.rate_control._channel_for` returns `None` — correctly, because extrapolating
a fading curve past its measured range is a guess — and the controller abandons
the goodput criterion for the error-free rule. The practical consequence is a
hard ceiling: at any SNR above ~14 dB the pick is **r5, 2757 bps**, where on the
surface it would be r0 at 5554.

The sounding campaign measured how often that applies
(`docs/bench_results/sounding_campaign_2026-09-18.md`): **35% of usable captures
sat above 0.5 Hz**, median 0.239 Hz, p90 1.145, max 2.428. So roughly a third of
observed channel-time runs on the weaker criterion and that ceiling.

Whether the ceiling is protecting us or costing us is **unmeasured**. This
measures it, on the real fading rather than on an extrapolated Watterson:

    python3 scripts/run_measured_surface.py --blocks 300

**Reuse, deliberately.** The rung set, the link construction, the transmit-power
SNR convention and the per-block seeding all come from
`run_goodput_selection_campaign.py` unchanged — only the channel is swapped for
`channel_sim.measured.MeasuredFading`. That is what makes these numbers
comparable with the shipped surface instead of a parallel measurement with its
own conventions. The seeding is keyed on the SNR value and block index and NOT
on the rung, so every rung at an operating point sees identical noise: the
comparison between rungs is paired.

**What it cannot settle.** A measured carrier process is one tap, so this carries
fading and not delay spread — the `moderate` curve it is compared against was
measured on a two-path Watterson channel, and the difference is a confound that
no amount of blocks removes. The honest use is *within* this measurement: which
rung wins at a given SNR on a real fast-fading path. Reading an absolute FER here
against an absolute FER in `fer_surface.py` is comparing a one-tap channel with a
two-tap one.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from channel_sim.measured import (  # noqa: E402
    MeasuredMultipath,
    list_processes,
    load_process,
)
from run_goodput_selection_campaign import RUNGS, SYMBOL_RATE, build_qam_link  # noqa: E402


def build_channel(process_name: str, partner: str | None, delay_ms: float):
    """One measured tap, or two at a delay — the multipath the carrier cannot carry.

    A single captured process is flat: real fading, no delay spread. That favours
    the `lean` framing geometry, which trades equalizer capability for payload and
    has nothing to invert on a flat channel, so a one-tap result may overstate how
    well the lean rungs do. Pairing two captures at a CCIR-scale delay puts
    something back for the equalizer to work on.
    """
    a = load_process(process_name, SYMBOL_RATE, on_exhaust="wrap")
    if not partner:
        return a
    b = load_process(partner, SYMBOL_RATE, on_exhaust="wrap")
    return MeasuredMultipath([a, b], [0.0, delay_ms / 1000.0], SYMBOL_RATE)


def measure(rung, process_name: str, snr4k_db: float, n_blocks: int,
            seed_base: int = 0, partner: str | None = None,
            delay_ms: float = 0.0) -> tuple[float, float]:
    """FER of one rung at one SNR over one measured channel. Returns (fer, info_bps)."""
    link = build_qam_link(rung.config())
    code = link.code
    info_bps = code.k / link.frame_symbols() * SYMBOL_RATE
    fading = build_channel(process_name, partner, delay_ms)
    snr_key = int(round(snr4k_db * 10))
    errs = 0
    for b in range(n_blocks):
        rng = np.random.default_rng(seed_base + 100003 * snr_key + b)
        m = rng.integers(0, 2, code.k)
        stream, meta = link.modulate(m)
        p_tx = tx_power(stream)          # transmit-power convention (R3), as shipped
        faded = fading.apply(stream)
        y, s2 = add_snr4k_noise(faded, p_tx, snr4k_db, SYMBOL_RATE, rng)
        res = link.demodulate(y, meta, noise_var=s2, true_message=m)
        errs += int(np.any(res.message_bits != m))
    return errs / n_blocks, float(info_bps)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blocks", type=int, default=200)
    ap.add_argument("--grid", default="14,18,22,26",
                    help="SNR@4k points; the ceiling question lives at the top end")
    ap.add_argument("--rungs", default="lean-16qam-r34,lean-16qam-r35,lean-16qam-r12,"
                                       "safe-16qam-r12,safe-8psk-r12,safe-qpsk-r12",
                    help="the rungs the off-surface ceiling arbitrates between")
    ap.add_argument("--processes", default=None,
                    help="default: every stored process above 0.5 Hz, i.e. the ones "
                         "off the shipped surface")
    ap.add_argument("--partner", default=None,
                    help="a second stored process to use as a delayed ray, giving the "
                         "channel delay spread the carrier itself cannot carry")
    ap.add_argument("--delay-ms", type=float, default=2.0,
                    help="delay of the second ray (CCIR moderate is 2 ms)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default="results/measured_surface.json")
    args = ap.parse_args(argv)

    grid = [float(x) for x in args.grid.split(",")]
    want = {r.strip() for r in args.rungs.split(",")}
    rungs = [r for r in RUNGS if r.name in want]
    missing = want - {r.name for r in rungs}
    if missing:
        ap.error(f"unknown rungs {sorted(missing)}; see run_goodput_selection_campaign.RUNGS")

    procs = list_processes()
    if args.processes:
        names = [n.strip() for n in args.processes.split(",")]
        procs = [p for p in procs if p.name in names]
    else:
        procs = [p for p in procs if p.spread_hz > 0.5]
    if not procs:
        print("no stored process above 0.5 Hz — nothing off-surface to measure",
              file=sys.stderr)
        return 1

    print(f"{len(rungs)} rungs x {len(grid)} SNR x {len(procs)} measured processes, "
          f"{args.blocks} blocks each")
    print(f"processes: " + ", ".join(f"{p.name} ({p.spread_hz:.2f} Hz)" for p in procs))
    rows = []
    for proc in procs:
        mp = (f"  + {args.partner} delayed {args.delay_ms:g} ms"
              if args.partner else "  (ONE TAP — no delay spread)")
        print(f"\n== {proc.name}  fd={proc.spread_hz:.3f} Hz{mp}")
        header = "  " + f"{'rung':<18}" + "".join(f"{s:>9.0f} dB" for s in grid)
        print(header)
        for rung in rungs:
            fers, bps = [], 0.0
            for snr in grid:
                fer, bps = measure(rung, proc.name, snr, args.blocks, args.seed,
                                   partner=args.partner, delay_ms=args.delay_ms)
                fers.append(fer)
                rows.append({"process": proc.name, "spread_hz": proc.spread_hz,
                             "rung": rung.name, "snr4k_db": snr, "fer": fer,
                             "info_bps": bps, "blocks": args.blocks})
            # Expected delivered goodput is what the criterion actually ranks on.
            gp = [bps * (1 - f) for f in fers]
            print(f"  {rung.name:<18}" + "".join(f"{f:>12.3f}" for f in fers)
                  + f"   | goodput {' '.join(f'{g:.0f}' for g in gp)}")
            sys.stdout.flush()

        # The question the ceiling poses, answered per SNR.
        print("  best expected goodput at each SNR:")
        for gi, snr in enumerate(grid):
            here = [r for r in rows if r["process"] == proc.name and r["snr4k_db"] == snr]
            best = max(here, key=lambda r: r["info_bps"] * (1 - r["fer"]))
            ceil = next((r for r in here if r["rung"] == "safe-16qam-r12"), None)
            gain = (best["info_bps"] * (1 - best["fer"])
                    / max(ceil["info_bps"] * (1 - ceil["fer"]), 1e-9)) if ceil else float("nan")
            print(f"    {snr:>5.0f} dB: {best['rung']:<18} "
                  f"{best['info_bps'] * (1 - best['fer']):>6.0f} bps"
                  f"   vs the off-surface ceiling (safe-16qam-r12): {gain:.2f}x")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(
        {"evidence": ("sim (measured fading, two taps)" if args.partner
                      else "sim (measured fading, one tap)"),
         "partner": args.partner, "delay_ms": args.delay_ms if args.partner else 0.0,
         "blocks": args.blocks,
         "note": "FER on MEASURED fading above the shipped surface's 0.5 Hz ceiling. "
                 "Not directly comparable with fer_surface.py absolutes: that surface "
                 "was measured on a two-path Watterson channel and this is one tap.",
         "rows": rows}, indent=2))
    print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
