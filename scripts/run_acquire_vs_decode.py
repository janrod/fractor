#!/usr/bin/env python3
"""Does a failing rung fail to ACQUIRE, or acquire and fail to DECODE?

A frame that never syncs and a frame that syncs and then fails FEC look identical in
every number this project currently collects: both are "no decode". They call for
opposite work. If acquisition is the wall, the preamble is the lever (P11). If the
payload is the wall, preamble work is wasted and should be abandoned.

Mercury ships exactly this split as a utility and used it to retire a whole workstream:
their DATAC17 acquires 100/100 at 5 dB under fading while decoding 23, so preamble
effort was correctly dropped. Their note is one this repo has learned twice —
*"the budget cannot answer this question; the split above can."*

**Why a correlation peak is not an acquisition, and what this does instead.**
``SplitBaudRxInfo.metric`` is an argmax over a correlation surface, so it always returns
something: on pure noise, rung 4 reports 0.61 and rung v4-9 reports 0.09. Reading that as
"acquired" would repeat this repo's own standing error — *the receiver is the gate, not
the correlator*. So the threshold is **calibrated per rung against a noise-only control**
at a chosen false-acquire rate, and only then applied. A rung's threshold is meaningless
borrowed from another rung, which is why they are never pooled.

The report is three numbers per (rung, SNR): **P(acquire)**, **P(decode)**, and
**P(decode | acquire)**. The third is the one that separates the two failure modes:

* ``P(acquire)`` low  -> acquisition is the wall. Preamble work pays.
* ``P(acquire)`` high, ``P(decode | acquire)`` low -> the payload is the wall. Preamble
  work is wasted; the code, the order or the rate is the lever.

Usage::

    python scripts/run_acquire_vs_decode.py --rungs 4,5,6,7 --trials 64
    python scripts/run_acquire_vs_decode.py --rungs v4-9 --snr -22,-20,-18,-16 --trials 128
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from active_sounding_plan import link_for  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402

#: False-acquire rate the per-rung threshold is calibrated to. One in twenty noise-only
#: trials may exceed it; anything stricter needs more control trials than this is worth.
FALSE_ACQUIRE_RATE = 0.05


def noise_threshold(link, fs: float, dur_s: float, trials: int, rng) -> tuple[float, list]:
    """Calibrate this rung's acquisition metric against noise alone.

    Returns the metric value exceeded by only ``FALSE_ACQUIRE_RATE`` of noise-only
    receptions, plus the raw control metrics so the separation can be reported.
    """
    metrics = []
    for _ in range(trials):
        noise = rng.normal(0.0, 0.05, int(fs * dur_s)).astype(np.float32)
        _got, info = link.receive_burst(noise, 1)
        metrics.append(float(getattr(info, "metric", float("nan"))))
    finite = [m for m in metrics if np.isfinite(m)]
    if not finite:
        return float("inf"), metrics
    return float(np.quantile(finite, 1.0 - FALSE_ACQUIRE_RATE)), metrics


def sweep_rung(rung, snrs, trials, control_trials, seed) -> dict:
    import run_active_sounding as ras

    rng = np.random.default_rng((seed, abs(hash(str(rung))) & 0xFFFF))
    link = link_for(rung)
    fs = float(link.fs)
    msg = ras.frame_bits(rung, link.k, 0)
    clean = ras.render_repeats(link, [msg])
    dur_s = clean.size / fs

    thr, control = noise_threshold(link, fs, dur_s, control_trials, rng)
    rows = []
    for snr in snrs:
        acq = dec = 0
        metrics = []
        for t in range(trials):
            # `tx_power` and the positional `p_tx` are the project's transmit-power
            # convention (channel_sim.awgn R3): the noise is scaled from the PRE-fade
            # power, never from the received waveform's. AWGN only here -- this asks
            # where acquisition breaks, and adding fading would confound that with the
            # outage the ladder already measures elsewhere.
            rx, _s2 = add_snr4k_noise(
                clean, tx_power(clean), snr, fs,
                np.random.default_rng((seed, t, int(snr * 10) + 1000)))
            got, info = link.receive_burst(rx, 1)
            metric = float(getattr(info, "metric", float("nan")))
            metrics.append(metric)
            if np.isfinite(metric) and metric >= thr:
                acq += 1
            bits = (np.asarray(got[0].bits)[: link.k]
                    if (got and got[0].bits is not None) else None)
            if bits is not None and np.array_equal(bits, msg):
                dec += 1
        # The metric distribution is reported alongside the rate, because a P(acquire)
        # computed from a threshold that barely clears the noise floor is a weak claim.
        # separation = (median signal metric - median noise metric), in metric units;
        # if it is near zero the acquisition column should not be believed whatever
        # P(acquire) says.
        finite = [m for m in metrics if np.isfinite(m)]
        rows.append({"snr4k_db": snr, "trials": trials,
                     "acquired": acq, "decoded": dec,
                     "p_acquire": acq / trials, "p_decode": dec / trials,
                     "p_decode_given_acquire": (dec / acq) if acq else None,
                     "metric_median": float(np.median(finite)) if finite else None,
                     "metric_min": float(np.min(finite)) if finite else None,
                     "metric_max": float(np.max(finite)) if finite else None})
    return {
        "rung": rung,
        "airtime_s": round(dur_s, 3),
        "threshold": thr,
        "control_trials": control_trials,
        "control_median": float(np.median([m for m in control if np.isfinite(m)]))
        if any(np.isfinite(m) for m in control) else None,
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--rungs", default="4,5,6,7")
    p.add_argument("--snr", default=None,
                   help="comma-separated SNR@4k points (default: each rung's floor -6..+4)")
    p.add_argument("--trials", type=int, default=48)
    p.add_argument("--control-trials", type=int, default=40)
    p.add_argument("--seed", type=int, default=20260923)
    p.add_argument("--out", default="results/acquire_vs_decode.json")
    args = p.parse_args(argv)

    from arq.rate_control import DEFAULT_LADDER

    rungs = []
    for tok in args.rungs.split(","):
        tok = tok.strip()
        if tok:
            rungs.append(int(tok) if tok.lstrip("-").isdigit() else tok)

    out = []
    for rung in rungs:
        if args.snr:
            snrs = [float(x) for x in args.snr.split(",")]
        else:
            floor = getattr(DEFAULT_LADDER[rung], "snr_floor_db", -11.0) \
                if isinstance(rung, int) and rung < len(DEFAULT_LADDER) else -11.0
            snrs = [floor + d for d in (-6.0, -4.0, -2.0, 0.0, 2.0, 4.0)]
        rec = sweep_rung(rung, snrs, args.trials, args.control_trials, args.seed)
        out.append(rec)

        print(f"\n=== rung {rung}   airtime {rec['airtime_s']}s   "
              f"acquire threshold {rec['threshold']:.3f} "
              f"(noise median {rec['control_median']:.3f}, "
              f"{int(FALSE_ACQUIRE_RATE*100)}% false-acquire)")
        print(f"{'SNR@4k':>8}{'P(acq)':>9}{'P(dec)':>9}{'P(dec|acq)':>12}"
              f"{'metric':>9}{'sep':>7}   verdict")
        for r in rec["rows"]:
            pda = r["p_decode_given_acquire"]
            pda_s = f"{pda:.2f}" if pda is not None else "  --"
            if r["p_acquire"] < 0.5:
                verdict = "acquisition-limited"
            elif pda is not None and pda < 0.5:
                verdict = "payload-limited"
            elif r["p_decode"] >= 0.9:
                verdict = "clean"
            else:
                verdict = "mixed"
            med = r.get("metric_median")
            sep = (med - rec["control_median"]) if (med is not None
                   and rec["control_median"] is not None) else None
            if sep is not None and sep < 0.02 and r["p_acquire"] > 0.5:
                verdict += " (metric barely separates -- acquisition column unreliable)"
            print(f"{r['snr4k_db']:>8.1f}{r['p_acquire']:>9.2f}{r['p_decode']:>9.2f}"
                  f"{pda_s:>12}{med if med is None else round(med,3):>9}"
                  f"{sep if sep is None else round(sep,3):>7}   {verdict}")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
    print(f"\nwrote {args.out}")
    print("\nP(acquire) low -> the preamble is the lever (P11). P(acquire) high with "
          "P(decode|acquire) low -> preamble work is wasted; the payload is the wall.")
    return 0


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    raise SystemExit(main())
