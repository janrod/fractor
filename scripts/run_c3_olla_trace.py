"""C3 trap trace (sim, docs/bench_results/c3_session_cost_2026-10-04.md): the OLLA offset per rung on seed 12 of the +10 dB recovery arm under snr_est_model="isi_ceiling"."""
import os, sys, collections
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"): os.environ[v] = "1"
_R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.join(_R, "scripts")); sys.path.insert(0, _R)
from dataclasses import replace
import arq.rate_control as rc
from arq.protosim import run_one
import run_c3_session_cost as c
log = []
orig = rc.RateController.observe
def obs(self, delivered, **kw):
    out = orig(self, delivered, **kw)
    p = kw.get("point") or self.current or getattr(self, "_last_point", None)
    log.append((getattr(p, "name", None), bool(delivered), round(self.snr_offset_db, 3), kw.get("snr_db")))
    return out
rc.RateController.observe = obs
r = run_one(replace(c.scen(10, -13), snr_est_model="isi_ceiling"), 12)
print("t_delivered", r["t_delivered_s"], "n_obs", len(log))
cnt = collections.Counter((l[0], l[1]) for l in log); print(cnt)
for name in {l[0] for l in log}:
    o=[l[2] for l in log if l[0]==name]; print(name, "offset min %.3f max %.3f last %.3f" % (min(o), max(o), o[-1]))
sys.exit()
on20 = [l for l in log if l[0] == 20]
print("observes on rung 8:", len(on20), "delivered:", sum(l[1] for l in on20))
offs = [l[2] for l in on20]
print("offset on rung 8: min %.3f max %.3f last %.3f" % (min(offs), max(offs), offs[-1]))
print("reported SNR on rung 8 (median):", sorted(l[3] for l in on20 if l[3] is not None)[len(on20)//2])
print("tail:", on20[-8:])
