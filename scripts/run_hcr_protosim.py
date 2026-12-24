#!/usr/bin/env python3
"""BACKLOG H-cr: does a deep robust CONNECT handshake survive Pi-class decode latency? (protosim, `sim`)

B1b (`bench_defaults_2026-10-06.md`) lost a session when the initiator re-keyed CONNECT over an
arriving 84 s CONNECT_ACK. The initiator's listen ceiling after a deep CONNECT is the worst frame the
peer can key (94.8 s) + one turnaround + a 1.0 s guard; the responder's decode of our CONNECT is not
budgeted in it. Continuous receive cut that decode lag from up to a window to the decode's CPU time,
so the question left is whether a slow machine still breaks the handshake.

Hypothesis and falsifier, written 2026-10-11 before the run: at `cpu_factor` 10 (Pi-class) deep
robust sessions fail to connect where they connect at 1; if no paired seed does, H-cr is not
reproduced in sim. Limit: protosim charges a crawl decode at rung 3's per-slot cost scaled by
`cpu_factor`, not a measured crawl decode.

    JOBS=4 python scripts/run_hcr_protosim.py out.json
"""
import os
for v in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"): os.environ[v]="1"
import sys, json; sys.path.insert(0, ".")
from multiprocessing import Pool
def one(a):
    snr, seed, cpu = a
    import arq.protosim as ps
    sc = ps.Scenario.static(f"robust{snr:+.0f}", snr, robust_control=True, payload_bytes=60,
                            max_virtual_s=7200.0, progress_window_s=1800.0)
    r = ps.run_one(sc, seed, cpu_factor=cpu)
    return {"snr": snr, "seed": seed, "cpu": cpu, **{k: r[k] for k in ("delivery_complete", "gave_up",
            "collisions", "keydowns", "t_delivered_s", "elapsed_virtual_s", "responder_keyed_unestablished")}}
if __name__ == "__main__":
    jobs = [(s, sd, c) for s in (-12.0, -15.0, -18.0) for sd in range(1, 9) for c in (1.0, 10.0)]
    with Pool(int(os.environ.get("JOBS", "4"))) as P: rows = P.map(one, jobs, chunksize=1)
    json.dump(rows, open(sys.argv[1], "w"), indent=1)
    for s in (-12.0, -15.0, -18.0):
        for c in (1.0, 10.0):
            rr = [r for r in rows if r["snr"] == s and r["cpu"] == c]
            print(f"snr {s:+.0f} cpu {c:>4}: delivered {sum(r['delivery_complete'] for r in rr)}/8  gave_up {sum(r['gave_up'] for r in rr)}  "
                  f"collisions {sum(r['collisions'] for r in rr)}  median t {sorted(r['t_delivered_s'] or 1e9 for r in rr)[4]:.0f}")
        pair = [(a, b) for a in rows for b in rows if a["snr"] == b["snr"] == s and a["seed"] == b["seed"] and a["cpu"] == 1.0 and b["cpu"] == 10.0]
        print(f"   paired: ok@1 & fail@10: {sum(a['delivery_complete'] and not b['delivery_complete'] for a, b in pair)}  fail@1 & ok@10: {sum(b['delivery_complete'] and not a['delivery_complete'] for a, b in pair)}")
