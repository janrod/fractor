"""C3 session cost (sim, docs/bench_results/c3_session_cost_2026-10-04.md): does the split-baud estimator's ISI ceiling slow the climb back from a
robust rung after a fade? protosim, paired seeds, snr_est_model gaussian vs isi_ceiling.
Falsifier (written before the run): if completion time differs by < 5% on every arm, the ceiling
does not cost a session anything measurable and C3's calibration is not worth a design."""
import os
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
import sys, json
from dataclasses import replace
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from arq.protosim import Scenario, run_one

def scen(hi, lo):
    return Scenario.fade(f"fade+{hi:g}-to-{lo:g}@10s", hi, lo, t_start_s=10.0, duration_s=600.0,
                         ramp_s=2.0, payload_bytes=60000, max_virtual_s=6000.0)

def task(t):
    sc = replace(scen(t["hi"], t["lo"]), snr_est_model=t["model"])
    rec = run_one(sc, t["seed"])
    keep = {k: rec.get(k) for k in ("delivery_complete", "t_delivered_s", "elapsed_virtual_s",
                                     "delivered_bytes", "goodput_bps", "keydowns", "rung_changes",
                                     "rungs_used", "gave_up", "exception")}
    return {**t, **keep}

if __name__ == "__main__":
    # usage: python scripts/run_c3_session_cost.py OUT.jsonl [SEEDS=16]   (6 workers)
    out = sys.argv[1]; seeds = int(sys.argv[2]) if len(sys.argv) > 2 else 16
    T = [dict(hi=hi, lo=lo, model=m, seed=s) for (hi, lo) in ((14, -13), (14, -6), (10, -13))
         for m in ("gaussian", "isi_ceiling") for s in range(seeds)]
    with Pool(6, maxtasksperchild=1) as pool, open(out, "a") as fh:
        for r in pool.imap_unordered(task, T):
            fh.write(json.dumps(r, default=str) + "\n"); fh.flush()
