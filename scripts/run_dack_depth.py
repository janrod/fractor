#!/usr/bin/env python3
"""Does the detected ACK work at depth in the station's own configuration? `passband-sim`.

The station keys its acknowledgements as detected ACKs by default (`--detected-ack`, on since
2026-09-30): a known chip sequence sized from the route rung's floor (`modem.detected_ack`,
design points to -20 dB@4k). It was proven on the bench at strong SNR. On 2026-10-17 a robust-only
(4 kHz) simulator ladder showed it is never heard there (0 of 36), a configuration the station cannot
build; whether it is heard in the station's real full-ladder (48 kHz) sessions at -11...-20 dB has
never been measured, and protosim prices it from the route rung's FER, which is optimistic there.

This runs `run_crawl_fidelity_e2e.one`'s full-ladder session (the deployable's ladder, robust control
advertised and latched after the coherent CONNECTs fail, the streaming receiver with the crawl detector,
real audio through `RadioChannel`), 60 B, with the acknowledgement forced to the coded frame or the
detected ACK, paired by seed.

Reading rule, written 2026-10-17 before the run:
* the detected ACK holds at an SNR if the detected arm completes (bit-exact, both done) on every seed
  the coded arm completes, and at least 90% of the detected ACKs keyed there are detected;
* if it completes fewer, or fewer than 50% of its keyed ACKs are detected, at any SNR where the coded
  arm completes, the shipped default is losing there: the record goes to the owner with the numbers.

Instrument amendment, before the second run: the first run (60 B) keyed no detected ACK at any SNR — 60 B
fits one 110-byte frame on the deep data rungs, so a session has one acknowledgement and the first is
always a full frame. Uninformative, not a pass. ``BYTES`` (default 1500, about 14 frames) sizes the
message, and an SNR whose detected arm keys no detected ACK is reported VOID.

    JOBS=6 python scripts/run_dack_depth.py results/dack_depth/runs.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import sys  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
SNRS = tuple(float(x) for x in os.environ.get("SNRS", "-5,-11,-15,-20").split(","))
SEEDS = tuple(int(x) for x in os.environ.get("SEEDS", "1,2").split(","))
ARMS = ("coded", "detected")
MAX_VIRTUAL_S = float(os.environ.get("MAX_VIRTUAL_S", "6000"))
BYTES = int(os.environ.get("BYTES", "1500"))


def job(task):
    ack, snr, seed = task
    import arq.protosim as P
    import arq.wallclock_sim as W
    import run_crawl_fidelity_e2e as e2e
    orig_payload = P._payload
    P._payload = lambda n: orig_payload(BYTES)       # one() hard-codes 60 B
    built = []
    orig = W.build_stations

    def build(*a, **k):
        k["detected_ack"] = (ack == "detected")
        st = orig(*a, **k)
        built.append(st)
        return st
    W.build_stations = build
    row = e2e.one(("real", seed, snr, MAX_VIRTUAL_S, "full", "det"))
    a, b = built[-1]
    row.pop("tx", None)
    return {"ack": ack, "snr": snr, "seed": seed,
            **{k: row[k] for k in ("bit_exact", "both_done", "keydowns", "virtual_s", "error",
                                   "established_at_s")},
            "dack_keyed": int(a.link.detected_ack_txs + b.link.detected_ack_txs),
            "dack_heard": int(a.link.detected_ack_rxs + b.link.detected_ack_rxs),
            "agreed": bool(a.sess.detected_ack_agreed and b.sess.detected_ack_agreed)}


def report(rows) -> None:
    print(f"{'SNR':>5} {'seed':>4}  {'coded: done kd t(s)':<24}{'detected: done kd t(s)':<26}dack heard/keyed")
    for snr in SNRS:
        for seed in SEEDS:
            d = {r["ack"]: r for r in rows if r["snr"] == snr and r["seed"] == seed}
            c, x = d.get("coded"), d.get("detected")
            if not (c and x):
                continue
            fmt = lambda r: f"{'ok' if r['bit_exact'] and r['both_done'] else 'FAIL':<5}{r['keydowns']:>4} {r['virtual_s']:>8.0f}"
            print(f"{snr:+5.0f} {seed:>4}  {fmt(c):<24}{fmt(x):<26}{x['dack_heard']}/{x['dack_keyed']}"
                  + (f"  ({x['error']})" if x["error"] else ""))
    for snr in SNRS:
        c_ok = sum(r["bit_exact"] and r["both_done"] for r in rows if r["snr"] == snr and r["ack"] == "coded")
        x = [r for r in rows if r["snr"] == snr and r["ack"] == "detected"]
        x_ok = sum(r["bit_exact"] and r["both_done"] for r in x)
        keyed = sum(r["dack_keyed"] for r in x)
        heard = sum(r["dack_heard"] for r in x)
        frac = heard / keyed if keyed else float("nan")
        verdict = ("VOID (no detected ACK keyed)" if keyed == 0 else
                   "holds" if x_ok >= c_ok and frac >= 0.9 else
                   "LOSING" if x_ok < c_ok or frac < 0.5 else "marginal")
        print(f"{snr:+5.0f} dB: completes coded {c_ok} / detected {x_ok}; detected ACKs heard {heard}/{keyed}"
              f" ({frac:.0%}) -> {verdict}")


def main() -> int:
    if sys.argv[1] == "--report":
        report(json.loads(Path(sys.argv[2]).read_text()))
        return 0
    tasks = [(a, s, sd) for s in SNRS for sd in SEEDS for a in ARMS]
    tasks.sort(key=lambda t: t[1])                    # the deepest (slowest) first
    with get_context("spawn").Pool(int(os.environ.get("JOBS", "6")), maxtasksperchild=1) as pool:
        rows = pool.map(job, tasks, chunksize=1)
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    report(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
