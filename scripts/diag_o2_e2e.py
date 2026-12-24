"""Gate 12 diagnosis: what the O2 detector does inside a full -15 dB@4k session (`passband-sim`).
Runs `run_crawl_fidelity_e2e.one` for one seed and reports every StreamingReceiver's detector
accounting (detections, refusals, scheduled decodes, hits, detector CPU) beside the tx timeline."""
import os, sys, json
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
_R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _R); sys.path.insert(0, os.path.join(_R, "scripts"))
import arq.streaming_rx as srx
RX = []
_orig = srx.StreamingReceiver.__init__
def _init(self, *a, **k):
    _orig(self, *a, **k); RX.append(self)
srx.StreamingReceiver.__init__ = _init
import run_crawl_fidelity_e2e as e2e
seed = int(sys.argv[1]); rx_arm = sys.argv[2]
r = e2e.one(("real", seed, -15.0, 1500.0, "full", rx_arm))
fields = ("crawl_detections", "crawl_detect_suppressed", "crawl_detect_refused",
          "crawl_detect_decodes", "crawl_detect_hits", "crawl_detector_s", "decode_s", "detect_s")
acc = {f: round(sum(float(getattr(x.acct, f, 0) or 0) for x in RX), 2) for f in fields}
print(json.dumps({"seed": seed, "rx_arm": rx_arm, "done": r["both_done"], "keydowns": r["keydowns"],
                  "cpu_s": r["cpu_s"], "receivers": len(RX), "acct": acc,
                  "latency": r["reply_latency_s"], "tx": r["tx"]}, default=str))
