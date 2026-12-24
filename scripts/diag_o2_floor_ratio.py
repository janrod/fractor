"""Gate 12: floor_ratio of true hits vs spurious (mis-timed) detections, on the reach harness's bursts."""
import os, sys, json
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
_R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _R); sys.path.insert(0, os.path.join(_R, "scripts"))
from multiprocessing import Pool
import numpy as np

def trial(job):
    import run_crawl_detector_calibration as c
    import modem.crawl_burst_detector as cbd
    L, snr, seed = job
    rec = {}
    orig = cbd.CrawlBurstDetector.feed
    store = []
    def feed(self, x):
        out = orig(self, x); store.append(self); return out
    cbd.CrawlBurstDetector.feed = feed
    # reuse the reach trial, then read back every detection the detector made
    _orig_flush = cbd.CrawlBurstDetector.flush
    dets_all = []
    def flush(self):
        out = _orig_flush(self); dets_all.extend(self.detections); return out
    cbd.CrawlBurstDetector.flush = flush
    r = c._reach_one((L, snr, seed, None))
    det = store[-1]
    allfinal = [d for d in det.detections if not d.provisional] if hasattr(det, "detections") else []
    return {"L": L, "snr": snr, "seed": seed, "err": r["start_err_s"], "detected": r["detected"],
            "decoded": r["decoded"],
            "dets": [(d.pattern_len, round(d.start_s, 3), round(float(d.floor_ratio), 3)) for d in allfinal]}

if __name__ == "__main__":
    jobs = [(L, s, k) for L, ss in ((48, (-15.0, -11.0, -8.0)), (192, (-14.0, -11.0, -8.0)),
                                    (384, (-24.0, -22.0, -17.0))) for s in ss for k in range(12)]
    with Pool(8, maxtasksperchild=1) as p, open(sys.argv[1], "w") as fh:
        for r in p.imap_unordered(trial, jobs):
            fh.write(json.dumps(r) + "\n"); fh.flush()
