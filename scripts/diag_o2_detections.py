"""Gate 12 diagnosis 2: is each O2 detection inside a real transmission (true) or not (false alarm)?"""
import os, sys, json
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
_R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _R); sys.path.insert(0, os.path.join(_R, "scripts"))
import arq.streaming_rx as srx
from arq import wallclock_sim as ws
DET = []
_rw = srx.StreamingReceiver.receive_window
def rw(self, cap, *a, **k):
    self._diag_t0 = getattr(cap, "_t0", getattr(cap, "t0", None))
    return _rw(self, cap, *a, **k)
srx.StreamingReceiver.receive_window = rw
_cs = srx.StreamingReceiver._crawl_schedule
def cs(self, sched, d, listen_s, max_span_s):
    before = (self.acct.crawl_detections, self.acct.crawl_detect_suppressed, self.acct.crawl_detect_refused)
    _cs(self, sched, d, listen_s, max_span_s)
    after = (self.acct.crawl_detections, self.acct.crawl_detect_suppressed, self.acct.crawl_detect_refused)
    kind = ["new", "suppressed", "refused"][[a - b for a, b in zip(after, before)].index(1)] if after != before else "refined"
    DET.append({"t": (self._diag_t0 or 0.0) + float(d.start_s), "t0": self._diag_t0, "plen": d.pattern_len,
                "kind": kind, "cands": len(d.candidates), "ident": (id(self), d.ident),
                "provisional": bool(getattr(d, "provisional", False))})
srx.StreamingReceiver._crawl_schedule = cs
EM = []
_emit = ws.RadioChannel.emit
def emit(self, station, t, audio, fs_tx=None, *a, **k):
    rate = float(fs_tx) if fs_tx is not None else float(self.fs)
    EM.append((float(t), float(t) + len(audio) / rate, station))
    return _emit(self, station, t, audio, fs_tx, *a, **k)
ws.RadioChannel.emit = emit
import run_crawl_fidelity_e2e as e2e
TL = {}
_run = ws.WallClockSim.run
def run(self, *a, **k):
    try:
        return _run(self, *a, **k)
    finally:
        TL["tx"] = [(ev.t, float(ev.detail.get("t_end", ev.t)), ev.station, ev.detail.get("rung"))
                    for ev in self.timeline if ev.kind == "tx"]
ws.WallClockSim.run = run
seed = int(sys.argv[1])
r = e2e.one(("real", seed, -15.0, 1500.0, "full", "det"))
tx = TL.get("tx", [])
for d in DET:
    inside = [x for x in tx if x[0] - 0.5 <= d["t"] <= x[1] + 0.5]
    d["in_tx"] = bool(inside); d["tx_rung"] = inside[0][3] if inside else None
new = [d for d in DET if d["kind"] == "new"]
def nearest(t):
    best=None
    for a,b,st,rg in tx:
        g = 0.0 if a <= t <= b else (a - t if t < a else t - b)
        side = "in" if a <= t <= b else ("before" if t < a else "after")
        if best is None or g < best[0]: best=(round(g,1), side, st[:1], rg, round(b-a,1))
    return best
def in_em(t): return any(a - 0.5 <= t <= b + 0.5 for a, b, _ in EM)
print("EMISSION-based: new", len(new), "inside an emission", sum(in_em(d["t"]) for d in new),
      "outside", sum(not in_em(d["t"]) for d in new), "| emissions", len(EM), "vs tx events", len(tx))
print("false nearest (gap s, side, station, rung, tx dur):", [nearest(d["t"]) for d in new if not d["in_tx"]])
false = [round(d["t"] - (d["t0"] or 0.0), 2) for d in new if not d["in_tx"]]
true = [round(d["t"] - (d["t0"] or 0.0), 2) for d in new if d["in_tx"]]
print("false offsets in window", sorted(false)); print("true offsets", sorted(true))
print("false plen", __import__("collections").Counter(d["plen"] for d in new if not d["in_tx"]))
print(json.dumps({"t0_known": all(d["t0"] is not None for d in DET), "n": len(DET),
                  "new": len(new), "new_in_tx": sum(d["in_tx"] for d in new),
                  "new_false": sum(not d["in_tx"] for d in new),
                  "by_rung_in_tx": __import__("collections").Counter(str(d["tx_rung"]) for d in new if d["in_tx"]),
                  "kinds": __import__("collections").Counter(d["kind"] for d in DET),
                  "tx_rungs": __import__("collections").Counter(str(x[3]) for x in tx)}, default=str))

# ---- FINAL (refined) start per detection, the one the receiver schedules from -------------- #
final = {}
for d in DET:
    if d["kind"] in ("new", "refined"):
        final[d["ident"]] = d
starts = [(a, st, rg) for a, b, st, rg in tx]
def err_to_true(t):
    best = None
    for a, st, rg in starts:
        e = t - a
        if best is None or abs(e) < abs(best[0]):
            best = (round(e, 2), rg)
    return best
fin = list(final.values())
ok = [d for d in fin if any(a - 0.5 <= d["t"] <= b + 0.5 for a, b, _st, _rg in tx)]
print("FINAL starts: detections", len(fin), "inside a transmission", len(ok), "outside", len(fin) - len(ok))
print("FINAL start - nearest true start (s, rung), plen:",
      sorted(((err_to_true(d["t"]), d["plen"], d["provisional"]) for d in fin), key=lambda x: x[0][0]))
