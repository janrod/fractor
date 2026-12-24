#!/usr/bin/env python3
"""Does the M-ary lever that built rung 7 also work at the ladder's DEEP end?

Why this exists
---------------
The mid-ladder rung was built by raising the split-baud payload's FSK **order** — `payload_m`
— and nothing else (`run_mary_order_sweep.py`, P8). Held at one rate and one key-down, m=32
bought +1.01 dB over m=8 and put **56.51 bps at −11.0 dB@4k**, which is rung 4's own floor
at 3.7× the rate.

That re-point did something the rate table hides. Efficiency, as Eb/N0 at the rung's declared
floor:

    rung 4   15.38 bps  −11 dB   13.15 dB        the crawl family
    rung 5    5.13 bps  −17 dB   11.92 dB
    rung 6    2.56 bps  −20 dB   11.94 dB
    rung 7   56.51 bps  −11 dB    7.50 dB   <-- after the m=32 re-point (was 8.49 at m=8)
    rung  3  669.40 bps    0 dB    7.76 dB        the coherent family
    FST4                            ~4.2 dB        the published reference (P9)

**Rung 7 left the crawl family's efficiency class and joined the coherent one.** Rungs
16/17/18 still pay 11.9–13.2 dB Eb/N0 while flying a non-coherent waveform, which is exactly
the anomaly WS-P P10 names as "the crawl family's real problem".

The prediction this script tests
--------------------------------
If a deep rung can reach rung 7's 7.50 dB Eb/N0, then at a FIXED floor it carries

    rung 5:  5.13 bps -> 14.19 bps  (2.8x)   at −17 dB@4k
    rung 6:  2.56 bps ->  7.11 bps  (2.8x)   at −20 dB@4k

The same arithmetic applied to rung 4 predicts 56.50 bps, and rung 7 measures **56.51** —
so the Eb/N0 framing already predicted one outcome to three digits. That is the reason to
take it seriously here, and also the reason to be suspicious: one confirmation is not a law.

What is swept, and what is held
-------------------------------
**Rate and key-down are held; only the order varies.** Every arm carries `message_len` 486 at
~13.9 bps in ~43.2 s, so an arm-to-arm floor difference is an *order* difference and nothing
else. The symbol rate falls as the order rises to keep the rate fixed, which is what makes
the high orders geometrically possible at all:

    m     sps   baud    top tone
    2      96  41.67     341.7 Hz
    ...
    256   752   5.32    1659.6 Hz

**m=64 and above are available here and were not in P8.** That sweep needed fs=8000 for m=64
because its 57-baud payload put 64 tones past Nyquist. Nyquist was never an order limit — it
is a *baud* limit, and a deep rung is slow. Everything to m=256 fits inside fs=4000.

Legs, in the order CLAUDE.md requires
-------------------------------------
1. ``geometry`` — rate, airtime, tone span and comb orthogonality per arm. No decoding.
2. ``sanity``  — every arm at +10 dB@4k must reach FER 0.000 **before any other number is
   read**. A harness that has not decoded a known-good input has printed FER 1.000 across a
   whole sweep twice in this repo.
3. ``sweep``   — paired seeds across arms: the seed index fixes both the message and the
   fade, so arm A and arm B at the same (snr, seed) see the same channel.

Usage::

    python scripts/run_deep_mary_rungs.py --leg geometry
    python scripts/run_deep_mary_rungs.py --leg sanity --seeds 32 --jobs 6
    python scripts/run_deep_mary_rungs.py --leg sweep --seeds 64 --jobs 6

Evidence class: ``passband-sim``.
"""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arq.rate_control import DEFAULT_LADDER  # noqa: E402

from run_mary_order_sweep import (  # noqa: E402
    Arm, GATE_FER, aggregate, build, floor_of, run_points,
)

#: Held across every arm: the block, and therefore the rate and the key-down.
MESSAGE_LEN = 486

#: (order, samples-per-symbol). `sps` is chosen so every arm lands at ~13.9 bps — the rate
#: the Eb/N0 argument says a −17 dB rung needs if it reaches rung 7's efficiency.
#: baud = fs/sps, and the payload carries log2(m) bits per symbol at code rate 1/3, so
#: sps ~= fs * log2(m) / (3 * rate).
DEEP_ARMS: tuple[Arm, ...] = (
    Arm("m2", 2, 96, fs=4000.0, message_len=MESSAGE_LEN),
    Arm("m4", 4, 192, fs=4000.0, message_len=MESSAGE_LEN),
    Arm("m8", 8, 288, fs=4000.0, message_len=MESSAGE_LEN),
    Arm("m16", 16, 376, fs=4000.0, message_len=MESSAGE_LEN),
    Arm("m32", 32, 470, fs=4000.0, message_len=MESSAGE_LEN),
    Arm("m64", 64, 564, fs=4000.0, message_len=MESSAGE_LEN),
    Arm("m128", 128, 658, fs=4000.0, message_len=MESSAGE_LEN),
    Arm("m256", 256, 752, fs=4000.0, message_len=MESSAGE_LEN),
)

#: The rung-6 depth. Same idea one rate down: the Eb/N0 argument says a -20 dB rung at this
#: family's ~7.5 dB efficiency carries ~7.1 bps where rung 6 carries 2.56. `message_len` is
#: halved so the key-down stays inside the 64 s robust cap (`arq.phy.MAX_ROBUST_FRAME_AIRTIME_S`)
#: -- at 7 bps a 486-bit block would key for 77 s.
#: Rate is fs*log2(m)/(3*sps) and does not depend on the block, so only `sps` sets it.
MESSAGE_LEN_DEEP20 = 243
DEEP20_ARMS: tuple[Arm, ...] = (
    Arm("d20-m2", 2, 190, fs=4000.0, message_len=MESSAGE_LEN_DEEP20),
    Arm("d20-m8", 8, 571, fs=4000.0, message_len=MESSAGE_LEN_DEEP20),
    Arm("d20-m16", 16, 762, fs=4000.0, message_len=MESSAGE_LEN_DEEP20),
    Arm("d20-m32", 32, 952, fs=4000.0, message_len=MESSAGE_LEN_DEEP20),
    Arm("d20-m64", 64, 1143, fs=4000.0, message_len=MESSAGE_LEN_DEEP20),
)

#: The rung-6 depth, priced at the efficiency actually MEASURED rather than the one hoped
#: for. `--family 20` fell 2 dB short of -20 dB at 9.71 dB Eb/N0 instead of the -17 family's
#: 7.57, so the constant-efficiency prediction (7.11 bps) is falsified; extrapolating the
#: measured 9.71 dB puts a -20 dB arm near 4.3 bps. These arms test that.
#: `message_len` 192 keeps the key-down near 53 s, inside the 64 s robust cap.
#: m is capped at 16 here: `--family 20` showed m=32 losing a dB and m=64 failing outright as
#: the baud fell toward the channel's Doppler spread, and these arms are slower still.
MESSAGE_LEN_DEEP20B = 192
DEEP20B_ARMS: tuple[Arm, ...] = (
    Arm("d20b-m2", 2, 310, fs=4000.0, message_len=MESSAGE_LEN_DEEP20B),
    Arm("d20b-m4", 4, 620, fs=4000.0, message_len=MESSAGE_LEN_DEEP20B),
    Arm("d20b-m8", 8, 930, fs=4000.0, message_len=MESSAGE_LEN_DEEP20B),
    Arm("d20b-m16", 16, 1240, fs=4000.0, message_len=MESSAGE_LEN_DEEP20B),
)

#: The MID-LADDER hole, which the shape table says is the biggest remaining gap: 669 bps at
#: +2 dB@4k falls to rung 7's 57 at 0, a 25x drop across two dB, and VARA delivers 180-600
#: through that decade. The Eb/N0 argument runs the other way here — a 7.5 dB family carries
#: 449 bps at -2 dB and 225 at -5 — and unlike the deep end it asks for SHORTER symbols,
#: which is the direction that worked. The comb still fits: 200 bps at m=8 spans 1400 Hz
#: against the coherent family's 2648.
#: Rates differ across these arms by design, so compare Eb/N0, never the floors.
MID_ARMS: tuple[Arm, ...] = (
    Arm("mid-100-m8", 8, 40, fs=4000.0, message_len=972),
    Arm("mid-100-m16", 16, 53, fs=4000.0, message_len=972),
    Arm("mid-200-m4", 4, 13, fs=4000.0, message_len=972),
    Arm("mid-200-m8", 8, 20, fs=4000.0, message_len=972),
)

#: Dropped before measuring, by the geometry leg's own Nyquist check: `mid-200-m16` puts its
#: top tone at 2667 Hz and `mid-400-m4` at 2286, against fs/2 = 2000. The span arithmetic
#: alone said both fit the 2648 Hz band — it forgot that the comb starts at f0 ~300 Hz, so
#: the usable span at fs=4000 is ~1700 Hz and not 2648. Raising fs is a real option for these
#: rates (P8 used fs=8000 for m=64) and is not taken here.

#: Arms by depth family: "17" targets rung 5's -17 dB, "20" and "20b" rung 6's -20 dB,
#: "mid" the -2...-8 dB hole between rung 3 and rung 7.
FAMILIES: dict[str, tuple[Arm, ...]] = {
    "17": DEEP_ARMS, "20": DEEP20_ARMS, "20b": DEEP20B_ARMS, "mid": MID_ARMS,
}

PROFILE = "ccir_moderate"
SANITY_SNR_DB = 10.0
DEFAULT_SNRS = [-12.0, -14.0, -15.0, -16.0, -17.0, -18.0, -19.0, -20.0, -21.0, -22.0]


def arms_for(keys: list[str] | None, family: str = "17") -> list[Arm]:
    pool = FAMILIES[family]
    if not keys:
        return list(pool)
    by_key = {a.key: a for a in pool}
    missing = [k for k in keys if k not in by_key]
    if missing:
        raise SystemExit(f"unknown arm(s) {missing}; have {sorted(by_key)}")
    return [by_key[k] for k in keys]


def ebn0_db(info_bps: float, snr4k_db: float) -> float:
    """Eb/N0 of a rung at an SNR referenced to noise in 4 kHz."""
    return snr4k_db + 10.0 * math.log10(4000.0 / info_bps)


def leg_geometry(arms: list[Arm]) -> dict:
    """Rate, airtime, tone span and comb orthogonality. Nothing is decoded here."""
    rows = []
    for a in arms:
        link = build(a)
        top = a.f0 + a.spacing * (a.payload_m - 1)
        # Orthogonality of the payload comb over one symbol, as the sweep's own check does.
        t = np.arange(link.fsk.sps) / a.fs
        tones = np.exp(2j * np.pi * np.outer(
            a.f0 + a.spacing * np.arange(a.payload_m), t))
        gram = np.abs(tones @ tones.conj().T) / link.fsk.sps
        off = float(np.abs(gram - np.eye(a.payload_m)).max())
        rows.append({
            "key": a.key, "payload_m": a.payload_m, "sps": a.payload_sps,
            "baud": round(a.baud, 4), "spacing_hz": round(a.spacing, 4),
            "f0_hz": round(a.f0, 3), "top_tone_hz": round(top, 1),
            "info_bps": round(link.info_bps, 3),
            "airtime_s": round(link.total_airtime_s, 3),
            "max_offdiag": round(off, 6),
            "fits_nyquist": bool(top < a.fs / 2.0),
        })
    return {"leg": "geometry", "profile": PROFILE, "message_len": MESSAGE_LEN, "arms": rows}


def leg_sanity(arms: list[Arm], seeds: int, n_jobs: int) -> dict:
    """Every arm must decode a known-good input before any other number is read."""
    jobs = [(a, SANITY_SNR_DB, s) for a in arms for s in range(seeds)]
    agg = aggregate(run_points(jobs, n_jobs))
    rows = {}
    for a in arms:
        fer = agg[(a.key, SANITY_SNR_DB)]["fer"]
        rows[a.key] = round(fer, 4)
    bad = {k: v for k, v in rows.items() if v > 0.0}
    return {"leg": "sanity", "snr4k_db": SANITY_SNR_DB, "seeds": seeds,
            "fer": rows, "pass": not bad, "failed_arms": bad}


def leg_sweep(arms: list[Arm], snrs: list[float], seeds: int, n_jobs: int) -> dict:
    """Floor of each arm at the ladder's FER gate, on paired seeds."""
    jobs = [(a, snr, s) for a in arms for snr in snrs for s in range(seeds)]
    agg = aggregate(run_points(jobs, n_jobs))

    out = []
    for a in arms:
        link = build(a)
        curve = {snr: agg[(a.key, snr)]["fer"] for snr in snrs}
        floor = floor_of(curve, fer_max=GATE_FER)
        row = {
            "key": a.key, "payload_m": a.payload_m,
            "info_bps": round(link.info_bps, 3),
            "airtime_s": round(link.total_airtime_s, 3),
            "fer": {f"{s:+.1f}": round(curve[s], 4) for s in snrs},
            "floor_db": None if not np.isfinite(floor) else round(float(floor), 2),
        }
        row["ebn0_db"] = (None if row["floor_db"] is None
                          else round(ebn0_db(link.info_bps, row["floor_db"]), 2))
        out.append(row)
    return {"leg": "sweep", "profile": PROFILE, "seeds": seeds, "gate_fer": GATE_FER,
            "snrs": snrs, "arms": out}


def report(res: dict) -> None:
    leg = res["leg"]
    if leg == "geometry":
        print(f"{'arm':>6} {'m':>4} {'baud':>7} {'bps':>7} {'airtime':>8} "
              f"{'top tone':>9} {'orth err':>9}  nyquist")
        for r in res["arms"]:
            print(f"{r['key']:>6} {r['payload_m']:>4} {r['baud']:>7.2f} "
                  f"{r['info_bps']:>7.2f} {r['airtime_s']:>8.2f} {r['top_tone_hz']:>9.1f} "
                  f"{r['max_offdiag']:>9.2e}  {'yes' if r['fits_nyquist'] else 'NO'}")
        return
    if leg == "sanity":
        print(f"sanity at +{res['snr4k_db']:.0f} dB@4k, {res['seeds']} seeds: "
              f"{'PASS' if res['pass'] else 'FAIL'}")
        for k, v in res["fer"].items():
            print(f"  {k:>6}  FER {v:.4f}")
        if not res["pass"]:
            print(f"  !! arms above FER 0 at +10 dB: {res['failed_arms']} — "
                  f"read no other number from this harness until that is understood")
        return
    print(f"deep M-ary, {res['profile']}, {res['seeds']} paired seeds, "
          f"gate FER <= {res['gate_fer']}\n")
    print(f"{'arm':>6} {'m':>4} {'bps':>7} {'airtime':>8} {'floor':>7} {'Eb/N0':>7}")
    for r in res["arms"]:
        fl = "  none" if r["floor_db"] is None else f"{r['floor_db']:+6.1f}"
        eb = "     -" if r["ebn0_db"] is None else f"{r['ebn0_db']:6.2f}"
        print(f"{r['key']:>6} {r['payload_m']:>4} {r['info_bps']:>7.2f} "
              f"{r['airtime_s']:>8.2f} {fl:>7} {eb:>7}")
    print()
    r17, r18 = DEFAULT_LADDER[5], DEFAULT_LADDER[6]
    print(f"  for reference, the rungs this would replace:")
    for i, p in ((17, r17), (18, r18)):
        print(f"    rung {i}: {p.info_bps:6.2f} bps at {p.snr_floor_db:+.0f} dB "
              f"(Eb/N0 {ebn0_db(p.info_bps, p.snr_floor_db):5.2f} dB)")
    best = [r for r in res["arms"] if r["floor_db"] is not None]
    if best:
        b = min(best, key=lambda r: r["floor_db"])
        print(f"\n  deepest arm {b['key']}: {b['info_bps']:.2f} bps at "
              f"{b['floor_db']:+.1f} dB — {b['info_bps'] / r17.info_bps:.1f}x rung 5's rate")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--leg", choices=["geometry", "sanity", "sweep"], default="geometry")
    ap.add_argument("--arm", action="append")
    ap.add_argument("--family", choices=sorted(FAMILIES), default="17",
                    help="depth target: 17 = rung 5's -17 dB, 20 = rung 6's -20 dB")
    ap.add_argument("--seeds", type=int, default=32)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--snrs", type=float, nargs="+", default=DEFAULT_SNRS)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)

    arms = arms_for(args.arm, args.family)
    if args.leg == "geometry":
        res = leg_geometry(arms)
    elif args.leg == "sanity":
        res = leg_sanity(arms, args.seeds, args.jobs)
    else:
        res = leg_sweep(arms, sorted(args.snrs, reverse=True), args.seeds, args.jobs)

    report(res)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, indent=2))
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
