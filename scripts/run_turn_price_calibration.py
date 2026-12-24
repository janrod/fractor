#!/usr/bin/env python3
"""BACKLOG C-turn: does the selector's goodput price rank rungs the way whole sessions do? (`sim`)

The goodput selector prices each coherent rung with `RateController.goodput_bps` (the cost model's
turn: burst airtime, preambles, turnarounds, the acknowledgement, a (1 - FER)**k survival charge).
Two pricings that leaned harder on that turn model both selected worse in sessions (C-burst, the
payload oracle; `prd_payload_aware_selection_2026-10-11.md` §5), so the hypothesis is that it
mis-models retries (it ignores Chase, among others). This measures it directly: each rung flown ALONE
(protosim `rungs=(r,)`) on `moderate` with a known 0.5 Hz Doppler, faithful channel
(`fer_source = "chain"`), burst 16, 20 kB, against its price at the same SNR.

Goodput is compared in wire bits (the price's unit), not protosim's original-byte goodput.

Falsifier, written 2026-10-12 before the run: if flying the price's argmax rung loses < 5% of the
best measured rung's goodput at every SNR, the turn price is good enough for selection and C-turn
closes; otherwise the SNRs and rungs where it loses are the calibration target.

    JOBS=11 python scripts/run_turn_price_calibration.py out.json
    CHAN=good DOP=0.1 RUNGS=8,23,3,0 SNRS=1,2,...,22 ... out.json     # the second channel class
    PAYLOAD=3000 ... out.json                                          # a short transfer
    ACK=protocol ... out.json                                          # the station's detected ACK

Records: `turn_price_calibration_2026-10-12.md`, `turn_price_validation_2026-10-12.md`.
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json, statistics as st, sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
RUNGS = tuple(int(x) for x in os.environ.get("RUNGS", "3,13,2,11,12").split(","))
SNRS = tuple(float(s) for s in os.environ.get("SNRS", ",".join(map(str, range(1, 15)))).split(","))
SEEDS = range(1, 5)


def one(args):
    rung, snr, seed = args
    import arq.protosim as ps
    sc = replace(ps.Scenario.static(f"pin{rung}{snr:+.0f}", snr, payload_bytes=int(os.environ.get("PAYLOAD", "20000"))),
                 surface_channel=os.environ.get("CHAN", "moderate"), doppler=float(os.environ.get("DOP", "0.5")), fer_source="chain", max_burst=16, ack_model=os.environ.get("ACK", "frame"),
                 rungs=(rung,), max_virtual_s=3600.0)
    r = ps.run_one(sc, seed)
    # The price is in WIRE bits; protosim's `goodput_bps` counts original bytes, and the 20 kB
    # payload compresses ~4x. Wire goodput = goodput x wire bytes delivered / bytes delivered.
    g = float(r["goodput_bps"] or 0.0)
    wire = g * r["wire_delivered_bytes"] / r["delivered_bytes"] if r["delivered_bytes"] else 0.0
    return {"rung": rung, "snr": snr, "seed": seed, "goodput_bps": wire, "goodput_original_bps": g,
            "complete": r["delivery_complete"]}


def price(rung, snr):
    from arq.rate_control import DEFAULT_LADDER, RateController, expected_fer
    ctl = RateController(criterion="goodput")
    if hasattr(ctl, "burst_frames"):
        ctl.burst_frames = 16
    p = DEFAULT_LADDER[rung]
    ch = os.environ.get("CHAN", "moderate"); return ctl.goodput_bps(p, snr, ch), ctl._fer(p, snr, ch)


def main():
    jobs = [(r, s, sd) for r in RUNGS for s in SNRS for sd in SEEDS]
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    meas = {}
    for x in rows:
        meas.setdefault((x["rung"], x["snr"]), []).append(x["goodput_bps"] or 0.0)
    meas = {k: st.median(v) for k, v in meas.items()}
    worst = []
    print(f"{'SNR':>5} " + " ".join(f"{'r' + str(r) + ' meas/price':>18}" for r in RUNGS) + "   price-pick  best   loss")
    for s in SNRS:
        pr = {r: price(r, s) for r in RUNGS}
        cells = []
        for r in RUNGS:
            g, fer = pr[r]
            cells.append(f"{meas[(r, s)]:7.0f}/{g:6.0f} f{(fer if fer is not None else float('nan')):.2f}")
        pick = max(RUNGS, key=lambda r: pr[r][0])
        best = max(RUNGS, key=lambda r: meas[(r, s)])
        loss = 1.0 - meas[(pick, s)] / meas[(best, s)] if meas[(best, s)] > 0 else 0.0
        worst.append((loss, s, pick, best))
        print(f"{s:5.0f} " + " ".join(f"{c:>18}" for c in cells) + f"   r{pick:<9} r{best:<4} {loss:6.1%}")
    bad = [w for w in worst if w[0] >= 0.05]
    print("\nprice argmax loses >= 5% at:", ", ".join(f"{s:+.0f} dB (picks r{p}, best r{b}, -{l:.0%})" for l, s, p, b in bad) or "none")


if __name__ == "__main__":
    main()
