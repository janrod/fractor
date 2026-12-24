#!/usr/bin/env python3
"""How short can each robust rung's preamble be before ACQUISITION becomes the wall? (P11)

P6b names this as the next thing to measure and it is still unmeasured: *"its acquisition floor
vs `preamble_len`/`pre_baud` is unmeasured and is the next thing to measure."* P11 then
established the rule — **a preamble only has to acquire where its own payload still decodes**,
so size it to the rung's declared floor — and measured it on **rung 7's geometry alone**,
where L48 is a wash at every depth. It also found L48 **collapses** when carried to rungs
17 (0.062 → 0.231 at −17 dB) and 18 (0.044 → 0.575 at −20 dB). What nobody has measured is the
*acquisition* floor per rung per preamble length, which is what says how short each rung may go.

**Why this is now the ACK workstream's lever, not housekeeping.** Two independent measurements
landed on the same ceiling: IR-HARQ returns 35–67% of a retransmission rather than ~87–97%
because the preamble is unavoidable (`ir_harq_blocker_repriced_2026-09-24.md`), and **56% of
key-downs on the deep robust path are control**, each paying a whole 8.00 s preamble for a
96-bit acknowledgement (`ack_cost_robust_path_2026-09-24.md`). The preamble is the shared floor
under both.

**The method, and why the threshold is not the correlation peak.** `SplitBaudRxInfo.metric` is
an argmax over a correlation surface and always returns something, so it is calibrated per
(rung, preamble length) against a **noise-only** control at a 5% false-acquire rate before being
used — the same discipline as `run_acquire_vs_decode.py`. Acquiring and decoding are reported
separately, because the whole question is which of the two binds.

**Falsifier, written before the run:** if acquisition holds at every preamble length down to the
rung's own declared floor, then the preamble is not sized by acquisition at all on these rungs
and P11's shortening is free for them — in which case the only thing stopping it is the payload
measurement P11 already has.

Usage::

    python scripts/run_preamble_floor_sweep.py --rungs 4,5,6 --preambles 48,96,192
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from scipy.signal import hilbert  # noqa: E402

from channel_sim import get_profile  # noqa: E402
from channel_sim.watterson import WattersonChannel  # noqa: E402
from modem.split_baud import SplitBaudLink, rung_config  # noqa: E402

FALSE_ACQUIRE_RATE = 0.05

#: Message size per rung. 4/5/6 carry the 96-bit crawl DATA block; rungs 7/8/9 carry a
#: 972-bit payload. Measuring them all at 96 would report a rung-7 VARIANT rather than rung 7
#: -- its frame would come out at 4.16 s against the ladder's 25.56 s.
MSG_BITS = {4: 96, 5: 96, 6: 96, 7: 972, 8: 972, 9: 972}


def build(rung: int, preamble_len: int) -> SplitBaudLink:
    return SplitBaudLink(replace(rung_config(rung, message_len=MSG_BITS[rung]),
                                 preamble_len=preamble_len))


def through_channel(clean, profile: str | None, fs: float, rng):
    """Apply a Watterson profile, or nothing for AWGN.

    Through the ANALYTIC signal: a complex channel applied to a real passband waveform leaves
    an image that cancels the signal. Fourth occurrence of that bug in this repo.
    """
    if profile is None:
        return clean
    faded = WattersonChannel(get_profile(profile), fs=fs, rng=rng).apply(
        hilbert(np.asarray(clean, dtype=float)))
    return np.real(faded).astype(np.float32)


def calibrate(link: SplitBaudLink, dur_s: float, trials: int, rng) -> float:
    """Metric exceeded by only FALSE_ACQUIRE_RATE of noise-only receptions."""
    fs = float(link.cfg.fs)
    vals = []
    for _ in range(trials):
        noise = rng.normal(0.0, 0.05, int(fs * dur_s)).astype(np.float32)
        _bits, info = link.receive(noise)
        m = float(getattr(info, "metric", float("nan")))
        if np.isfinite(m):
            vals.append(m)
    return float(np.quantile(vals, 1.0 - FALSE_ACQUIRE_RATE)) if vals else float("inf")


def sweep(rung: int, preamble_len: int, snrs, trials: int, control: int, seed: int,
          profile: str | None = None) -> dict:
    link = build(rung, preamble_len)
    fs = float(link.cfg.fs)
    rng = np.random.default_rng((seed, _v4(rung), preamble_len))
    msg = rng.integers(0, 2, MSG_BITS[rung])
    clean = link.transmit(msg)
    airtime = clean.size / fs
    thr = calibrate(link, airtime, control, rng)

    rows = []
    for snr in snrs:
        acq = dec = 0
        for t in range(trials):
            r = np.random.default_rng((seed, _v4(rung), preamble_len, t, int(snr * 10) + 1000))
            p_tx = tx_power(clean)
            faded = through_channel(clean, profile, fs, r)
            rx, _s2 = add_snr4k_noise(faded, p_tx, snr, fs, r)
            bits, info = link.receive(np.asarray(rx, dtype=np.float32))
            m = float(getattr(info, "metric", float("nan")))
            if np.isfinite(m) and m >= thr:
                acq += 1
            if bits is not None and np.array_equal(np.asarray(bits)[:MSG_BITS[rung]], msg):
                dec += 1
        rows.append({"snr4k_db": snr, "p_acquire": acq / trials, "p_decode": dec / trials})
    return {"rung": rung, "preamble_len": preamble_len, "airtime_s": round(airtime, 2),
            "profile": profile or "awgn", "msg_bits": MSG_BITS[rung],
            "threshold": thr, "rows": rows}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--rungs", default="4,5,6")
    p.add_argument("--preambles", default="48,96,192")
    p.add_argument("--span", default="-6,-4,-2,0,2", help="dB offsets from each rung's floor")
    p.add_argument("--trials", type=int, default=32)
    p.add_argument("--control-trials", type=int, default=24)
    p.add_argument("--seed", type=int, default=20260924)
    p.add_argument("--profile", default=None,
                   help="Watterson profile; omit for AWGN. The ladder's floors are declared on "
                        "ccir_moderate, so an AWGN answer is the EASY channel and is not the "
                        "answer -- P11 measured L48's decode collapse on moderate, which AWGN "
                        "does not reproduce.")
    p.add_argument("--out", default="results/preamble_floor.json")
    args = p.parse_args(argv)

    from arq.rate_control import DEFAULT_LADDER
    rungs = [int(x) for x in args.rungs.split(",")]
    pres = [int(x) for x in args.preambles.split(",")]
    offs = [float(x) for x in args.span.split(",")]

    out = []
    for rung in rungs:
        floor = DEFAULT_LADDER[rung].snr_floor_db
        snrs = [floor + o for o in offs]
        print(f"\n=== rung {rung}  (declared floor {floor:+.1f} dB@4k, "
              f"{MSG_BITS[rung]}-bit block, {args.profile or 'AWGN'})")
        print(f"{'preamble':>9}{'airtime':>9}   " +
              "  ".join(f"{s:+6.1f}" for s in snrs) + "     (P_acquire / P_decode)")
        for pre in pres:
            rec = sweep(rung, pre, snrs, args.trials, args.control_trials, args.seed,
                        args.profile)
            out.append(rec)
            cells = "  ".join(f"{r['p_acquire']:.2f}/{r['p_decode']:.2f}" for r in rec["rows"])
            print(f"{'L%d' % pre:>9}{rec['airtime_s']:>8.2f}s   {cells}")
            at_floor = next((r for r in rec["rows"] if abs(r["snr4k_db"] - floor) < 1e-6), None)
            if at_floor:
                verdict = ("acquisition-limited" if at_floor["p_acquire"] < 0.9
                           else "payload-limited" if at_floor["p_decode"] < 0.9 else "clean")
                print(f"{'':>18}   at its own floor: {verdict}")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
    print(f"\nwrote {args.out}")
    print("A preamble only has to acquire where its rung's payload still decodes (P11).")
    return 0


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    raise SystemExit(main())
