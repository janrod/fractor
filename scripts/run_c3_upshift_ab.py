"""C3 remedy A/B (sim, docs/bench_results/c3_session_cost_2026-10-04.md): RateController.ceiling_upshift_db
off (0, shipped) vs on, over the C3 recovery arms and the standing protosim matrix, under both
snr_est_model settings, paired seeds. Falsifiers (written before the run): F-a the +8..+10 dB
recovery arms improve >= 20 % in median delivery time under isi_ceiling; F-b no matrix arm loses a
completion or worsens > 5 % in median; F-c zero invariant violations.
usage: python scripts/run_c3_upshift_ab.py OUT.jsonl [SEEDS=16] [UPSHIFT_DB=3] [--on-only]"""
import os
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
import sys, json
from dataclasses import replace
from multiprocessing import Pool
_R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _R); sys.path.insert(0, os.path.join(_R, "scripts"))
import arq.rate_control as rc
from arq.protosim import (Scenario, run_one, default_scenarios, deep_fade_scenarios,
                          check_invariants)

def scenarios():
    out = [Scenario.fade(f"rec+{hi:g}-from--13", hi, -13.0, t_start_s=10.0, duration_s=600.0,
                         ramp_s=2.0, payload_bytes=60000, max_virtual_s=6000.0)
           for hi in (6, 8, 9, 10, 12, 14)]
    return {s.name: s for s in out + default_scenarios() + deep_fade_scenarios()}

def task(t):
    # Set on each station's LIVE controller after build. Patching RateController.__init__ stopped
    # reaching it when U1c landed (2026-10-05): AdaptiveLink then overwrites ceiling_upshift_db
    # from its own argument (default 0), so a 2026-10-13 re-run read 1.000x on all 1024 sessions.
    import arq.protosim as ps
    import arq.wallclock_sim as wcs
    orig = wcs.build_stations
    def build(*a, **k):
        A, B = orig(*a, **k)
        for st in (A, B):
            st.link._ctl.ceiling_upshift_db = float(t["upshift"])
        return A, B
    wcs.build_stations = build
    ps._wcs.build_stations = build
    try:
        sc = replace(scenarios()[t["scenario"]], snr_est_model=t["model"])
        rec = run_one(sc, t["seed"])
        inv = check_invariants(rec, sc)
    finally:
        wcs.build_stations = orig
        ps._wcs.build_stations = orig
    keep = {k: rec.get(k) for k in ("delivery_complete", "t_delivered_s", "elapsed_virtual_s",
                                     "delivered_bytes", "goodput_bps", "keydowns", "gave_up",
                                     "exception")}
    return {**t, **keep, "invariants": inv}

if __name__ == "__main__":
    out = sys.argv[1]
    seeds = int(sys.argv[2]) if len(sys.argv) > 2 else 16
    up = float(sys.argv[3]) if len(sys.argv) > 3 else 3.0
    arms = (up,) if "--on-only" in sys.argv else (0.0, up)
    T = [dict(scenario=n, model=m, upshift=u, seed=s) for n in scenarios()
         for m in ("gaussian", "isi_ceiling") for u in arms for s in range(seeds)]
    with Pool(int(os.environ.get("JOBS", "6")), maxtasksperchild=1) as p, open(out, "a") as fh:
        for r in p.imap_unordered(task, T):
            fh.write(json.dumps(r, default=str) + "\n"); fh.flush()
